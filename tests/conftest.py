"""Fixtures partagées : médias de test générés par ffmpeg, QApplication.

Les médias sont générés à la volée (mire + sinusoïde) pour que la suite soit
autonome : aucun fichier binaire n'est committé.
"""
from __future__ import annotations

import os
import shutil
import subprocess

import pytest

# Plateforme Qt : offscreen seulement s'il n'y a pas de serveur X. Sous
# `xvfb-run` (tests E2E mpv), il faut la plateforme xcb : sinon `winId()` n'est
# pas une vraie fenêtre X et libmpv tue le processus (« X Error: BadWindow »).
if not os.environ.get("QT_QPA_PLATFORM") and not os.environ.get("DISPLAY"):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")

_MEDIA_ARGS = {
    ".mp4": (["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", "25"],
             ["-c:a", "aac", "-b:a", "96k"]),
    ".mkv": (["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"],
             ["-c:a", "aac", "-b:a", "96k"]),
    ".avi": (["-c:v", "mpeg4", "-q:v", "4"],
             ["-c:a", "libmp3lame", "-b:a", "96k"]),
}


def make_video(path, *, size: str = "320x240", fps: int = 25,
               seconds: float = 3.0) -> str:
    """Génère une vidéo de test (mire + sinusoïde) ; lève si ffmpeg échoue."""
    ext = os.path.splitext(str(path))[1].lower()
    v_args, a_args = _MEDIA_ARGS[ext]
    cmd = [
        FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={fps}",
        "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={seconds}",
        "-t", f"{seconds}", *v_args, *a_args, str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=180)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace")[-400:])
    return str(path)


@pytest.fixture(scope="session")
def media_factory(tmp_path_factory):
    """Fabrique de vidéos de test : ``media_factory("x.mp4", fps=30, seconds=4)``."""
    if not FFMPEG:
        pytest.skip("ffmpeg requis pour générer les médias de test")
    root = tmp_path_factory.mktemp("media")

    def factory(name: str, **kwargs) -> str:
        return make_video(root / name, **kwargs)

    return factory


@pytest.fixture(scope="session")
def qapp():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture(scope="session")
def mp4_video(media_factory):
    return media_factory("sample.mp4", size="320x240", fps=25, seconds=3.0)


@pytest.fixture(scope="session")
def mkv_video(media_factory):
    return media_factory("sample.mkv", size="640x360", fps=30, seconds=4.0)


@pytest.fixture(scope="session")
def avi_video(media_factory):
    return media_factory("sample.avi", size="320x240", fps=25, seconds=2.0)


@pytest.fixture(scope="session")
def large_video(media_factory):
    """Vidéo plus lourde (720p, 8 s) pour avoir le temps d'annuler en plein vol."""
    return media_factory("large.mp4", size="1280x720", fps=30, seconds=8.0)
