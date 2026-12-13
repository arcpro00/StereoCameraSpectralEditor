import pytest


def test_intervals(editor):
    app, i, _, _ = editor
    store = app.sessions[i].store
    assert not store.query(0, 10)
    v = app.set_selection(i, 0.25, 1.25)
    assert (v.start, v.end) == (2000, 10000)
    edits = [app.commit_edit(i) for _ in range(51)]
    for a, b in [(0, 2000), (10000, 16000)]:
        assert not store.query(a, b)
    for a, b in [(0, 2001), (2000, 10000), (3000, 5000), (0, 16000), (9999, 10001)]:
        assert store.query(a, b) == edits
    app.update_edit(i, edits[0].id, enabled=False)
    assert store.query(2000, 10000) == edits[1:]


@pytest.mark.parametrize(
    "args",
    [
        (-1, 1),
        (1, 1),
        (0, 3),
        (0, 1, (0, 4100)),
        (0, 1, (2, 1)),
        (0, 1, None, (-2, 1)),
        (0, 1, None, (0, 0)),
    ],
)
def test_invalid(editor, args):
    app, i, _, _ = editor
    with pytest.raises(ValueError):
        app.set_selection(i, *args)
