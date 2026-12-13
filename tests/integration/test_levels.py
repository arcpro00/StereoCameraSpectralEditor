import numpy as np
import pytest
import soundfile as sf

from stereocameraspectraleditor.core.store import HARMONIC, MEDIAN, PAINT, PHASE


@pytest.mark.parametrize("method", [PAINT, PHASE, HARMONIC])
def test_match(editor, tmp_path, method):
    app, _, _, _ = editor
    t = np.arange(32000) / 16000
    x = 0.2 * np.sin(2 * np.pi * 500 * t)
    x[8000:24000] = np.random.default_rng(1).normal(0, 0.05, 16000)
    x[24000:] *= -1
    path = tmp_path / "gap.wav"
    sf.write(path, np.stack([x, x * 0.5], axis=1), 16000, subtype="FLOAT")
    i, _ = app.open_session(path)
    app.set_selection(i, 0.5, 1.5, (0, 8000))
    options = {"restoration": 1, "restoration_method": method}
    raw = app.preview_edit(i, **options)
    matched = app.preview_edit(i, **options, auto_match=True)

    def error(y):
        return abs(20 * np.log10(np.std(y[:, 0]) / np.std(x[:8000])))

    assert error(matched) < 1
    assert error(matched) < error(raw)
    np.testing.assert_allclose(matched[:, 1], matched[:, 0] * 0.5, atol=1e-6)
    assert abs(np.corrcoef(matched[200:-200, 0], x[8200:23800])[0, 1]) < 0.05
    opts = {**options, "auto_match": True, "restore_gain_db": 1.5}
    expected = app.preview_edit(i, **opts)
    e = app.commit_edit(i, **opts)
    app.close_session(i)
    app.open_session(path)
    assert app.get_edits(i) == [e]
    target = tmp_path / "match.wav"
    app.render(i, target)
    np.testing.assert_array_equal(sf.read(target)[0][8000:24000], expected)
    app.update_edit(i, e.id, restore_gain_db=0)
    assert not app.sessions[i].repairs
    np.testing.assert_array_equal(app.sessions[i].process(8000, 24000), matched)


def test_manual(editor):
    app, i, listen, _ = editor
    app.set_selection(i, 0.5, 1.5)
    opts = {"restoration_method": PAINT, "restoration": 0.5}
    base = app.preview_edit(i, **opts)
    raised = app.preview_edit(i, **opts, restore_gain_db=6.020599913)
    np.testing.assert_allclose(raised[200:-200], base[200:-200] * 2, atol=1e-6)
    app.commit_edit(i, restoration_method=PAINT, restoration=1, restore_gain_db=12)
    assert np.max(abs(listen("edited"))) > 1
    assert app.sessions[i].overload
    plain = app.preview_edit(i, restoration_method=MEDIAN, restoration=0.5)
    np.testing.assert_array_equal(
        plain, app.preview_edit(i, restoration=0.5, auto_match=True, restore_gain_db=12)
    )


def test_legacy(editor, source):
    app, i, listen, _ = editor
    app.commit_edit(
        i, app.set_selection(i, 0.1, 0.8), restoration=1, restoration_method=PAINT
    )
    old = listen("edited")
    app.close_session(i)
    with app.db:
        app.db.execute(
            "UPDATE edits SET parameters=json_remove(parameters,'$.auto_match','$.restore_gain_db')"
        )
    app.open_session(source)
    np.testing.assert_array_equal(listen("edited"), old)
    for value in (-13, 13, float("nan")):
        with pytest.raises(ValueError):
            app.commit_edit(i, restore_gain_db=value)
    with pytest.raises(ValueError):
        app.preview_edit(i, auto_match=1)
