import numpy as np
import pytest

from stereocameraspectraleditor import Selection
from stereocameraspectraleditor.core.dsp import gaussian_ramp, spectral_weight


def test_gaussian():
    y = gaussian_ramp(np.arange(-1, 12), 10)
    assert y[0] == y[1] == 0
    assert y[-1] == y[-2] == 1
    assert np.all(np.diff(y[1:-1]) > 0)


def test_axes():
    f = np.arange(513, dtype=float)
    p = np.broadcast_to([-0.5, -0.45, 0, 0.45, 0.5], (513, 5))

    def weight(freq, pan):
        v = Selection(0, 100, freq, pan)
        mask = (
            ((f[:, None] >= freq[0]) & (f[:, None] <= freq[1]))
            & (p >= pan[0])
            & (p <= pan[1])
        )
        return spectral_weight(f, p, v, 1024, 1, mask)

    w = weight((100, 120), (-0.5, 0.5))
    assert w[99, 2] == w[100, 2] == w[120, 2] == 0
    assert 0 < w[101, 2] < w[103, 2] < w[104, 2] == 1
    assert w[110, 0] == w[110, 4] == 0
    assert 0 < w[110, 1] < w[110, 2] == 1
    assert weight((100, 102), (-0.02, 0.02))[101, 2] == 1
    assert weight((100, 101), (-1, 1))[100, 2] == 1
    assert np.all(weight((0, 512), (-1, 1)) == 1)


@pytest.mark.parametrize("value", [-0.01, 1.1, float("nan"), "bad"])
def test_validation(editor, value):
    app, i, _, _ = editor
    e = app.commit_edit(i)
    for fn, args in [
        (app.commit_edit, ()),
        (app.preview_edit, ()),
        (app.play, (0, 1)),
        (app.update_edit, (e.id,)),
    ]:
        with pytest.raises(ValueError):
            fn(i, *args, feather=value)
    assert app.get_edits(i) == [e]
