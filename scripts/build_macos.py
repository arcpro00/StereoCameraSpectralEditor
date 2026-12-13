"""Build a private arm64 distribution from the repository root."""

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tomllib
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
DIST = ROOT / "dist"
NAME = "Stereo Camera Spectral Editor"
FF = "ffmpeg-8.0.1"
DIGEST = "05ee0b03119b45c0bdb4df654b96802e909e0a752f72e4fe3794f487229e5a41"
FLAGS = [
    "--disable-autodetect",
    "--disable-network",
    "--disable-doc",
    "--disable-debug",
    "--disable-ffplay",
    "--disable-ffprobe",
    "--disable-devices",
    "--disable-everything",
    "--enable-ffmpeg",
    "--enable-protocol=file",
    "--enable-demuxer=mov,matroska,avi,mpegts,mpegps,flv,aac,mp3,asf,ogg,wav,mxf",
    "--enable-decoder=aac,aac_latm,alac,ac3,eac3,mp2,mp3,opus,vorbis,flac,pcm_*,wmav2",
    "--enable-parser=aac,aac_latm,ac3,mpegaudio,opus,vorbis,flac,h264,hevc",
    "--enable-filter=aresample,aformat,anull",
    "--enable-encoder=pcm_f32le,pcm_s16le",
    "--enable-muxer=wav,matroska",
]


def run(*cmd, **kwargs):
    subprocess.run(cmd, check=True, **kwargs)


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def helper():
    archive = BUILD / f"{FF}.tar.xz"
    if not archive.exists():
        run(
            "curl",
            "-fLsS",
            f"https://ffmpeg.org/releases/{archive.name}",
            "-o",
            archive,
        )
    if checksum(archive) != DIGEST:
        raise ValueError(f"Invalid source archive {archive}")
    folder = BUILD / FF
    if not (folder / "ffmpeg").exists():
        run("tar", "-xf", archive, "-C", BUILD)
        run("./configure", *FLAGS, cwd=folder)
        run("make", "-j8", "ffmpeg", cwd=folder)
    return folder / "ffmpeg"


def freeze(binary):
    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--windowed",
        "--onedir",
        "--name",
        NAME,
        "--target-arch",
        "arm64",
        "--osx-bundle-identifier",
        "com.arcpro00.stereocameraspectraleditor",
        "--specpath",
        str(BUILD),
        "--workpath",
        str(BUILD / "freeze"),
        "--distpath",
        str(BUILD / "products"),
        "--paths",
        str(ROOT / "src"),
        "--add-binary",
        f"{binary}:.",
        "--collect-data",
        "pyqtgraph",
    ]
    for package in [
        "readline",
        "numba",
        "llvmlite",
        "sklearn",
        "librosa",
        "matplotlib",
        "pytest",
        "IPython",
        "tkinter",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtPdf",
        "PySide6.QtMultimedia",
    ]:
        args.extend(["--exclude-module", package])
    run(
        *args,
        ROOT / "scripts/mac_entry.py",
        env={**os.environ, "PYINSTALLER_CONFIG_DIR": str(BUILD / "cache")},
    )
    return BUILD / "products" / f"{NAME}.app"


