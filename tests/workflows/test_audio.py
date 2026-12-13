import numpy as np
import pytest
import soundfile as sf


def test_import_isolation(tmp_path, source, editor):
    app, i, _, _ = editor
    raw = source.read_bytes()
    m = app.sessions[i].meta
    assert (m.rate, m.duration, m.channels) == (8000, 2, 2)
    e = app.commit_edit(i)
    for n in range(5):
        path = tmp_path / f"{n}.wav"
        path.write_bytes(raw)
        if n == 4:
            with pytest.raises(ValueError):
                app.open_session(path)
        else:
            j, _ = app.open_session(path)
            assert not app.get_edits(j)
    file = app.sessions[i].file
    app.close_session(i)
    assert file.closed
    assert app.get_edits(app.open_session(source)[0]) == [e]
    assert source.read_bytes() == raw


def test_filters(editor):
    app, i, listen, out = editor
    x = listen("original")
    np.testing.assert_allclose(listen("solo"), x, atol=1e-6)
    app.set_selection(i, 0.25, 1.75, (400, 600))
    app.update_filter(i, (400, 600), (-1, -0.5))
    y = listen("solo")
    np.testing.assert_allclose(y + listen("inverse"), x, atol=1e-6)
    np.testing.assert_allclose(y[2000:14000, 0], x[2000:14000, 0], atol=1e-5)
    assert abs(y[:, 1]).max() < 1e-5
    assert not y[:2000].any()
    assert not app.get_edits(i)

    def change():
        if len(out.blocks) == 2:
            app.update_filter(i, (1400, 1600), (0.5, 1))

    out.hook = change
    z = listen("solo", 0.5, 1.5)
    # The first write ends at frame 4096, the second at 4352.
    assert [len(b) for b in out.blocks[:2]] == [96, 256]
    assert len(z) == 8000
    np.testing.assert_allclose(z[:352], y[4000:4352], atol=1e-6)
    np.testing.assert_allclose(z[352:, 1], x[4352:12000, 1], atol=1e-5)
    assert app.player.position == 12000


def test_preview_render(editor, source, tmp_path):
    app, i, listen, _ = editor
    raw = source.read_bytes()
    x = listen("original")
    v = app.set_selection(i, 0.2, 1.8, (400, 600))
    removed = listen("preview")
    assert abs(removed[3000:-3000, 0]).max() < 1e-5
    np.testing.assert_array_equal(removed[: v.start], x[: v.start])
    np.testing.assert_array_equal(removed[v.end :], x[v.end :])
    repaired = app.preview_edit(i, restoration=1)
    assert np.isfinite(repaired).all()
    np.testing.assert_allclose(repaired[1000:-1000], x[2600:-2600], atol=1e-5)
    assert not app.get_edits(i)
    app.commit_edit(i)
    np.testing.assert_allclose(listen("edited"), removed, atol=1e-6)
    v = app.set_selection(i, 0.6, 2, (1300, 1700))
    preview = app.preview_edit(i, restoration=0.3)
    app.commit_edit(i, restoration=0.3)
    path = tmp_path / "out.wav"
    app.render(i, path)
    y, rate = sf.read(path)
    assert rate == 8000 and y.shape == x.shape
    np.testing.assert_allclose(y[v.start :], preview, atol=1e-6)
    np.testing.assert_allclose(y, listen("edited"), atol=1e-6)
    with pytest.raises(FileExistsError):
        app.render(i, source)
    assert source.read_bytes() == raw


def test_transient(tmp_path, editor):
    app, _, _, _ = editor
    path = tmp_path / "transient.wav"
    clean = np.repeat(
        (0.2 * np.sin(2 * np.pi * np.arange(16000) / 16))[:, None], 2, axis=1
    )
    mix = clean.copy()
    mix[8000] += 0.7
    sf.write(path, mix, 8000, subtype="FLOAT")
    i, _ = app.open_session(path)
    app.set_selection(i, 0.75, 1.25)
    restored = app.preview_edit(i, restoration=1)
    assert abs(restored[2000]).max() < 0.1
    assert np.mean((restored - clean[6000:10000]) ** 2) < np.mean((mix - clean) ** 2)


def test_camera(tmp_path, source, editor):
    import shutil
    import subprocess

    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg unavailable")
    path = tmp_path / "camera.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-c:a",
            "pcm_s16le",
            str(path),
        ],
        check=True,
    )
    raw = path.read_bytes()
    app, _, _, _ = editor
    i, m = app.open_session(path)
    assert m.channels == 2 and m.rate == 8000 and m.frames == 16000
    app.close_session(i)
    assert path.read_bytes() == raw


@pytest.mark.parametrize("mode", ["original", "edited", "solo", "inverse", "preview"])
def test_resume(editor, mode, source):
    from threading import Event

    app, i, listen, out = editor
    app.set_selection(i, 0.25, 1.75, (400, 600))
    expected = listen(mode, 0.125, 1.625)
    assert not app.can_resume(i)
    started = Event()

    def interrupt():
        started.set()
        app.player.cancel.wait(3)

    out.hook = interrupt
    app.play(i, 0.125, 1.625, mode)
    assert started.wait(2)
    app.stop()
    first = np.concatenate(out.blocks)
    assert app.can_resume(i)
    out.hook = None
    app.resume(i)
    app.player.thread.join(3)
    np.testing.assert_array_equal(np.concatenate([first, *out.blocks]), expected)
    assert not app.can_resume(i)
    with pytest.raises(ValueError):
        app.resume(i)
    started.clear()
    out.hook = interrupt
    app.play(i, 0, 1)
    assert started.wait(2)
    app.stop()
    app.close_session(i)
    app.open_session(source)
    assert not app.can_resume(i)
