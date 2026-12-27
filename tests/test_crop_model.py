"""Modèle de sélection : invariants in < out, alignement image, décisions de lecture."""
from __future__ import annotations

import pytest

from player.crop import (DEFAULT_FPS, CropSelection, PlaybackAction,
                         format_timecode, frame_duration, sanitize_fps,
                         snap_to_frame)


def test_initial_state_is_full_range():
    sel = CropSelection(10.0, 25.0)
    assert sel.is_ready()
    assert sel.in_s == 0.0
    assert sel.out_s == 10.0
    assert sel.length == 10.0
    assert sel.is_full()


def test_not_ready_without_duration():
    sel = CropSelection(0.0, 25.0)
    assert not sel.is_ready()
    assert sel.length == 0.0
    # régler in/out sur un modèle non prêt ne lève pas et reste à 0
    assert sel.set_in(1.0) == 0.0
    assert sel.set_out(2.0) == 0.0


def test_set_in_and_out_snap_to_frame_grid():
    sel = CropSelection(10.0, 25.0)
    sel.set_in(1.237)          # 30.9 images -> 31 images
    sel.set_out(4.901)         # 122.5 images -> 123 images (arrondi)
    assert sel.in_s == pytest.approx(31 / 25)
    assert sel.out_s == pytest.approx(123 / 25)
    assert abs(sel.in_s * sel.fps - round(sel.in_s * sel.fps)) < 1e-9
    assert abs(sel.out_s * sel.fps - round(sel.out_s * sel.fps)) < 1e-9
    assert sel.frame_of_in() == 31
    assert sel.frame_of_out() == 123


def test_in_cannot_reach_or_pass_out():
    sel = CropSelection(10.0, 25.0)
    sel.set_out(2.0)
    sel.set_in(5.0)                          # au-delà de out
    assert sel.in_s < sel.out_s
    assert sel.length == pytest.approx(frame_duration(25.0))
    assert sel.in_s == pytest.approx(2.0 - 1 / 25)


def test_out_cannot_reach_or_precede_in():
    sel = CropSelection(10.0, 25.0)
    sel.set_in(5.0)
    sel.set_out(1.0)
    assert sel.in_s < sel.out_s
    assert sel.out_s == pytest.approx(5.0 + 1 / 25)


def test_bounds_clamped_to_duration():
    sel = CropSelection(4.0, 25.0)
    sel.set_in(-3.0)
    assert sel.in_s == 0.0
    sel.set_out(99.0)
    assert sel.out_s == 4.0
    sel.set_in(99.0)
    assert sel.in_s == pytest.approx(4.0 - 1 / 25)
    assert sel.in_s < sel.out_s


def test_reset_restores_full_range_new_media():
    sel = CropSelection(10.0, 25.0)
    sel.set_range(2.0, 5.0)
    sel.reset(7.5, 30.0)
    assert (sel.in_s, sel.out_s, sel.duration, sel.fps) == (0.0, 7.5, 7.5, 30.0)


def test_nudge_by_frames():
    sel = CropSelection(10.0, 25.0)
    sel.set_in(1.0)
    assert sel.nudge_in(1) == pytest.approx(1.04)
    assert sel.nudge_in(-2) == pytest.approx(0.96)
    sel.set_out(3.0)
    assert sel.nudge_out(3) == pytest.approx(3.12)
    # impossible de dépasser out en poussant in
    sel.nudge_in(10_000)
    assert sel.in_s == pytest.approx(3.12 - 1 / 25)


def test_step_position_keeps_frame_grid():
    sel = CropSelection(10.0, 25.0)
    sel.set_range(1.0, 2.0)
    pos = sel.step_position(1.0, 1)
    assert pos == pytest.approx(1.04)
    pos = sel.step_position(1.0, -3)
    assert pos == pytest.approx(1.0 - 3 / 25)
    # borné à [0, duration]
    assert sel.step_position(0.0, -5) == 0.0
    assert sel.step_position(10.0, 5) == 10.0


def test_clamp_position():
    sel = CropSelection(10.0, 25.0)
    sel.set_range(2.0, 5.0)
    assert sel.clamp_position(1.0) == 2.0
    assert sel.clamp_position(3.0) == 3.0
    assert sel.clamp_position(9.0) == 5.0


def test_playback_action_stop_and_seek():
    sel = CropSelection(10.0, 25.0)
    sel.set_range(2.0, 4.0)
    assert sel.playback_action(1.0) is PlaybackAction.SEEK_IN
    assert sel.playback_action(3.0) is PlaybackAction.CONTINUE
    assert sel.playback_action(4.0) is PlaybackAction.STOP
    assert sel.playback_action(4.5) is PlaybackAction.STOP
    assert sel.playback_action(4.0, loop=True) is PlaybackAction.LOOP
    assert sel.playback_action(1.0, loop=True) is PlaybackAction.SEEK_IN
    # juste avant out : on continue encore
    assert sel.playback_action(4.0 - 1 / 25) is PlaybackAction.CONTINUE


def test_playback_action_full_range_never_seeks_in():
    sel = CropSelection(10.0, 25.0)
    for pos in (0.0, 0.5, 9.99):
        assert sel.playback_action(pos) is PlaybackAction.CONTINUE
    assert sel.playback_action(10.0) is PlaybackAction.STOP


def test_sanitize_fps_and_snap():
    assert sanitize_fps(None) == DEFAULT_FPS
    assert sanitize_fps(0) == DEFAULT_FPS
    assert sanitize_fps(-5) == DEFAULT_FPS
    assert sanitize_fps(float("nan")) == DEFAULT_FPS
    assert sanitize_fps(24) == 24.0
    assert snap_to_frame(0.019, 25.0) == pytest.approx(0.0)
    assert snap_to_frame(0.021, 25.0) == pytest.approx(0.04)
    assert snap_to_frame(-1.0, 25.0) == 0.0


def test_ntsc_frame_rate_stays_on_grid():
    sel = CropSelection(5.0, 30000 / 1001)
    sel.set_in(1.0)
    assert sel.in_s == pytest.approx(round(1.0 * sel.fps) / sel.fps, abs=1e-9)
    assert sel.in_s < sel.out_s


def test_format_timecode():
    assert format_timecode(0) == "00:00.000"
    assert format_timecode(75.25) == "01:15.250"
    assert format_timecode(3725.5) == "1:02:05.500"
