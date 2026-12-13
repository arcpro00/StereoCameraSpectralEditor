import numpy as np
from scipy import ndimage, signal

WINDOW = 1024
HOP = 256
CONTEXT = 2 * WINDOW


def spectrum(x, rate):
    return signal.stft(x.T, rate, nperseg=WINDOW, noverlap=WINDOW - HOP)


def pan(m):
    return (m[1] - m[0]) / (m[1] + m[0] + 1e-20)


def restore(m):
    # Estimate sustained partials underneath short transients.
    return np.minimum(m, ndimage.median_filter(m, size=(1, 1, 9)))


def remove(z, m, strength, repair):
    if repair:
        z = z * (1 - repair * restore(m) / (m + 1e-20))
    return z * strength


def gaussian_ramp(distance, width):
    """Truncated three-sigma Gaussian rising from zero to one inside an edge."""
    fraction = np.clip(distance / width, 0, 1)
    base = np.exp(-4.5)
    return np.clip((np.exp(-4.5 * (1 - fraction) ** 2) - base) / (1 - base), 0, 1)


def axis_weight(values, bounds, limits, width):
    low, high = bounds
    width = min(width, (high - low) / 2)
    weight = np.ones_like(values)
    if low > limits[0]:
        weight *= gaussian_ramp(values - low, width)
    if high < limits[1]:
        weight *= gaussian_ramp(high - values, width)
    return weight


def spectral_weight(f, p, s, rate, feather, mask):
    bins = np.flatnonzero((f >= s.frequency[0]) & (f <= s.frequency[1]))
    weight = mask.astype(np.float32)
    if len(bins) > 2:
        # Keep at least one full-strength bin, even for narrow bands.
        low, high = s.frequency
        center = f[bins[len(bins) // 2]]
        width = min(4 * feather * rate / WINDOW, center - low, high - center)
        weight *= axis_weight(f, s.frequency, (0, rate / 2), width)[:, None]
    if s.stereo != (-1, 1):
        weight *= axis_weight(p, s.stereo, (-1, 1), 0.1 * feather)
    return weight


def component(
    x, offset, rate, s, strength=1, repair=0, fade_edges=True, anchors=None, feather=0
):
    f, _, z = spectrum(x, rate)
    m = np.abs(z)
    p = pan(m)
    mask = (
        ((f >= s.frequency[0]) & (f <= s.frequency[1]))[:, None]
        & (p >= s.stereo[0])
        & (p <= s.stereo[1])
    )
    if feather and fade_edges:
        mask = spectral_weight(f, p, s, rate, feather, mask)
    if anchors:
        times = offset + np.arange(z.shape[-1]) * HOP
        delta = (z - repair * reconstruct(anchors, times)) * strength * mask
    else:
        delta = remove(z, m, strength, repair) * mask
    y = signal.istft(delta, rate, nperseg=WINDOW, noverlap=WINDOW - HOP)[1].T[: len(x)]
    t = np.arange(len(x)) + offset
    if not fade_edges:
        return y * ((t >= s.start) & (t < s.end))[:, None]
    if feather:
        width = min(max(0.003, 0.04 * feather) * rate, (s.end - s.start + 1) // 2)
        distance = np.minimum(t - s.start + 1, s.end - t)
        return y * gaussian_ramp(distance, width)[:, None].astype("f")
    fade = np.clip(np.minimum(t - s.start + 1, s.end - t) / max(1, rate * 0.003), 0, 1)
    return y * fade[:, None].astype("f")


def overview(file, columns=1000):
    # Sample bounded windows so long recordings fit in memory.
    width = min(columns, max(1, file.frames // HOP))
    freq = np.zeros((WINDOW // 2 + 1, width))
    stereo = np.zeros((101, width))
    for j in range(width):
        file.seek(max(0, int((j + 0.5) * file.frames / width) - WINDOW // 2))
        x = file.read(WINDOW, dtype="float32", fill_value=0)
        m = np.abs(np.fft.rfft(x.T * np.hanning(WINDOW)))
        freq[:, j] = m.sum(axis=0)
        stereo[:, j] = np.bincount(
            np.rint((pan(m) + 1) * 50).astype(int), weights=freq[:, j], minlength=101
        )
    return tuple(20 * np.log10(a / max(a.max(), 1e-9) + 1e-6) for a in (freq, stereo))


def anchor(x, offset, rate, left):
    # Only complete Hann windows outside the damaged interval contribute.
    z = spectrum(x, rate)[2][..., 2:-2]
    edge = -1 if left else 0
    center = offset + len(x) - WINDOW // 2 if left else offset + WINDOW // 2
    # Pool inter-frame phase increments across channels to retain stereo phase.
    advance = np.angle((z[..., 1:] * z[..., :-1].conj()).sum(axis=(0, 2)))
    magnitude = np.median(abs(z), axis=-1)
    return center, magnitude, np.angle(z[..., edge]), advance


def reconstruct(anchors, times):
    def predict(item):
        center, mag, phase, advance = item
        return mag[..., None] * np.exp(
            1j * (phase[..., None] + advance[:, None] * ((times - center) / HOP))
        )

    if len(anchors) == 1:
        return predict(anchors[0])
    left, right = anchors
    weight = np.clip((times - left[0]) / (right[0] - left[0]), 0, 1)
    weight = weight * weight * (3 - 2 * weight)
    return predict(left) * (1 - weight) + predict(right) * weight
