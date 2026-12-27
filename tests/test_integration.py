"""Tests d'intégration (fusion glassmorphisme + barre de crop + squelette).

Régression : au chargement d'un fichier, mpv démarre la lecture sans changer la
propriété ``pause`` (elle valait déjà ``False``) → l'observer ne se déclenche
pas et le bouton de la barre restait sur ▶ pendant la lecture. Le backend
réémet donc ``pause_changed`` avec l'état réel sur FILE_LOADED : ce test le
vérifie sans lecture réelle (l'état de pause est forcé), donc valable en Qt
offscreen comme sous Windows.

Lancement : QT_QPA_PLATFORM=offscreen python -m pytest tests/test_integration.py -q
"""
from __future__ import annotations

import time

import pytest

pytest.importorskip("PySide6", reason="PySide6 requis pour la fenêtre Qt")
pytest.importorskip("mpv", reason="python-mpv requis pour le backend de lecture")


@pytest.fixture(scope="module")
def window():
    """Une seule fenêtre (un seul cœur libmpv) pour tout le module."""
    from ui.main_window import MainWindow

    try:
        win = MainWindow()
    except Exception as exc:  # libmpv absente
        pytest.skip(f"backend mpv indisponible : {exc}")
    yield win
    win.close()


class _FileLoadedEvent:
    """Événement mpv minimal : FILE_LOADED (id 8, cf. player/backend.py)."""

    def __init__(self) -> None:
        from mpv import MpvEventID
        self.event_id = MpvEventID(8)


def test_file_loaded_reeemets_etat_pause(window, qapp):
    """Sur FILE_LOADED, pause_changed est réémis avec l'état réel de mpv."""
    pauses: list[bool] = []

    def on_pause(paused: bool) -> None:
        pauses.append(bool(paused))

    window.backend.pause()
    window.backend.pause_changed.connect(on_pause)
    try:
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not window.backend.is_paused():
            qapp.processEvents()
            time.sleep(0.02)
        while qapp.processEvents():
            pass
        pauses.clear()                     # on ne garde que l'émission de FILE_LOADED

        window.backend._on_event(_FileLoadedEvent())
        while qapp.processEvents():
            pass
    finally:
        window.backend.pause_changed.disconnect(on_pause)

    assert pauses == [True], (
        "FILE_LOADED doit réémettre pause_changed avec l'état réel "
        f"(attendu [True] en pause, reçu {pauses!r})")
    assert window.controls.play_btn.text() == "▶"
