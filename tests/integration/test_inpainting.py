import sqlite3
from contextlib import closing

import numpy as np
import pytest
import soundfile as sf

from stereocameraspectraleditor import Editor
from stereocameraspectraleditor.core.store import MEDIAN, PAINT


def legacy(path, source):
    app = Editor(path)
    i, _ = app.open_session(source)
    app.commit_edit(i, restoration=0.7)
    app.commit_edit(i)
    app.commit_edit(i, restoration=0.3)
    app.update_edit(i, 3, enabled=False)
    app.db.execute("PRAGMA user_version=0")
    app.close()


def test_upgrade(source, tmp_path):
    path = tmp_path / "old"
    legacy(path, source)
    app = Editor(path)
    i, _ = app.open_session(source)
    edits = app.get_edits(i)
    assert [(e.restoration_method, e.version, e.restoration) for e in edits] == [
        (PAINT, 2, 0.7),
        (MEDIAN, 1, 0),
        (PAINT, 2, 0.3),
    ]
    assert not edits[-1].enabled
    with closing(sqlite3.connect(next(tmp_path.glob("*.bak")))) as backup:
        assert backup.execute("select sum(version) from edits").fetchone() == (3,)
    app.set_restoration_method(i, MEDIAN)
    app.close()
    app = Editor(path)
    app.open_session(source)
    assert all(e.version == 1 for e in app.get_edits(i))
    assert len(list(tmp_path.glob("*.bak"))) == 1
    app.close()


def test_rollback(source, tmp_path):
    path = tmp_path / "old"
    legacy(path, source)
    with closing(sqlite3.connect(path)) as db:
        db.execute(
            "CREATE TRIGGER fail BEFORE UPDATE ON edits WHEN OLD.id=3 BEGIN SELECT RAISE(ABORT,'failed'); END"
        )
        with pytest.raises(sqlite3.IntegrityError):
            Editor(path)
        assert db.execute("select sum(version) from edits").fetchone() == (3,)
        assert db.execute("pragma user_version").fetchone() == (0,)


@pytest.mark.parametrize("noise", [0, 0.15])
def test_recovery(editor, tmp_path, noise):
    app, _, _, _ = editor
    path = tmp_path / "damaged.wav"
    t = np.arange(16000) / 8000
    clean = (0.3 * np.sin(2 * np.pi * 500 * t) + 0.1 * np.sin(2 * np.pi * 1000 * t))[
        :, None
    ] * [1, 0.5]
    damaged = clean.copy()
    damaged[4000:12000] = np.random.default_rng(4).normal(0, noise, (8000, 2))
    sf.write(path, damaged, 8000, subtype="FLOAT")
    i, _ = app.open_session(path)
    v = app.set_selection(i, 0.5, 1.5)
    e = app.commit_edit(i, restoration=1)
    median = app.preview_edit(i, restoration=1, replace_id=e.id)
    painted = app.preview_edit(
        i, restoration=1, restoration_method=PAINT, replace_id=e.id
    )

    def error(x):
        return np.mean((x[100:-100] - clean[4100:11900]) ** 2)

    assert error(painted) < 0.01 * min(error(median), error(np.zeros_like(median)))
    app.update_edit(i, e.id, restoration_method=PAINT)
    app.render(i, tmp_path / "render.wav")
    y, _ = sf.read(tmp_path / "render.wav")
    np.testing.assert_allclose(y[v.start : v.end], painted, atol=1e-6)
    np.testing.assert_allclose(y[:4000], clean[:4000], atol=1e-6)
    np.testing.assert_allclose(app.sessions[i].process(0, 16000), y, atol=1e-6)


def test_edges(editor):
    app, i, listen, _ = editor
    for a, b in [(0, 0.5), (1.5, 2), (0, 2)]:
        app.set_selection(i, a, b)
        y = app.preview_edit(i, restoration_method=PAINT, restoration=1)
        assert np.isfinite(y).all()
    app.set_selection(i, 0.5, 1.5)
    first = app.commit_edit(i, removal=0.4)
    app.commit_edit(i, removal=0.3)
    app.play(
        i, 0, 2, "preview", 0.8, 0.6, restoration_method=PAINT, replace_id=first.id
    )
    app.player.thread.join()
    preview = np.concatenate(editor[-1].blocks)
    app.update_edit(i, first.id, removal=0.8, restoration=0.6, restoration_method=PAINT)
    np.testing.assert_allclose(preview, listen("edited"), atol=1e-6)


def test_context_invalidation(editor):
    app, i, listen, _ = editor
    first = app.commit_edit(i, app.set_selection(i, 0.25, 0.49), removal=0.2)
    app.commit_edit(
        i, app.set_selection(i, 0.5, 1.7), restoration=1, restoration_method=PAINT
    )
    listen("edited")
    s = app.sessions[i]
    assert (i, 3, 1) in s.cache
    app.update_edit(i, first.id, removal=1)
    assert (i, 3, 1) not in s.cache
    np.testing.assert_allclose(listen("edited"), s.process(0, 16000), atol=1e-6)
