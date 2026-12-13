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


def component(x, offset, rate, s, strength=1, repair=0, fade_edges=True):
    f, _, z = spectrum(x, rate)
    m = np.abs(z)
    p = pan(m)
    mask = (
        ((f >= s.frequency[0]) & (f <= s.frequency[1]))[:, None]
        & (p >= s.stereo[0])
        & (p <= s.stereo[1])
    )
    delta = remove(z, m, strength, repair) * mask
    y = signal.istft(delta, rate, nperseg=WINDOW, noverlap=WINDOW - HOP)[1].T[: len(x)]
    t = np.arange(len(x)) + offset
    if not fade_edges:
        return y * ((t >= s.start) & (t < s.end))[:, None]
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
