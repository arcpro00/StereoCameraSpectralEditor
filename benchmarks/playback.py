"""Cold playback with a paced output substituting for PortAudio."""

import sys
import tracemalloc
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

import numpy as np
import soundfile as sf

from stereocameraspectraleditor import Editor
from stereocameraspectraleditor.core.player import Player


class Paced:
    def __init__(self, samplerate, latency, **kwargs):
        self.reserve = latency if isinstance(latency, float) else 0.02
        self.rate = samplerate

    def __enter__(self):
        self.deadline = perf_counter()
        return self

    def __exit__(self, *args):
        pass

    def write(self, x):
        late = perf_counter() - self.deadline > self.reserve
        if late:
            self.deadline = perf_counter()
        self.deadline += len(x) / self.rate
        sleep(max(0, self.deadline - perf_counter()))
        return late


def run(path, n, overlap):
    player = Player(Paced)
    app = Editor(":memory:", player=player)
    i, _ = app.open_session(path)
    for j in range(n):
        a, b = (
            (0.5 + 0.003 * j, 1.5 - 0.003 * j)
            if overlap
            else (0.5 + j / n, 0.5 + (j + 0.8) / n)
        )
        app.commit_edit(
            i,
            app.set_selection(i, a, b, (300, 4000)),
            restoration=0.5,
            auto_match="--match" in sys.argv,
            feather=0.5 if "--feather" in sys.argv else 0,
            restoration_method="harmonic" if "--harmonic" in sys.argv else "inpainting",
        )
    app._cancel_warm()
    tracemalloc.start()
    app.play(i, 0.5, 1.5)
    player.thread.join()
    if player.error:
        raise player.error
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    print(
        n,
        overlap,
        round(player.startup * 1000),
        player.peak_frames,
        round(peak / 1e6, 2),
        player.underruns,
        player.refills,
        flush=True,
    )
    app.close()


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        path = Path(folder) / "audio.wav"
        sf.write(path, np.random.default_rng(42).normal(0, 0.1, (96000, 2)), 48000)
        print(
            "edits overlap startup_ms queue_capacity_used_frames peak_MB simulated_late refills"
        )
        for n in [1, 6, 10, 20, 50]:
            for overlap in [False, True]:
                run(path, n, overlap)
