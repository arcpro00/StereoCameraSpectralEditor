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
