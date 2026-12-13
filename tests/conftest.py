import numpy as np
import pytest
import soundfile as sf

from stereocameraspectraleditor import Editor
from stereocameraspectraleditor.core.player import Player


class Output:
    def __init__(self, **kwargs):
        self.blocks = []
        self.hook = None

    def __enter__(self):
        self.blocks = []
        return self

    def __exit__(self, *args):
        pass

    def write(self, x):
        self.blocks.append(x)
        if self.hook:
            self.hook()


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "mix.wav"
    t = np.arange(16000) / 8000
    sf.write(
        path, 0.4 * np.sin(2 * np.pi * t[:, None] * [500, 1500]), 8000, subtype="FLOAT"
    )
    return path


@pytest.fixture
def editor(tmp_path, source):
    output = Output()
    app = Editor(tmp_path / "db", chunk_size=4096, player=Player(lambda **kw: output))
    sid, _ = app.open_session(source)

    def listen(mode, a=0, b=2):
        app.play(sid, a, b, mode)
        app.player.thread.join(5)
        assert not app.player.thread.is_alive()
        assert app.player.error is None
        return np.concatenate(output.blocks)

    yield app, sid, listen, output
    app.close()
