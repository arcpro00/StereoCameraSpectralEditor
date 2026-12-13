import numpy as np
import pytest
import soundfile as sf


def test_old_boxes(editor, source):
    app, i, listen, _ = editor
    old = app.commit_edit(i, app.set_selection(i, 0.2, 0.6))
    other = app.commit_edit(i, app.set_selection(i, 1, 1.6))
    previous = listen("edited")
    app.close_session(i)
    with app.db:
        app.db.execute(
            "UPDATE edits SET parameters=json_remove(parameters,'$.feather')"
        )
    app.open_session(source)
    assert app.get_edits(i) == [old, other]
    np.testing.assert_array_equal(listen("edited"), previous)
    app.update_edit(i, old.id, feather=0.75)
    changed = listen("edited")
    assert abs(changed[1601, 0]) > abs(previous[1601, 0])
    np.testing.assert_array_equal(changed[:1600], previous[:1600])
    np.testing.assert_array_equal(changed[4800:], previous[4800:])
    app.update_edit(i, old.id, removal=0.9)
    app.close_session(i)
    app.open_session(source)
    first, second = app.get_edits(i)
    assert first.feather == 0.75 and second == other


@pytest.mark.parametrize("method", ["temporal median", "inpainting"])
def test_preview_and_render(editor, tmp_path, method):
    app, i, listen, out = editor
    v = app.set_selection(i, 0.4, 1.4, (480, 520), (-1, -0.4))
    solo = listen("solo")
    inverse = listen("inverse")
    options = {"restoration_method": method, "restoration": 0.4, "feather": 0.5}
    preview = app.preview_edit(i, **options)
    e = app.commit_edit(i, **options)
    np.testing.assert_allclose(listen("edited")[v.start : v.end], preview, atol=1e-6)
    app.play(i, 0.4, 1.4, "preview", replace_id=e.id, **options)
    app.player.thread.join(3)
    np.testing.assert_array_equal(np.concatenate(out.blocks), preview)
    app.render(i, tmp_path / "output.wav")
    np.testing.assert_array_equal(
        sf.read(tmp_path / "output.wav")[0][v.start : v.end], preview
    )
    app.delete_edit(i, e.id)
    np.testing.assert_array_equal(listen("solo"), solo)
    np.testing.assert_array_equal(listen("inverse"), inverse)


def test_short_time(editor):
    app, i, _, _ = editor
    app.set_selection(i, 0.5, 0.501)
    y = app.preview_edit(i, feather=1)
    assert abs(y[3, 0]) < 1e-6
    assert abs(y[1, 0]) > 0.05
