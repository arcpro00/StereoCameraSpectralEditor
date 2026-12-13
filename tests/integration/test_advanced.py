import numpy as np
import pytest
import soundfile as sf

from stereocameraspectraleditor.core.advanced import boundary, context, harmonic_links
from stereocameraspectraleditor.core.store import HARMONIC, PAINT, PHASE


def test_frequencies():
    t = np.arange(16000) / 8000
    x = sum(np.sin(2 * np.pi * t * f) for f in (110, 220, 331, 662))
    _, mag, _, w, _ = boundary(np.stack([x, x], axis=1), 2048, 0, True)
    links = harmonic_links(mag, w, 8000, (200, 230))
    assert any(
        h == 2 and abs(w[root] * 8000 / (2 * np.pi) - 110) < 0.1
        for _, root, h in links.values()
    )
    assert harmonic_links(mag * 0, w, 8000, (200, 230)) == {}


def test_vibrato(editor, tmp_path):
    app, _, _, _ = editor
    rate = 48000
    t = np.arange(rate * 2) / rate
    phase = 2 * np.pi * 440.3 * t + 0.6 * np.sin(2 * np.pi * 5 * t)
    base = 0.35 * np.cos(phase)
    target = 0.2 * np.cos(phase * 2 + 0.4)
    a, b = 38400, 57600
    mix = base + target
    mix[a:b] = base[a:b]
    path = tmp_path / "vibrato.wav"
    sf.write(path, np.stack([mix, 0.7 * mix], axis=1), rate, subtype="FLOAT")
    i, _ = app.open_session(path)
    s = app.set_selection(i, 0.8, 1.2, (730, 1040))
    assert context(s, rate) == 38400
    errors = {}
    for method in [PAINT, PHASE, HARMONIC]:
        y = app.preview_edit(i, restoration=1, restoration_method=method)
        errors[method] = np.mean((y[:, 0] - base[a:b] - target[a:b]) ** 2)
    assert errors[PHASE] < errors[PAINT]
    assert errors[HARMONIC] < errors[PHASE] * 0.1
    np.testing.assert_allclose(y[:, 1], 0.7 * y[:, 0], atol=1e-4)
    assert not app.get_edits(i)


@pytest.mark.parametrize("method", [PHASE, HARMONIC])
def test_workflow(editor, source, tmp_path, method):
    app, i, listen, _ = editor
    original = listen("original")
    first = app.commit_edit(i, app.set_selection(i, 0.1, 0.25))
    v = app.set_selection(i, 0.5, 1.75, (300, 800))
    opts = {"restoration_method": method, "restoration": 0.8, "feather": 0.4}
    preview = app.preview_edit(i, **opts)
    e = app.commit_edit(i, **opts)
    y = listen("edited")
    np.testing.assert_allclose(y[v.start : v.end], preview, atol=1e-6)
    np.testing.assert_array_equal(y[v.end :], original[v.end :])
    app.close_session(i)
    app.open_session(source)
    assert app.get_edits(i) == [first, e]
    app.render(i, tmp_path / "advanced.wav")
    np.testing.assert_array_equal(sf.read(tmp_path / "advanced.wav")[0], y)
    assert app.sessions[i].repairs
    app.delete_edit(i, first.id)
    assert not app.sessions[i].repairs
    app.update_edit(i, e.id, restoration_method=PAINT)
    assert app.get_edits(i)[0].version == 2


def test_fallback_and_seams(editor, tmp_path):
    app, _, _, _ = editor
    t = np.arange(72000) / 16000
    tone = (0.1 + 0.04 * t) * np.sin(2 * np.pi * (90 * t + 10 * t * t))
    x = np.stack([tone, np.roll(tone, 4)], axis=1)
    x[33000:33100] += 0.2
    path = tmp_path / "long.wav"
    sf.write(path, x, 16000, subtype="FLOAT")
    i, m = app.open_session(path)
    app.set_selection(i, 0, 4, (0, 1000))
    app.commit_edit(i, restoration_method=HARMONIC, restoration=0.6)
    s = app.sessions[i]
    y = s.process(0, m.frames)
    s.repairs.clear()
    chunks = np.concatenate(list(s.blocks(0, m.frames, "edited", ())))
    np.testing.assert_allclose(chunks, y, atol=1e-6)
    assert np.isfinite(y).all()
    np.testing.assert_array_equal(y[64000:], x[64000:].astype("f"))


def test_spill(editor):
    app, i, listen, _ = editor
    e = app.commit_edit(
        i, app.set_selection(i, 0.5, 1), restoration_method=PHASE, restoration=0.6
    )
    expected = listen("edited")
    s = app.sessions[i]
    for k in range(1, 51):
        s.repairs[(e, None, k)] = np.zeros((2, 2))
    s.trim_repairs()
    assert (e, None, 0) in s.offsets
    s.cache.clear()
    np.testing.assert_array_equal(listen("edited"), expected)
    file = s.spill
    app.delete_edit(i, e.id)
    assert file.closed and not s.offsets