def notices(folder):
    folder.mkdir()
    shutil.copy(ROOT / "LICENSE", folder)
    shutil.copy(ROOT / "scripts/PortAudio-LICENSE.txt", folder)
    shutil.copy(BUILD / f"{FF}.tar.xz", folder)
    for license_name in ("COPYING.LGPLv2.1", "COPYING.LGPLv3", "COPYING.GPLv3"):
        shutil.copy(BUILD / FF / license_name, folder)
    shutil.copy(Path(os.__file__).parent / "LICENSE.txt", folder / "Python-LICENSE.txt")
    prefix = Path(sys.base_prefix)
    for lib in (
        "icu",
        "libffi",
        "libmpdec",
        "libexpat",
        "libsqlite",
        "ncurses",
        "bzip2",
        "openssl",
        "liblzma",
        "libzlib",
    ):
        for record in (prefix / "conda-meta").glob(f"{lib}-*.json"):
            licenses = prefix / "pkgs" / record.stem / "info/licenses"
            if licenses.is_dir():
                shutil.copytree(licenses, folder / record.stem)
    names = [
        "numpy",
        "scipy",
        "pyqtgraph",
        "sounddevice",
        "soundfile",
        "cffi",
        "pycparser",
        "PySide6-Essentials",
        "PySide6-Addons",
        "shiboken6",
        "pyinstaller",
        "packaging",
        "setuptools",
        "colorama",
    ]
    lines = [
        "FFmpeg 8.0.1 (LGPL 2.1 or later). Unmodified source included. Extract, then run inside its folder:",
        "./configure " + " ".join(FLAGS).replace("*", "\\*"),
        "make -j8 ffmpeg",
        "Qt, PySide and Shiboken (LGPLv3): https://download.qt.io/official_releases/qt/ and https://download.qt.io/official_releases/QtForPython/",
        "libsndfile (LGPL): https://github.com/libsndfile/libsndfile/releases",
        "PortAudio: https://www.portaudio.com/license.html",
        "Python: https://www.python.org/downloads/source/",
        "Runtime and build dependencies:",
    ]
    for name in names:
        dist = distribution(name)
        lines.append(
            f"{name} {dist.version} https://pypi.org/project/{name}/{dist.version}/"
        )
        for item in dist.files or []:
            if item.name.lower().startswith(
                ("license", "copying", "notice")
            ) and item.suffix not in (".py", ".pyc"):
                target = folder / name / str(item).replace("../", "")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(dist.locate_file(item), target)
    (folder / "SOURCES.txt").write_text("\n".join(lines) + "\n")


def verify(app):
    run("codesign", "--verify", "--deep", "--strict", app)
    for path in app.rglob("*"):
        if path.is_symlink():
            if not path.resolve(strict=True).is_relative_to(app.resolve()):
                raise ValueError(path)
            continue
        if not path.is_file():
            continue
        with path.open("rb") as f:
            if f.read(4) not in (bytes.fromhex("cffaedfe"), bytes.fromhex("cafebabe")):
                continue
        deps = subprocess.check_output(["otool", "-L", path], text=True)
        for line in deps.splitlines()[1:]:
            lib = line.strip().split(" (compatibility")[0]
            if lib.startswith("/") and not lib.startswith(
                ("/usr/lib/", "/System/Library/")
            ):
                raise ValueError((path, lib))
    with TemporaryDirectory() as home:
        run(
            app / "Contents/MacOS" / NAME,
            "--smoke-test",
            cwd=home,
            env={
                "HOME": home,
                "PATH": "/usr/bin:/bin",
                "QT_QPA_PLATFORM": "offscreen",
                "LANG": "en_US.UTF-8",
            },
            timeout=90,
        )


def package(app):
    DIST.mkdir(exist_ok=True)
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    plist = app / "Contents/Info.plist"
    run("plutil", "-replace", "CFBundleShortVersionString", "-string", version, plist)
    run("codesign", "--force", "--sign", "-", app)
    archive = DIST / f"Stereo-Camera-Spectral-Editor-{version}-macOS-arm64.zip"
    with TemporaryDirectory(dir=BUILD) as tmp:
        stage = Path(tmp) / "package"
        stage.mkdir()
        notices(stage / "Notices")
        run("ditto", app, stage / app.name)
        run("ditto", "-c", "-k", "--sequesterRsrc", stage, archive)
        extracted = Path(tmp) / "extracted"
        run("ditto", "-x", "-k", archive, extracted)
        verify(extracted / app.name)
        target = DIST / app.name
        if target.exists():
            target.rename(Path(tmp) / "previous.app")
        (extracted / app.name).rename(target)
    archive.with_suffix(".zip.sha256").write_text(
        f"{checksum(archive)}  {archive.name}\n"
    )


if __name__ == "__main__":
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise SystemExit("Use Apple Silicon macOS")
    BUILD.mkdir(exist_ok=True)
    package(freeze(helper()))
