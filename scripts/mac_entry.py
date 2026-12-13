"""Finder entry point and isolated verification of a frozen app."""

import sys
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory

from stereocameraspectraleditor.main import run as launch


def smoke():
    import numpy as np
    import soundfile as sf
    from PySide6.QtWidgets import QApplication

    from stereocameraspectraleditor.core.audio import ffmpeg_path
    from stereocameraspectraleditor.ui.window import Window

    app = QApplication([])
    with TemporaryDirectory() as folder:
        root = Path(folder)
        source = root / "source.wav"
        camera = root / "camera.mkv"
        sf.write(source, np.random.default_rng(1).normal(0, 0.1, (16000, 2)), 8000)
        run(
            [ffmpeg_path(), "-v", "error", "-i", source, "-c:a", "copy", camera],
            check=True,
        )
        window = Window(root / "test.sqlite")
        window.show()
        app.processEvents()

        class Output:
            frames = 0

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def write(self, data):
                self.frames += len(data)

        def check():
            editor = window.editor
            sid, _ = editor.open_session(source)
            editor.close_session(sid)
            sid, m = editor.open_session(camera)
            editor.set_selection(sid, 0.5, 1.5)
            edit = editor.commit_edit(
                sid,
                restoration_method="inpainting",
                restoration=0.5,
                feather=0.5,
                auto_match=True,
                restore_gain_db=1.5,
            )
            editor.close_session(sid)
            editor.open_session(camera)
            if editor.get_edits(sid) != [edit]:
                raise RuntimeError("Persistence failure")
            for method in ("phase refined", "harmonic"):
                editor.update_edit(sid, edit.id, restoration_method=method)
                audio = editor.preview_edit(
                    sid,
                    edit.selection,
                    restoration_method=method,
                    restoration=0.5,
                    replace_id=edit.id,
                    auto_match=True,
                    restore_gain_db=1.5,
                )
                if not np.isfinite(audio).all():
                    raise RuntimeError("Invalid restoration")
            output = Output()
            editor.player.output = lambda **kw: output
            editor.play(sid, 0, m.duration)
            editor.player.thread.join(15)
            if editor.player.error or output.frames != m.frames:
                raise RuntimeError("Playback failed") from editor.player.error
            editor.render(sid, root / "output.wav")
            if sf.info(root / "output.wav").frames != m.frames:
                raise RuntimeError("Render failure")

        try:
            window.pool.submit(check).result()
        finally:
            window.close()
    print("Bundle smoke test passed", flush=True)


if __name__ == "__main__":
    if "--smoke-test" in sys.argv:
        smoke()
    else:
        launch()
