"""Bout en bout avec mpv réel : la lecture s'arrête (ou boucle) à « out ».

Nécessite un serveur X (xvfb) et mpv : lancé uniquement quand ``CROP_E2E=1``
(``xvfb-run -a pytest tests/test_crop_playback_e2e.py``), sinon sauté.

Vérifie les critères d'acceptation :
* la lecture se limite réellement à la sélection (arrêt sur la dernière image) ;
* la boucle repart à « in » ;
* un Cut lancé depuis l'UI pendant la séance produit un fichier lisible de la
  bonne durée.
"""
from __future__ import annotations

import os
import time

import pytest

from player import cutter
from player.crop import frame_duration

pytest.importorskip("PySide6")
pytest.importorskip("mpv")

pytestmark = pytest.mark.skipif(
    os.environ.get("CROP_E2E") != "1",
    reason="test E2E (mpv + xvfb) : activer avec CROP_E2E=1",
)
if not os.environ.get("DISPLAY"):
    pytestmark = pytest.mark.skip(reason="DISPLAY absent : lancer sous xvfb-run")


def pump(qapp, predicate, timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return False


def is_paused(win) -> bool:
    """État de pause lu directement dans mpv (pas l'état miroir de l'UI)."""
    return bool(win.backend._mpv.pause)


class PositionLog:
    def __init__(self) -> None:
        self.positions: list[float] = []
        self.stamps: list[float] = []

    def on_position(self, pos: float) -> None:
        self.positions.append(float(pos))
        self.stamps.append(time.monotonic())


@pytest.fixture(scope="module")
def playing_window(qapp, mp4_video):
    """Une seule fenêtre (un seul cœur libmpv) pour tout le module.

    Créer/détruire plusieurs cœurs libmpv avec ``force_window=True`` dans le
    même processus bloque ``terminate()`` sous X11 (constaté sur Xvfb) : la
    fenêtre est donc partagée et remise en pause entre les tests.
    """
    from ui.main_window import MainWindow
    win = MainWindow()
    win.resize(1100, 760)
    win.show()
    qapp.processEvents()
    win.start_player()
    win.load_file(mp4_video)
    # attendre que mpv ait chargé le fichier (pistes visibles) et la durée
    assert pump(qapp, lambda: win.crop.selection.is_ready()
                and bool(win.backend._mpv.track_list), timeout=15)
    log = PositionLog()
    win.backend.position_changed.connect(log.on_position)
    yield win, log
    win.close()
    qapp.processEvents()


@pytest.fixture()
def session(playing_window, qapp):
    """État propre avant/après chaque test : pause, boucle off, log vidé."""
    win, log = playing_window
    win.crop.set_loop(False)
    win.backend.pause()
    pump(qapp, lambda: is_paused(win), timeout=4.0)
    win.backend.seek(0.0)
    pump(qapp, lambda: False, timeout=0.2)
    log.positions.clear()
    log.stamps.clear()
    win._last_limit_ts = 0.0
    win._last_in_seek_ts = 0.0
    qapp.processEvents()
    yield win, log
    win.crop.set_loop(False)
    win.backend.pause()
    pump(qapp, lambda: is_paused(win), timeout=4.0)
    qapp.processEvents()


def _select(win, start: float, end: float) -> None:
    win.selection.set_range(start, end)
    win.crop._emit_selection()
    win.seek_to(start)


def _start_and_wait_stop(qapp, win, timeout: float = 12.0) -> None:
    win.backend.play()
    assert pump(qapp, lambda: not is_paused(win), timeout=4.0), "la lecture n'a pas démarré"
    assert pump(qapp, lambda: is_paused(win), timeout=timeout), \
        "la lecture aurait dû s'arrêter à out"
    # mpv est arrêté : on laisse arriver les dernières positions déjà émises
    # (signaux Qt en file) avant de lire le journal
    pump(qapp, lambda: False, timeout=0.3)


def test_playback_stops_at_out(qapp, session):
    win, log = session
    _select(win, 1.0, 2.0)
    _start_and_wait_stop(qapp, win)

    # dernière image de la sélection (out - 1 image, 25 i/s => 1.96 s) ; l'arrêt
    # est imposé par mpv (propriété « end »), la position affichée peut rester
    # quelques images en arrière si la machine est lente.
    out_frame = 2.0 - frame_duration(25.0)
    margin = 5 * frame_duration(25.0)
    assert out_frame - margin <= win._position <= out_frame + 1e-3
    after_in = [p for p in log.positions if p >= 0.99]
    assert after_in, "mpv doit avoir joué dans la sélection"
    assert max(after_in) <= 2.0 + frame_duration(25.0) + 1e-3, \
        f"la lecture a dépassé out : {max(after_in):.3f}"
    assert max(after_in) >= out_frame - margin, \
        "la lecture n'a pas atteint la fin de la sélection"
    assert win.selection.in_s == pytest.approx(1.0)
    assert win.selection.out_s == pytest.approx(2.0)


def test_playback_never_plays_before_in(qapp, session):
    win, log = session
    _select(win, 1.5, 2.5)
    win.backend.seek(0.2)          # position hors sélection
    pump(qapp, lambda: False, timeout=0.3)
    log.positions.clear()          # seules comptent les positions émises en lecture
    log.stamps.clear()
    _start_and_wait_stop(qapp, win)

    positions = list(log.positions)
    assert positions, "mpv doit avoir émis des positions"
    after_in = [p for p in positions if p >= 1.5 - 0.02]
    assert after_in, "la lecture n'a pas atteint la sélection"
    # rattrapage immédiat vers « in » : mpv peut encore émettre les 1-2 positions
    # déjà en vol quand le seek part (moins de 0,1 s de lecture réelle), pas plus.
    before_in = [p for p in positions if p < 1.5 - 0.02]
    assert len(before_in) <= 3, f"lecture avant in trop longue : {before_in}"
    # ensuite la lecture reste dans [in, out]
    first_inside = positions.index(after_in[0])
    tail = positions[first_inside:]
    assert min(tail) >= 1.40, f"lecture sous in : {min(tail):.3f}"
    assert max(tail) <= 2.65, f"lecture au-dessus de out : {max(tail):.3f}"
    assert max(tail) >= 1.8, "la lecture n'a pas progressé dans la sélection"


def test_loop_replays_selection(qapp, session):
    win, log = session
    _select(win, 1.0, 1.6)
    win.crop.set_loop(True)
    win.backend.play()
    assert pump(qapp, lambda: not is_paused(win), timeout=4.0)
    pump(qapp, lambda: False, timeout=3.6)
    pump(qapp, lambda: False, timeout=0.2)      # laisse arriver les positions en file

    assert is_paused(win) is False, "en boucle, la lecture ne doit pas s'arrêter"
    positions = list(log.positions)
    assert len(positions) >= 2
    tail = positions[-60:]
    assert min(tail) <= 1.35, f"pas de retour à in visible : {min(tail):.3f}"
    assert max(positions[-40:]) <= 1.6 + frame_duration(25.0) + 1e-3, \
        f"la boucle dépasse out : {max(positions[-40:]):.3f}"
    assert max(positions) >= 1.4, "la boucle n'a jamais atteint out"

    win.crop.set_loop(False)
    win.backend.pause()
    assert pump(qapp, lambda: is_paused(win), timeout=4.0)


def test_play_button_reflects_playback(qapp, session):
    """Le bouton de la barre suit l'état réel de mpv : ⏸ en lecture, ▶ en pause."""
    win, _log = session
    win.backend.play()
    assert pump(qapp, lambda: not is_paused(win), timeout=4.0)
    assert pump(qapp, lambda: win.controls.play_btn.text() == "⏸", timeout=2.0), \
        "le bouton reste sur ▶ pendant la lecture (pause_changed non émis)"
    win.backend.pause()
    assert pump(qapp, lambda: win.controls.play_btn.text() == "▶", timeout=3.0), \
        "le bouton ne revient pas sur ▶ à la pause"
    assert win._paused is True


@pytest.mark.skipif(not cutter.find_ffmpeg(), reason="ffmpeg requis")
def test_ui_cut_while_loaded_produces_valid_clip(qapp, session):
    win, _log = session
    _select(win, 1.0, 2.0)
    win.last_cut = None
    win.cut_selection()
    assert pump(qapp, lambda: win.last_cut is not None and not win.cut_manager.is_busy(),
                timeout=90)
    result = win.last_cut
    assert os.path.isfile(result.path)
    assert result.duration == pytest.approx(1.0, abs=0.15)
    assert win.crop.status.property("kind") == "ok"
    # relecture du fichier exporté par mpv (fichier lisible)
    win.load_file(result.path)
    assert pump(qapp, lambda: win.crop.selection.is_ready()
                and abs(win.crop.selection.duration - 1.0) < 0.2, timeout=15)
    assert win.crop.selection.fps == pytest.approx(25.0, abs=0.1)
