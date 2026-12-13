from .dsp import reconstruct
from .levels import adjust
from .store import PAINT

"""Multiresolution phase and harmonic repair on an absolute sample grid."""

from concurrent.futures import CancelledError

import numpy as np
from scipy import ndimage, signal

from .dsp import HOP, WINDOW, pan, spectral_weight
from .store import HARMONIC

SIZES = (512, 1024, 2048, 4096, 8192)
TILE = 32768
PAD = 8192
TAU = 2 * np.pi


def context(s, rate):
    return int(np.clip(2 * (s.end - s.start), rate * 0.2, rate * 2))


def transform(x, n):
    return signal.stft(
        x.T, nperseg=n, noverlap=n * 3 // 4, boundary=None, padded=False
    )[2]


def inverse(z, n):
    # Discard padded edge frames after overlap-add.
    return signal.istft(z, nperseg=n, noverlap=n * 3 // 4)[1].T


def wrap(x):
    return (x + np.pi) % TAU - np.pi


def boundary(x, n, offset, left):
    hop = n // 4
    if len(x) < n + hop:
        return None
    if left:
        trim = (len(x) - n) % hop
        x = x[trim:]
        offset += trim
    z = transform(x, n)
    j = -1 if left else 0
    center = offset + n // 2 + (z.shape[2] - 1 if left else 0) * hop
    expected = TAU * np.arange(z.shape[1]) * hop / n
    cross = (z[:, :, 1:] * z[:, :, :-1].conj()).sum(axis=0)
    increments = expected[:, None] + wrap(np.angle(cross) - expected[:, None])
    # Follow the local frequency, downweighting frames far from the edge.
    weights = np.arange(1, z.shape[2], dtype=float)
    if not left:
        weights = weights[::-1]
    weights = (weights / weights.max()) ** 6
    advance = np.average(increments, axis=1, weights=weights) / hop
    magnitude = np.abs(z)
    level = magnitude.mean(axis=0)
    stability = level.mean(axis=1) / (level.mean(axis=1) + level.std(axis=1) + 1e-12)
    mag = np.average(
        magnitude, axis=2, weights=np.r_[weights, 1] if left else np.r_[1, weights]
    )
    return center, mag, np.angle(z[:, :, j]).astype(float), advance, stability


def peaks(mag):
    level = mag.sum(axis=0)
    return signal.find_peaks(level, height=max(1e-8, level.max() * 0.015))[0]


def harmonic_links(mag, omega, rate, band):
    """Match multiple independent harmonic series to surviving fundamentals."""
    ids = peaks(mag)
    hz = omega * rate / TAU
    links = {}
    for root in ids:
        f = hz[root]
        if not 35 <= f <= 2000 or band[0] <= f <= band[1]:
            continue
        ratios = hz[ids] / f
        orders = np.rint(ratios)
        match = (orders >= 2) & (orders <= 24) & (abs(ratios - orders) < 0.025)
        if not match.any():
            continue
        score = mag[:, ids[match]].sum() * mag[:, root].sum()
        for k, h in zip(ids[match], orders[match]):
            if band[0] <= hz[k] <= band[1] and score > links.get(k, (0,))[0]:
                links[k] = (score, root, int(h))
    return links


def track_guide(z, root, ch, rate, band):
    """Follow a local ridge across adjacent bins, referenced to the Hann center."""
    n = 2 * (z.shape[1] - 1)
    bins = np.arange(max(1, root - 2), min(root + 3, z.shape[1]))
    hz = bins * rate / n
    bins = bins[(hz < band[0]) | (hz > band[1])]
    if not len(bins):
        return z[ch, root]
    scores = abs(z[ch, bins]) / (1 + 0.15 * abs(bins - root)[:, None])
    ridge = bins[ndimage.median_filter(scores.argmax(axis=0), size=3)]
    return z[ch, ridge, np.arange(z.shape[2])] * np.where((ridge - root) % 2, -1, 1)


def predict(pair, z, times, rate, s, harmonic):
    l, r = pair
    a, ma, pa, wa, sa = l or r
    b, mb, pb, wb, sb = r or l
    dt = times - a
    u = np.clip(dt / max(b - a, 1), 0, 1) if l and r else np.zeros_like(dt, dtype=float)
    blend = u * u * (3 - 2 * u)
    mag = ma[..., None] + (mb - ma)[..., None] * blend
    strength = (ma + mb) / 2
    ids = peaks(strength)
    owners = np.arange(len(wa))
    if len(ids):
        nearest = ids[np.searchsorted((ids[1:] + ids[:-1]) / 2, owners)]
        owners = np.where(abs(nearest - owners) <= 2, nearest, owners)
    # Integrate linearly varying peak frequencies and distribute residual
    # phase error over the gap, retaining each bin's relative phase.
    w0, w1 = wa[owners], wb[owners]
    phase = pa[..., None] + w0[:, None] * dt
    if l and r:
        phase += 0.5 * (w1 - w0)[:, None] * dt * u
        phase += wrap(pb - pa - 0.5 * (w0 + w1) * (b - a))[..., None] * blend
    confidence = np.minimum(sa, sb)
    if harmonic and l and r:
        links = harmonic_links(strength, (wa + wb) / 2, rate, s.frequency)
        for k, (_, root, h) in links.items():
            if confidence[root] < 0.55 or confidence[k] < 0.5:
                continue
            ch = np.argmax(strength[:, root])
            guide = track_guide(z, root, ch, rate, s.frequency)
            ref = mag[ch, root]
            gain = np.clip(abs(guide) / (ref + 1e-10), 0, 2)
            reliability = np.clip((gain - 0.15) * 2, 0, 1)
            # Integer phase multiplication retains vibrato through phase wraps.
            residual = np.unwrap(np.angle(guide * np.exp(-1j * phase[ch, root])))
            group = owners == k
            # Resolve the partial's cycle count relative to the guide, even
            # when the independent endpoint predictions disagree by turns.
            relative = pa[:, group] - h * pa[ch, root]
            drift = wrap(pb[:, group] - h * pb[ch, root] - relative)
            tracked = (
                h * (phase[ch, root] + residual)
                + relative[..., None]
                + drift[..., None] * blend
            )
            phase[:, group] += wrap(tracked - phase[:, group]) * reliability
            mag[:, group] *= 1 + (gain - 1) * reliability
    return (mag * np.exp(1j * phase)).astype("complex64"), confidence[owners]


def repair(x, offset, rate, e, edges, cancel, refs=(None, None)):
    s = e.selection
    if e.restoration_method != PAINT:
        total = np.zeros_like(x)
        weights = np.zeros(len(x))
        for n, pair in edges.items():
            if cancel and cancel():
                raise CancelledError
            if not any(item is not None for item in pair):
                continue
            z = transform(x, n)
            times = offset + n // 2 + np.arange(z.shape[-1]) * (n // 4)
            predicted, confidence = predict(
                pair, z, times, rate, s, e.restoration_method == HARMONIC
            )
            # Favor frequency resolution on stable low tones and time resolution
            # around attacks. Blend in time on the shared sample grid.
            energy = abs(predicted).sum(axis=(0, 2))
            stable = np.average(confidence, weights=energy + 1e-12)
            freq = np.average(np.arange(len(energy)) * rate / n, weights=energy + 1e-12)
            flux = np.maximum(0, np.diff(abs(z).sum(axis=(0, 1)), prepend=0))
            attack = np.clip(flux / (abs(z).sum(axis=(0, 1)) + 1e-9), 0, 1)
            target = np.clip(rate * 12 / max(freq, 1), 512, 8192)
            scale = 2 ** (-abs(np.log2(n / target)))
            w = scale * (0.1 + stable) * (1 - attack) + attack * 512 / n
            y = inverse(predicted, n)
            idx = slice(n // 2, n // 2 + len(y))
            weight = np.interp(np.arange(len(y)), times - times[0], w)
            # Penalize disagreement with the accumulated prediction.
            if n > 512:
                prev = total[idx] / np.maximum(weights[idx, None], 1e-9)
                diff = ndimage.uniform_filter1d(abs(prev - y).sum(axis=1), 256)
                weight /= 1 + diff / (
                    ndimage.uniform_filter1d(abs(y).sum(axis=1), 256) + 1e-6
                )
            total[idx] += y * weight[:, None]
            weights[idx] += weight
        y = total / np.maximum(weights[:, None], 1e-9)
    z = transform(x, WINDOW)
    f = np.fft.rfftfreq(WINDOW, 1 / rate)
    p = pan(abs(z))
    mask = (
        ((f >= s.frequency[0]) & (f <= s.frequency[1]))[:, None]
        & (p >= s.stereo[0])
        & (p <= s.stereo[1])
    )
    t = offset + WINDOW // 2 + np.arange(z.shape[-1]) * HOP
    if e.restoration_method == PAINT:
        estimate = reconstruct(edges, t)
    else:
        target = transform(y.astype("f"), WINDOW)
        inside = mask & (t >= s.start) & (t < s.end)
        magnitude = abs(target)
        lock = magnitude.sum(axis=0)
        lock = 0.8 * lock / (lock.max(axis=0) + 1e-12)
        estimate = target
        for _ in range(8):
            if cancel and cancel():
                raise CancelledError
            wave = inverse(np.where(inside, estimate, z), WINDOW)
            projected = transform(
                np.pad(wave, ((WINDOW // 2, WINDOW // 2), (0, 0))), WINDOW
            )
            # Shared channel rotation preserves predicted stereo phase differences.
            rotation = np.angle((projected * target.conj()).sum(axis=0))
            estimate = target * np.exp(1j * rotation * (1 - lock))
    if e.auto_match or e.restore_gain_db:
        estimate = adjust(estimate, z, mask, t, rate, e, refs)
    if e.feather:
        mask = spectral_weight(f, p, s, rate, e.feather, mask)
    delta = inverse((z - e.restoration * estimate) * mask * e.removal, WINDOW)
    return delta[PAD - WINDOW // 2 : PAD - WINDOW // 2 + TILE]
