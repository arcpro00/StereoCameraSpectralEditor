"""Stereo-linked gain for the predicted signal before edit strength and fades."""

from functools import lru_cache

import numpy as np
from scipy import ndimage

from .dsp import HOP, WINDOW


@lru_cache(maxsize=8)
def bands(rate):
    f = np.arange(WINDOW // 2 + 1) * rate / WINDOW
    pos = np.log2(np.maximum(f, rate / WINDOW) / (rate / WINDOW)) * 2
    return np.maximum(0, 1 - abs(np.arange(19)[:, None] - pos)).astype("f")


def reference(x, left, rate):
    if len(x) < WINDOW:
        return None
    # A local median of frame powers reduces the influence of isolated claps.
    length = max(WINDOW, int(0.2 * rate))
    x = x[-length:] if left else x[:length]
    frames = np.lib.stride_tricks.sliding_window_view(x, WINDOW, axis=0)[::HOP]
    win = np.hanning(WINDOW + 1)[:-1]
    power = abs(np.fft.rfft(frames * win, axis=-1) / win.sum()) ** 2
    return np.median(power.mean(axis=1), axis=0)


def smooth(db, rate):
    # Finite history inside the tile padding keeps random seeks deterministic.
    history = np.pad(db, ((0, 0), (24, 0)), mode="edge")
    state = history[:, : db.shape[1]].copy()
    attack, release = np.exp(-HOP / (rate * np.array([0.025, 0.150])))
    for delay in range(1, 25):
        frame = history[:, delay : delay + db.shape[1]]
        decay = np.where(abs(frame) > abs(state), attack, release)
        state = frame + (state - frame) * decay
    return state


def adjust(predicted, source, mask, times, rate, e, refs):
    if not e.auto_match or not any(r is not None for r in refs):
        return predicted * 10 ** (e.restore_gain_db / 20)
    s = e.selection
    left, right = refs
    confidence = 1 if left is not None and right is not None else 0.5
    if left is None:
        left = right
    if right is None:
        right = left
    u = np.clip((times - s.start) / (s.end - s.start), 0, 1)
    target = np.sqrt(left[:, None]) * (1 - u) + np.sqrt(right[:, None]) * u
    f = np.arange(len(left)) * rate / WINDOW
    reliable = (f < s.frequency[0]) | (f > s.frequency[1])
    energy = (abs(source) ** 2).mean(axis=0)
    power = (abs(predicted) ** 2).mean(axis=0)
    bank = bands(rate)
    # Follow surviving, correlated partials when their relative levels
    # are stable on both sides. Otherwise interpolate the band envelopes.
    stable = np.minimum(left, right)
    roots = np.flatnonzero(
        reliable
        & (stable == ndimage.maximum_filter1d(stable, 5))
        & (stable > max(1e-10, stable.max() * 0.01))
    )
    guided = np.zeros(len(left), dtype=bool)
    for root in roots[np.argsort(-stable[roots])]:
        if root < 2:
            continue
        region = slice(root - 1, root + 2)
        if not reliable[region].all():
            continue
        gain = np.sqrt(
            energy[region].sum(axis=0) / (np.square(target[region]).sum(axis=0) + 1e-12)
        )
        gain = ndimage.median_filter(gain, size=5)
        for k in range(root * 2, len(left), root):
            if guided[k] or reliable[k] or stable[k] < stable[root] * 0.005:
                continue
            ratio = (left[k] * right[root]) / (right[k] * left[root] + 1e-30)
            if 0.5 < ratio < 2:
                guided[k - 1 : k + 2] = True
                target[k - 1 : k + 2] *= np.clip(gain, 0.65, 1.5)
    desired = bank @ (target**2 * mask)
    actual = bank @ (power * mask)
    valid = (desired > 1e-10) & (actual > 1e-12)
    db = 10 * np.log10((desired + 1e-14) / (actual + 1e-14))
    db = np.where(valid, np.clip(db, -9, 9) * confidence, 0)
    # Smooth between active neighbors without averaging in empty bands.
    blur = lambda x: ndimage.gaussian_filter1d(x, 0.55, axis=0)
    db = blur(db) / np.maximum(blur(valid.astype(float)), 1e-9)
    gains = bank.T @ smooth(db, rate)
    gains = np.clip(gains + e.restore_gain_db, -12, 12)
    return predicted * np.power(10, gains / 20).astype("f")
