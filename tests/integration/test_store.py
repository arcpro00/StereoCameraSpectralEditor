def test_changes(editor, source):
    app, i, listen, _ = editor
    a = app.commit_edit(i, app.set_selection(i, 0, 0.2))
    b = app.commit_edit(i, removal=0.5)
    app.close_session(i)
    app.open_session(source)
    s = app.sessions[i]
    assert s.store.query(0, 1600) == [a, b]
    listen("edited")
    assert len(s.cache) == 4
    moved = app.update_edit(i, a.id, app.set_selection(i, 1.8, 2))
    assert set(s.cache) == {(i, 1, 1), (i, 2, 1)}
    assert s.store.query(0, 1600) == [b]
    listen("edited")
    app.delete_edit(i, b.id)
    assert (i, 0, 1) not in s.cache
    app.close_session(i)
    app.open_session(source)
    assert app.get_edits(i) == [moved]


def test_context_dependency(editor):
    app, i, listen, _ = editor
    first = app.commit_edit(i, app.set_selection(i, 0.45, 0.51, (400, 600)))
    app.commit_edit(i, app.set_selection(i, 0.512, 0.65, (450, 510)), restoration=0.6)
    listen("edited")
    session = app.sessions[i]
    assert (i, 1, 1) in session.cache
    app.delete_edit(i, first.id)
    assert (i, 1, 1) not in session.cache
    assert (i, 3, 1) in session.cache
