import sys

from stereocameraspectraleditor.core.audio import ffmpeg_path


def test_helper_location(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert ffmpeg_path() == "ffmpeg"
    root = tmp_path / "Application with spaces" / "Contents" / "Frameworks"
    monkeypatch.setattr(sys, "frozen", True)
    monkeypatch.setattr(sys, "_MEIPASS", str(root), raising=False)
    assert ffmpeg_path() == str(root / "ffmpeg")
