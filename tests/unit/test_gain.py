import numpy as np

from stereocameraspectraleditor.core.levels import adjust, reference, smooth
from stereocameraspectraleditor.core.store import Edit, Selection


def test_dynamics_and_limits():
    e = Edit(
        0,
        Selection(0, 25600, (400, 600), (-1, 1)),
        1,
        1,
        1,
        auto_match=True,
        restore_gain_db=12,
    )
    signal = np.ones((2, 513, 100), dtype="complex64") * 0.01
    mask = np.ones((513, 100), bool)

    def apply(y):
        return adjust(
            y, signal, mask, np.arange(100) * 256, 16000, e, [np.ones(513)] * 2
        )

    assert np.max(abs(apply(signal))) <= 0.04
    assert not apply(signal * 0).any()
    db = np.zeros((1, 100))
    db[:, 25:60] = 9
    y = smooth(db, 48000)[0]
    assert 0 < y[25] < y[27] < y[45] <= 9
    assert y[60] > y[61] > 0
    assert np.isfinite(y).all()


def test_transient():
    x = np.zeros((9600, 2))
    x[4000] = 1
    assert not reference(x, True, 48000).any()


def test_harmonic_envelope_and_band_isolation():
    # The missing 500 Hz partial follows a surviving 250 Hz guide.
    frames = 200
    t = np.arange(frames) * 256
    e = Edit(
        0, Selection(0, frames * 256, (450, 3000), (-1, 1)), 1, 1, 1, auto_match=True
    )
    z = np.zeros((2, 513, frames), dtype="complex64")
    envelope = 1 - 0.35 * np.cos(2 * np.pi * t / t[-1])
    z[:, 16] = 0.2 * envelope * np.exp(1j * 0.6 * np.sin(2 * np.pi * 5 * t / 16000))
    predicted = np.zeros_like(z)
    predicted[:, 32] = 0.05
    predicted[:, 151] = 0.1
    refs = np.zeros(513)
    refs[[16, 32, 151]] = [0.04, 0.01, 0.01]
    mask = np.zeros((513, frames), bool)
    mask[[32, 151]] = True
    result = adjust(predicted, z, mask, t, 16000, e, (refs, refs))
    assert abs(result[0, 32, 100]) > abs(result[0, 32, 0]) * 1.6
    np.testing.assert_allclose(abs(result[:, 151]), 0.1, atol=0.001)
    assert np.max(abs(np.diff(result[0, 32]))) < 0.01
