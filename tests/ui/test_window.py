from PySide6.QtCore import QRectF

from stereocameraspectraleditor.ui.window import Window


def test_selection(qtbot, tmp_path, source):
    w = Window(tmp_path / "ui.db")
    qtbot.addWidget(w)
    w.show()
    w.open(source)
    qtbot.waitUntil(lambda: w.pending is None)
    assert w.sid, w.statusBar().currentMessage()
    w.views[0][0].getViewBox().selected.emit(QRectF(0.1, 300, 1, 500))
    w.views[1][0].getViewBox().selected.emit(QRectF(0.2, -1, 1, 0.5))
    assert w.views[0][2].rect() == QRectF(0.2, 300, 1, 500)
    assert w.views[1][2].rect() == QRectF(0.2, -1, 1, 0.5)
    assert not w.editor.get_edits(w.sid)
    w.change("commit")
    qtbot.waitUntil(lambda: w.pending is None)
    assert w.edits.count() == 2
    assert w.method.currentData() == "inpainting" and w.strength[1].value() == 0.5
    w.method.setCurrentIndex(1)
    w.bulk()
    qtbot.waitUntil(lambda: w.pending is None)
    w.edits.setCurrentIndex(1)
    w.load_edit()
    assert w.method.currentData() == "temporal median"


def test_mouse(qtbot, tmp_path, source):
    from PySide6.QtCore import QPoint, Qt

    w = Window(tmp_path / "drag.db")
    qtbot.addWidget(w)
    w.show()
    w.open(source)
    qtbot.waitUntil(lambda: w.sid is not None)
    viewport = w.views[0][0].viewport()
    start = QPoint(250, 80)
    end = QPoint(700, 170)
    qtbot.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
    qtbot.mouseMove(viewport, end)
    qtbot.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end)
    v = w.session.selection
    assert 0 < v.start < v.end < 16000
    assert 0 < v.frequency[0] < v.frequency[1] < 4000


def test_resume_button(qtbot, tmp_path, source, editor):
    w = Window(tmp_path / "resume.db")
    qtbot.addWidget(w)
    w.show()
    w.open(source)
    qtbot.waitUntil(lambda: w.sid is not None)
    assert not w.resume_button.isEnabled()
    output = editor[-1]
    player = w.editor.player
    player.output = lambda **kw: output
    output.hook = lambda: player.cancel.wait(3)
    w.play(True)
    qtbot.waitUntil(lambda: bool(output.blocks) and w.pending is None)
    w.job(w.editor.stop)
    qtbot.waitUntil(w.resume_button.isEnabled)
    output.hook = None
    w.resume_button.click()
    qtbot.waitUntil(lambda: w.pending is None and player.position == 16000)
    assert not w.resume_button.isEnabled()
    assert sum(map(len, output.blocks)) == 15744


def test_feather(qtbot, tmp_path, source):
    w = Window(tmp_path / "feather.db")
    qtbot.addWidget(w)
    w.show()
    w.open(source)
    qtbot.waitUntil(lambda: w.sid is not None)
    assert w.feather.value() == 0
    w.feather.setValue(50)
    assert all(roi.margins for _, _, roi, _ in w.views)
    w.change("commit")
    qtbot.waitUntil(lambda: w.pending is None)
    assert w.feather.value() == 0
    w.edits.setCurrentIndex(1)
    w.load_edit()
    assert w.feather.value() == 50
    w.feather.setValue(25)
    w.change("update")
    qtbot.waitUntil(lambda: w.pending is None)
    assert w.editor.get_edits(w.sid)[0].feather == 0.25


def test_advanced_methods(qtbot, tmp_path, source):
    w = Window(tmp_path / "advanced.db")
    qtbot.addWidget(w)
    w.open(source)
    qtbot.waitUntil(lambda: w.sid is not None)
    for method in ("phase refined", "harmonic"):
        w.method.setCurrentIndex(w.method.findData(method))
        w.change("commit")
        qtbot.waitUntil(lambda: w.pending is None)
        w.edits.setCurrentIndex(w.edits.count() - 1)
        w.load_edit()
        assert w.method.currentData() == method


def test_matching(qtbot, tmp_path, source):
    w = Window(tmp_path / "levels.db")
    qtbot.addWidget(w)
    w.open(source)
    qtbot.waitUntil(lambda: w.sid is not None)
    assert w.auto_match.isChecked() and w.gain.value() == 0
    w.gain.setValue(3)
    w.auto_match.setChecked(False)
    w.change("commit")
    qtbot.waitUntil(lambda: w.pending is None)
    w.edits.setCurrentIndex(1)
    w.load_edit()
    assert w.gain.value() == 3 and not w.auto_match.isChecked()
    w.method.setCurrentIndex(1)
    assert not w.gain.isEnabled() and not w.auto_match.isEnabled()
