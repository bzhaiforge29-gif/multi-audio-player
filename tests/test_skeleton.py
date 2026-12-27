"""Tests du squelette (sans vidéo, sans audio) — le contrat minimal du lecteur.

Vérifie que la fenêtre principale se construit avec la zone vidéo, la barre de
contrôle et le module de lecture (open/play/pause/seek/volume), et que
l'événement mpv est décodé correctement (python-mpv 1.0.x).

Lancement :  QT_QPA_PLATFORM=offscreen pytest tests/test_skeleton.py
(les tests sont sautés proprement si PySide6 ou libmpv ne sont pas installés)
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6", reason="PySide6 requis pour le squelette Qt")
pytest.importorskip("mpv", reason="python-mpv requis pour le backend de lecture")

PLAYBACK_API = ("load", "play", "pause", "toggle_pause", "stop", "seek",
                "seek_relative", "set_volume")


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def window(app):
    """Une seule fenêtre (donc un seul cœur libmpv) pour tout le module.

    Réduit les créations de cœur libmpv dans le même processus : sur le runner
    Windows, une création fait parfois remonter au faulthandler une exception
    transitoire (code 0xe24c4a02) dans un thread sans frame Python, sans que
    les tests échouent. L'application réelle n'a qu'un seul cœur.
    """
    from ui.main_window import MainWindow
    try:
        win = MainWindow()
    except Exception as exc:  # libmpv absente / winId indisponible
        pytest.skip(f"backend mpv indisponible : {exc}")
    yield win
    win.close()


def test_skeleton_zones_present(window):
    """Les 4 zones du squelette existent et sont nommées pour le style."""
    from main import check_skeleton

    assert window.windowTitle()
    assert window.video.objectName() == "videoArea"
    assert window.controls.objectName() == "controlsBar"
    assert check_skeleton(window) == []


def test_playback_module_api(window):
    """Le module de lecture expose open file, play/pause, seek et volume."""
    for method in PLAYBACK_API:
        assert callable(getattr(window.backend, method)), method


def test_volume_slider_drives_backend(window):
    """La barre de contrôle pilote réellement le volume du backend."""
    window.controls.volume_slider.setValue(35)
    assert window.backend._mpv.volume == 35


def test_event_id_handles_python_mpv_types():
    """python-mpv 1.0.x expose l'id d'événement comme ctypes MpvEventID (.value)."""
    from mpv import MpvEventID
    from player.backend import MpvBackend

    class Evt:
        def __init__(self, event_id):
            self.event_id = event_id

    assert MpvBackend._event_id(Evt(MpvEventID(8))) == 8      # FILE_LOADED
    assert MpvBackend._event_id(Evt(MpvEventID(7))) == 7      # END_FILE
    assert MpvBackend._event_id(Evt(b"\x08\x00\x00\x00")) == 8
    assert MpvBackend._event_id(Evt(12)) == 12
    assert MpvBackend._event_id(object()) == -1


def test_close_shuts_mpv_down(app):
    """Fermer la fenêtre arrête libmpv avant la destruction des objets Qt."""
    from ui.main_window import MainWindow

    try:
        win = MainWindow()
    except Exception as exc:
        pytest.skip(f"backend mpv indisponible : {exc}")
    assert win.backend._closed is False
    win.close()
    assert win.backend._closed is True
    win.backend.shutdown()          # idempotent
