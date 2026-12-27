"""Barre de crop (Qt, plateforme offscreen) : poignées, contraintes, lecture
limitée à la sélection, raccourcis et enchaînement rapide de cuts.

Les poignées sont manipulées avec de vrais événements souris (QTest) pour
prouver qu'elles sont déplaçables à la souris.
"""
from __future__ import annotations

import os
import time

import pytest

from player import cutter
from player.crop import frame_duration, snap_to_frame

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt    # noqa: E402
from PySide6.QtGui import QShortcut      # noqa: E402
from PySide6.QtTest import QTest         # noqa: E402

DURATION = 10.0
FPS = 25.0


# --------------------------------------------------------------------------- #
#  Fixtures                                                                    #
# --------------------------------------------------------------------------- #
@pytest.fixture()
def bar(qapp):
    from ui.crop_bar import CropBar
    widget = CropBar()
    widget.resize(900, 170)
    widget.show()
    qapp.processEvents()
    yield widget
    widget.shutdown()
    widget.close()


def pump(qapp, predicate, timeout: float = 90.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return False


def drag(qapp, bar, which: str, to_seconds: float) -> None:
    """Glisse la poignée « in » ou « out » jusqu'à l'abscisse de ``to_seconds``."""
    track = bar.track
    y = track.height() // 2
    x_from = track.handle_x(which)
    x_to = track.x_for_time(to_seconds)
    QTest.mousePress(track, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(int(round(x_from)), y))
    QTest.mouseMove(track, QPoint(int(round(x_to)), y))
    qapp.processEvents()
    QTest.mouseRelease(track, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       QPoint(int(round(x_to)), y))
    qapp.processEvents()


@pytest.fixture(scope="module")
def _shared_window(qapp):
    """Une seule fenêtre (donc un seul cœur libmpv) pour tout le module.

    libmpv avec ``force_window=True`` ne supporte pas d'enchaîner les
    créations/destructions de cœurs sous X11 : ``terminate()`` se bloque au
    bout de quelques cœurs (constaté sur Xvfb). Le squelette applique déjà la
    même règle (un cœur par module de test) — voir ARCHITECTURE.md §7.
    """
    pytest.importorskip("mpv", reason="python-mpv requis")
    from ui.main_window import MainWindow
    try:
        win = MainWindow()
    except Exception as exc:
        pytest.skip(f"backend mpv indisponible : {exc}")
    yield win
    win.close()
    qapp.processEvents()


@pytest.fixture()
def window(_shared_window, qapp):
    """Fenêtre partagée, état remis à zéro entre deux tests."""
    win = _shared_window
    win.cut_manager.cancel_all()
    assert pump(qapp, lambda: not win.cut_manager.is_busy(), timeout=60)
    win.crop.set_busy(False)
    win.crop.set_loop(False)
    win.crop.set_media("", 0.0, 0.0)
    win._current_path = ""
    win._current_cut_id = None
    win._position = 0.0
    win._last_limit_ts = 0.0
    win._last_in_seek_ts = 0.0
    win.last_cut = None
    qapp.processEvents()
    yield win
    win.cut_manager.cancel_all()
    qapp.processEvents()


# --------------------------------------------------------------------------- #
#  Poignées déplaçables à la souris                                            #
# --------------------------------------------------------------------------- #
def test_handles_are_draggable_with_mouse(qapp, bar):
    bar.set_media("", DURATION, FPS)
    assert bar.selection.in_s == 0.0 and bar.selection.out_s == DURATION

    drag(qapp, bar, "in", 2.0)
    assert bar.selection.in_s == pytest.approx(2.0, abs=1.0 / FPS)
    assert bar.selection.out_s == DURATION

    drag(qapp, bar, "out", 6.0)
    assert bar.selection.out_s == pytest.approx(6.0, abs=1.0 / FPS)
    assert bar.selection.in_s == pytest.approx(2.0, abs=1.0 / FPS)
    assert bar.selection.in_s < bar.selection.out_s


def test_drag_updates_time_chips_live(qapp, bar):
    bar.set_media("", DURATION, FPS)
    track = bar.track
    x0 = track.handle_x("in")
    x1 = track.x_for_time(3.0)
    y = track.height() // 2
    QTest.mousePress(track, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(int(round(x0)), y))
    QTest.mouseMove(track, QPoint(int(round(x1)), y))
    qapp.processEvents()
    # avant même le relâchement, le temps affiché est à jour
    assert bar.selection.in_s == pytest.approx(3.0, abs=1.0 / FPS)
    assert bar.in_chip.text() == "In  00:03.000"
    assert "img" in bar.span_chip.text()
    QTest.mouseRelease(track, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       QPoint(int(round(x1)), y))
    qapp.processEvents()


def test_drag_snaps_to_frame_grid(qapp, bar):
    bar.set_media("", DURATION, FPS)
    drag(qapp, bar, "in", 1.234)
    value = bar.selection.in_s
    assert abs(value * FPS - round(value * FPS)) < 1e-9
    assert value == pytest.approx(snap_to_frame(1.234, FPS), abs=1e-9)
    assert bar.selection.frame_of_in() == round(value * FPS)


def test_in_handle_cannot_cross_out(qapp, bar):
    bar.set_media("", DURATION, FPS)
    drag(qapp, bar, "out", 5.0)
    drag(qapp, bar, "in", 9.0)                      # bien au-delà de out
    sel = bar.selection
    assert sel.in_s < sel.out_s
    assert sel.out_s == pytest.approx(5.0, abs=1.0 / FPS)
    assert sel.length == pytest.approx(frame_duration(FPS), abs=1e-6)
    assert "In" in bar.in_chip.text()


def test_out_handle_cannot_cross_in(qapp, bar):
    bar.set_media("", DURATION, FPS)
    drag(qapp, bar, "in", 4.0)
    drag(qapp, bar, "out", 0.5)                     # avant in
    sel = bar.selection
    assert sel.in_s < sel.out_s
    assert sel.in_s == pytest.approx(4.0, abs=1.0 / FPS)
    assert sel.length == pytest.approx(frame_duration(FPS), abs=1e-6)


def test_handles_persist_during_playback(qapp, bar):
    """La position de lecture change en continu : in/out ne bougent pas."""
    bar.set_media("", DURATION, FPS)
    drag(qapp, bar, "in", 2.0)
    drag(qapp, bar, "out", 4.0)
    before = (bar.selection.in_s, bar.selection.out_s)
    for pos in (0.0, 1.0, 2.0, 2.5, 3.0, 3.99, 4.0, 6.0):
        bar.set_position(pos)
        qapp.processEvents()
    assert (bar.selection.in_s, bar.selection.out_s) == before
    assert bar.track.position == 6.0


def test_click_on_track_seeks_within_selection(qapp, bar):
    bar.set_media("", DURATION, FPS)
    drag(qapp, bar, "in", 2.0)
    drag(qapp, bar, "out", 6.0)
    received: list[float] = []
    bar.seek_requested.connect(received.append)
    track = bar.track
    y = track.height() // 2
    # clic dans la piste, hors poignées -> seek borné à la sélection
    x = track.x_for_time(8.5)
    QTest.mousePress(track, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(int(round(x)), y))
    QTest.mouseRelease(track, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       QPoint(int(round(x)), y))
    qapp.processEvents()
    assert received, "un clic sur le ruban doit demander un seek"
    assert received[-1] == pytest.approx(6.0, abs=1e-6)


def test_handle_release_previews_boundary(qapp, bar):
    bar.set_media("", DURATION, FPS)
    received: list[float] = []
    bar.seek_requested.connect(received.append)
    drag(qapp, bar, "in", 2.0)
    assert received[-1] == pytest.approx(bar.selection.in_s, abs=1e-6)
    drag(qapp, bar, "out", 6.0)
    # relâcher la fin montre la dernière image de la sélection
    assert received[-1] == pytest.approx(6.0 - 1.0 / FPS, abs=1e-6)


def test_keyboard_frame_step_on_track(qapp, bar):
    bar.set_media("", DURATION, FPS)
    steps: list[int] = []
    bar.step_requested.connect(steps.append)
    bar.track.setFocus()
    QTest.keyClick(bar.track, Qt.Key.Key_Right)
    QTest.keyClick(bar.track, Qt.Key.Key_Right)
    QTest.keyClick(bar.track, Qt.Key.Key_Left)
    qapp.processEvents()
    assert steps == [1, 1, -1]


# --------------------------------------------------------------------------- #
#  Actions I / O / reset / boucle / Cut                                        #
# --------------------------------------------------------------------------- #
def test_set_in_out_and_reset_from_methods(qapp, bar):
    bar.set_media("", DURATION, FPS)
    bar.set_position(2.0)
    bar.set_in_at_playhead()
    assert bar.selection.in_s == pytest.approx(2.0)
    bar.set_position(5.0)
    bar.set_out_at_playhead()
    assert bar.selection.out_s == pytest.approx(5.0)
    assert bar.selection.length == pytest.approx(3.0)
    assert bar.in_chip.text() == "In  00:02.000"
    assert bar.out_chip.text() == "Out  00:05.000"
    bar.reset_selection()
    assert bar.selection.in_s == 0.0 and bar.selection.out_s == DURATION
    assert bar.selection.is_full()


def test_in_and_out_at_same_position_never_invert(qapp, bar):
    bar.set_media("", DURATION, FPS)
    bar.set_position(3.0)
    bar.set_in_at_playhead()
    bar.set_out_at_playhead()
    assert bar.selection.in_s < bar.selection.out_s
    assert bar.selection.length == pytest.approx(frame_duration(FPS))


def test_cut_button_emits_request_and_busy_state(qapp, bar):
    bar.set_media("", DURATION, FPS)
    assert bar.cut_btn.isEnabled()
    assert not bar.cancel_btn.isVisible()
    clicks: list[int] = []
    bar.cut_requested.connect(lambda: clicks.append(1))
    bar.cut_btn.click()
    assert clicks == [1]
    bar.set_busy(True)
    assert not bar.cut_btn.isEnabled()
    assert bar.cancel_btn.isVisible()
    assert bar.progress.isVisible()
    bar.set_progress(0.5)
    assert bar.progress.value() == 500
    bar.set_busy(False)
    assert bar.cut_btn.isEnabled()
    assert not bar.cancel_btn.isVisible()


def test_cancel_button_emits_cancel_requested(qapp, bar):
    bar.set_media("", DURATION, FPS)
    bar.set_busy(True)
    calls: list[int] = []
    bar.cancel_requested.connect(lambda: calls.append(1))
    bar.cancel_btn.click()
    assert calls == [1]
    bar.set_busy(False)


def test_loop_toggle_emits_signal(qapp, bar):
    bar.set_media("", DURATION, FPS)
    received: list[bool] = []
    bar.loop_toggled.connect(received.append)
    bar.toggle_loop()
    assert bar.loop_enabled is True and received == [True]
    bar.toggle_loop()
    assert bar.loop_enabled is False and received == [True, False]


def test_cut_disabled_without_media(bar):
    assert not bar.selection.is_ready()
    assert not bar.cut_btn.isEnabled()
    assert bar.in_chip.text() == "In  –"
    assert bar.out_chip.text() == "Out  –"
    bar.set_in_at_playhead()          # ne lève pas, sans effet
    bar.set_out_at_playhead()
    bar.reset_selection()
    assert bar.selection.in_s == 0.0


def test_thumbnails_strip_loaded_from_real_video(qapp, bar, mp4_video):
    bar.set_media(mp4_video, 3.0, 25.0)
    assert pump(qapp, lambda: bar.track._strip is not None, timeout=30)
    strip = bar.track._strip
    assert strip is not None and strip.width() > strip.height()
    assert "vignettes" not in bar.status.text()


def test_thumbnails_strip_ignored_from_previous_media(qapp, bar, mp4_video, mkv_video):
    bar.set_media(mp4_video, 3.0, 25.0)
    bar.set_media(mkv_video, 4.0, 30.0)        # remplace avant la fin de l'extraction
    assert pump(qapp, lambda: bar.track._strip is not None, timeout=30)
    qapp.processEvents()
    assert bar.selection.duration == pytest.approx(4.0)
    assert bar.selection.fps == pytest.approx(30.0)


# --------------------------------------------------------------------------- #
#  Fenêtre principale : raccourcis, lecture limitée, Cut                       #
# --------------------------------------------------------------------------- #
def test_shortcuts_registered(window):
    keys = {shortcut.key().toString() for shortcut in window.findChildren(QShortcut)}
    for expected in ("I", "O", "Backspace", "L", "Space", "F", "Left", "Right",
                     ",", ".", "Ctrl+Return"):
        assert expected in keys, f"raccourci {expected!r} manquant : {sorted(keys)}"
    # « O » définit la fin ; ouvrir reste sur Ctrl+O
    assert "Ctrl+O" in {a.shortcut().toString()
                        for a in window.menuBar().actions()[0].menu().actions()
                        if a.shortcut()}


def test_crop_bar_present_in_window(window):
    assert window.crop.objectName() == "cropBar"
    assert window.crop.parent() is not None
    assert window.selection is window.crop.selection


class _Calls:
    def __init__(self) -> None:
        self.items: list[tuple] = []
        self.paused = False

    def seek(self, t: float) -> None:
        self.items.append(("seek", round(float(t), 3)))

    def pause(self) -> None:
        self.items.append(("pause",))

    def play(self) -> None:
        self.items.append(("play",))

    def toggle_pause(self) -> None:
        self.items.append(("toggle",))

    def is_paused(self) -> bool:
        return self.paused


@pytest.fixture()
def stubbed(window, qapp, monkeypatch):
    """Backend instrumenté (aucune lecture réelle) pour tester la logique de plage.

    ``monkeypatch`` restaure les méthodes réelles de mpv à la fin du test :
    la fenêtre est partagée par tout le module.
    """
    calls = _Calls()
    monkeypatch.setattr(window.backend, "seek", calls.seek)
    monkeypatch.setattr(window.backend, "pause", calls.pause)
    monkeypatch.setattr(window.backend, "play", calls.play)
    monkeypatch.setattr(window.backend, "toggle_pause", calls.toggle_pause)
    monkeypatch.setattr(window.backend, "is_paused", calls.is_paused)
    window.crop.set_media("", DURATION, FPS)
    calls.paused = False
    window._last_limit_ts = 0.0
    window.selection.set_range(2.0, 4.0)
    window.crop._emit_selection()
    calls.items.clear()          # les seeks de mise en place ne comptent pas
    return window, calls


def test_playback_is_limited_to_selection_stop(stubbed):
    window, calls = stubbed
    window._on_position(3.0)                      # dans la plage : rien
    assert calls.items == []
    window._last_limit_ts = 0.0
    window._on_position(4.02)                     # dépasse out -> pause sur dernière image
    assert calls.items[0] == ("pause",)
    assert calls.items[1] == ("seek", round(4.0 - 1 / FPS, 3))
    assert window._position == pytest.approx(4.0 - 1 / FPS)
    assert window.crop.track.position == pytest.approx(4.0 - 1 / FPS)


def test_playback_before_in_seeks_to_in(stubbed):
    window, calls = stubbed
    window._last_limit_ts = 0.0
    window._on_position(1.0)
    assert calls.items == [("seek", 2.0)]


def test_playback_loop_returns_to_in(stubbed):
    window, calls = stubbed
    window.crop.set_loop(True)
    window._last_limit_ts = 0.0
    window._on_position(4.05)
    assert calls.items == [("seek", 2.0)]
    window._last_limit_ts = 0.0
    window._on_position(1.5)                      # avant in -> revient aussi à in
    assert calls.items[-1] == ("seek", 2.0)


def test_playback_enforcement_is_debounced(stubbed):
    window, calls = stubbed
    window._last_limit_ts = 0.0
    window._on_position(4.05)
    window._on_position(4.06)                     # rafale : ignorée (debounce)
    assert len(calls.items) == 2


def test_toggle_play_rewinds_to_in_when_outside_selection(stubbed):
    window, calls = stubbed
    calls.paused = True
    window._position = 8.5
    window.toggle_play()
    assert ("seek", 2.0) in calls.items
    assert calls.items[-1] == ("toggle",)


def test_toggle_play_restarts_from_out(stubbed):
    window, calls = stubbed
    calls.paused = True
    window._position = 4.0                        # collé sur out
    window.toggle_play()
    assert calls.items[0] == ("seek", 2.0)


def test_seek_is_clamped_to_selection(stubbed):
    window, calls = stubbed
    window.seek_to(9.0)
    assert calls.items[-1] == ("seek", round(4.0 - 1 / FPS, 3))
    window.seek_to(0.5)
    assert calls.items[-1] == ("seek", 2.0)


def test_step_frame_moves_one_frame(stubbed):
    window, calls = stubbed
    window.seek_to(3.0)
    window.step_frame(1)
    assert calls.items[-1] == ("seek", round(3.04, 3))
    window.step_frame(-1)
    assert calls.items[-1] == ("seek", round(3.0, 3))


def test_eof_loops_when_enabled(stubbed):
    window, calls = stubbed
    window.crop.set_loop(True)
    window._on_eof()
    assert ("seek", 2.0) in calls.items and calls.items[-1] == ("play",)
    window.crop.set_loop(False)
    calls.items.clear()
    window._on_eof()
    assert calls.items == []
    assert window._paused is True


# --------------------------------------------------------------------------- #
#  Cut depuis la fenêtre : enchaînement rapide sans crash                      #
# --------------------------------------------------------------------------- #
@pytest.mark.skipif(not cutter.find_ffmpeg(), reason="ffmpeg requis")
def test_rapid_cuts_from_window_do_not_crash(window, qapp, mp4_video, tmp_path):
    window._current_path = mp4_video
    window.crop.set_media(mp4_video, 3.0, 25.0)
    window.selection.set_range(0.4, 1.6)
    window.crop._emit_selection()
    window.last_cut = None

    for _ in range(3):                            # 3 clics « Cut » d'affilée
        window.cut_selection()
    assert window.cut_manager.is_busy()
    assert window.crop.busy
    assert pump(qapp, lambda: not window.cut_manager.is_busy() and window.last_cut is not None,
                timeout=90)

    result = window.last_cut
    assert result is not None and os.path.isfile(result.path)
    assert result.duration == pytest.approx(1.2, abs=0.2)
    assert window.crop.busy is False
    assert window.crop.cut_btn.isEnabled()
    assert window.crop.status.property("kind") == "ok"
    assert "exporté" in window.crop.status.text()
    assert not list(tmp_path.glob("*.part.*"))

    # deuxième rafale : repart proprement, fichier distinct
    first_path = result.path
    for _ in range(2):
        window.cut_selection()
    assert pump(qapp, lambda: not window.cut_manager.is_busy()
                and window.last_cut is not None and window.last_cut.path != first_path,
                timeout=90)
    assert os.path.isfile(window.last_cut.path)
    assert window.last_cut.path != first_path
    assert window.crop.status.property("kind") == "ok"


@pytest.mark.skipif(not cutter.find_ffmpeg(), reason="ffmpeg requis")
def test_cancel_cut_from_window(window, qapp, mp4_video, large_video, tmp_path):
    window._current_path = large_video
    window.crop.set_media(large_video, 8.0, 30.0)
    window.selection.set_range(0.0, 7.5)
    window.crop._emit_selection()
    window.last_cut = None
    window.cut_selection()
    window.cancel_cut()
    assert pump(qapp, lambda: not window.cut_manager.is_busy(), timeout=60)
    assert window.last_cut is None
    assert window.crop.busy is False
    assert window.crop.cut_btn.isEnabled()
    assert "annulé" in window.crop.status.text().lower()


def test_cut_without_video_reports_error(window):
    window._current_path = ""
    window.cut_selection()
    assert window.crop.status.property("kind") == "error"
    assert "Ouvre une vidéo" in window.crop.status.text()
    assert not window.cut_manager.is_busy()


@pytest.mark.skipif(not cutter.find_ffmpeg(), reason="ffmpeg requis")
def test_cut_write_error_is_reported_not_raised(window, qapp, mp4_video, tmp_path, monkeypatch):
    import ui.main_window as main_window
    bad = tmp_path / "absent_dir" / "clip.mp4"
    monkeypatch.setattr(main_window, "default_output_path", lambda *a, **k: str(bad))
    window._current_path = mp4_video
    window.crop.set_media(mp4_video, 3.0, 25.0)
    window.selection.set_range(0.4, 1.6)
    window.crop._emit_selection()
    window.cut_selection()
    assert pump(qapp, lambda: not window.cut_manager.is_busy(), timeout=60)
    assert window.crop.status.property("kind") == "error"
    assert "Échec" in window.crop.status.text()
    assert window.crop.busy is False and window.crop.cut_btn.isEnabled()
    assert window.last_cut is None
