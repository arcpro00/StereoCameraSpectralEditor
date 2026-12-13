from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
import soundfile as sf

from stereocameraspectraleditor import Editor


def run(folder, rate, depth):
    t = np.arange(rate * 2) / rate
    phase = 2 * np.pi * 440.3 * t + depth * np.sin(2 * np.pi * 5 * t)
    base = 0.35 * np.cos(phase)
    target = 0.2 * np.cos(phase * 2 + 0.4)
    a, b = int(rate * 0.8), int(rate * 1.2)
    mix = base + target
    mix[a:b] = base[a:b]
    path = folder / "gap.wav"
    sf.write(path, np.stack([mix, mix * 0.7], axis=1), rate, subtype="FLOAT")
    app = Editor(":memory:")
    i, _ = app.open_session(path)
    app.set_selection(i, 0.8, 1.2, (730, 1040))
    for method in ["inpainting", "phase refined", "harmonic"]:
        start = perf_counter()
        y = app.preview_edit(i, restoration=1, restoration_method=method)
        print(
            rate,
            depth,
            method,
            round((perf_counter() - start) * 1000),
            np.mean((y[:, 0] - base[a:b] - target[a:b]) ** 2),
        )
    app.close()


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        for rate in (8000, 48000):
            for depth in (0, 0.6):
                run(Path(folder), rate, depth)
