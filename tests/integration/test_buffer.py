from threading import Event, get_ident

import numpy as np
import pytest


@pytest.mark.parametrize("count", [1, 6, 10, 20, 50])
@pytest.mark.parametrize("overlap", [False, True])
def test_buffer_matches_render(editor, tmp_path, count, overlap):
    import soundfile as sf

    app, i, listen, _ = editor
    for j in range(count):
        a, b = (0.51, 0.53) if overlap else (j / count, (j + 0.5) / count)
        app.commit_edit(i, app.set_selection(i, a, b), removal=0.05)
    result = listen("edited", 0.01, 1.75)
    s = app.sessions[i]
    s.cache.clear()
    path = tmp_path / "out.wav"
    app.render(i, path)
    np.testing.assert_array_equal(result, sf.read(path)[0][80:14000])
    assert not app.player.underruns
    assert app.player.peak_frames <= 10 * s.meta.rate


def test_workers_and_stop_during_preparation(editor, monkeypatch):
    app, i, _, out = editor
    s = app.sessions[i]
    entered = Event()
    process = s.process

    def delay(*args, **kwargs):
        assert get_ident() != app.player.thread.ident
        entered.set()
        assert app.player.cancel.wait(3)
        return process(*args, **kwargs)

    monkeypatch.setattr(s, "process", delay)
    app.play(i, 0, 2)
    assert entered.wait(2)
    assert app.player.preparing
    app.stop()
    assert app.can_resume(i)
    assert not out.blocks
    assert app.player.position == 0


def test_underrun_reporting(editor, monkeypatch):
    app, _, listen, out = editor
    write = out.write

    def late(x):
        write(x)
        return len(out.blocks) == 1

    monkeypatch.setattr(out, "write", late)
    listen("original")
    assert app.player.underruns == 1


def test_warm_cache(editor):
    app, i, _, _ = editor
    s = app.sessions[i]
    app.commit_edit(
        i,
        app.set_selection(i, 0.4, 1.5),
        restoration=0.5,
        restoration_method="inpainting",
    )
    app.warmer.join(3)
    assert s.cache and s.anchors
    app.delete_edit(i, 1)
    assert not s.cache and not s.anchors


def test_starvation_refill_keeps_frames(editor, monkeypatch):
    app, i, listen, out = editor
    expected = listen("original")
    s = app.sessions[i]
    chunk = s.chunk
    drained = Event()
    writes = []

    def slow(k, *args):
        if k == 1:
            assert drained.wait(3)
        return chunk(k, *args)

    def write(x):
        writes.append(x)

    original_exit = type(out).__exit__

    def exit_stream(self, *args):
        drained.set()
        return original_exit(self, *args)

    monkeypatch.setattr(type(out), "__exit__", exit_stream)
    monkeypatch.setattr(out, "write", write)
    monkeypatch.setattr(s, "chunk", slow)
    app.play(i, 0, 2, "original")
    app.player.thread.join(5)
    assert app.player.error is None
    assert app.player.refills >= 1
    np.testing.assert_array_equal(np.concatenate(writes), expected)


def test_cluster_matches_independent_chunks(editor):
    app, i, listen, _ = editor
    s = app.sessions[i]
    for j in range(10):
        app.commit_edit(
            i,
            app.set_selection(i, 0.4 + 0.01 * j, 1.6 - 0.01 * j, (300, 700)),
            removal=0.3,
            restoration=0.5,
            restoration_method="inpainting",
        )
    result = listen("edited")
    s.cache.clear()
    s.anchors.clear()
    independent = np.concatenate(list(s.blocks(0, 16000, "edited", ())))
    np.testing.assert_allclose(result, independent, atol=1e-6)
