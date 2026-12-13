from pathlib import Path

from PySide6.QtWidgets import QApplication

from .ui.window import Window


def run():
    app = QApplication([])
    folder = Path.home() / ".stereo-camera"
    folder.mkdir(exist_ok=True)
    window = Window(folder / "sessions.sqlite")
    window.show()
    app.exec()
