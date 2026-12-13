"""Run with uv run python benchmarks/audio.py."""

from pathlib import Path
from tempfile import TemporaryDirectory
from timeit import repeat

import numpy as np
import soundfile as sf

from stereocameraspectraleditor import Editor


def measure(name, fn, n):
    print(name, round(1000 * min(repeat(fn, number=n, repeat=3)) / n, 5), "ms")


def benchmark(path, size):
    app = Editor(":memory:", size)
    i, _ = app.open_session(path)
    s = app.sessions[i]
    print(size, "frames")
    app.set_selection(i, 30, 30.2)
    measure("filter", lambda: app.update_filter(i, (300, 3000), (-0.5, 0.5)), 1000)
    measure("preview with restoration", lambda: app.preview_edit(i, restoration=0.6), 3)
    measure(
        "inpainting preview",
        lambda: app.preview_edit(i, restoration=0.6, restoration_method="inpainting"),
        3,
    )
    app.commit_edit(i)
    measure("uncached edited chunk", lambda: s.process(1440000, 1440000 + size), 10)
    for _ in range(49):
        app.commit_edit(i)
    measure("50 overlaps", lambda: s.store.query(1440000, 1449600), 1000)
    app.close()


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        path = Path(folder) / "mix.wav"
        with sf.SoundFile(path, "w", 48000, 2) as f:
            x = np.random.default_rng(7).normal(0, 0.1, (48000, 2))
            for _ in range(60):
                f.write(x)
        for size in (4096, 8192, 16384):
            benchmark(path, size)
