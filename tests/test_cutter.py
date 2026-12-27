"""Découpe réelle (ffmpeg) : durées exactes, formats variés, annulation, erreurs.

Vérifie les critères d'acceptation « le cut produit un fichier lisible de durée
correcte sur au moins 2 vidéos de formats différents » et « aucun crash si
l'utilisateur enchaîne rapidement les cuts ».
"""
from __future__ import annotations

import os
import time

import pytest

from player import cutter
from player.crop import frame_duration
from player.cutter import (CancelToken, CutCancelled, CutError, available_engines,
                           cut_clip, default_output_path, probe_media, unique_path)

pytestmark = pytest.mark.skipif(not cutter.find_ffmpeg(),
                                reason="ffmpeg requis pour les tests de découpe")


def _assert_valid_clip(result, expected_duration: float, fps: float) -> None:
    assert os.path.isfile(result.path)
    assert result.path.endswith(".mp4")
    assert os.path.getsize(result.path) > 1000
    info = probe_media(result.path)
    assert info.has_video, "le clip doit contenir une piste vidéo"
    assert info.has_audio, "le clip doit contenir une piste audio"
    assert info.video_codec == "h264"
    tolerance = max(0.12, 1.5 * frame_duration(fps) + 0.06)
    assert abs(info.duration - expected_duration) <= tolerance, (
        f"durée {info.duration:.3f}s vs attendu {expected_duration:.3f}s "
        f"(±{tolerance:.3f})")
    # relisible par la sonde : le fichier n'est pas tronqué
    assert result.duration == pytest.approx(info.duration, abs=1e-6)


# --------------------------------------------------------------------------- #
#  Formats différents                                                          #
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("fixture_name,start,end", [
    ("mp4_video", 0.80, 2.24),      # MP4 H.264/AAC 25 i/s
    ("mkv_video", 1.00, 3.40),      # MKV H.264/AAC 30 i/s
    ("avi_video", 0.40, 1.52),      # AVI MPEG-4/MP3 25 i/s
])
def test_cut_produces_readable_clip_of_correct_duration(request, tmp_path,
                                                         fixture_name, start, end):
    src = request.getfixturevalue(fixture_name)
    info = probe_media(src)
    out = tmp_path / f"cut_{fixture_name}.mp4"
    result = cut_clip(src, start, end, str(out))
    assert result.start == pytest.approx(start, abs=1e-6)
    assert result.end == pytest.approx(end, abs=1e-6)
    assert result.requested_duration == pytest.approx(end - start, abs=1e-6)
    _assert_valid_clip(result, end - start, info.fps)


def test_cut_snaps_bounds_to_frame_grid(mp4_video, tmp_path):
    info = probe_media(mp4_video)
    fps = info.fps
    out = tmp_path / "snap.mp4"
    result = cut_clip(mp4_video, 0.813, 1.977, str(out))
    assert result.start == pytest.approx(round(0.813 * fps) / fps, abs=1e-6)
    assert result.end == pytest.approx(round(1.977 * fps) / fps, abs=1e-6)
    _assert_valid_clip(result, result.end - result.start, fps)


def test_cut_full_range_and_boundaries(mp4_video, tmp_path):
    info = probe_media(mp4_video)
    out = tmp_path / "full.mp4"
    result = cut_clip(mp4_video, 0.0, info.duration, str(out))
    _assert_valid_clip(result, info.duration, info.fps)


def test_cut_end_beyond_duration_is_clamped(mp4_video, tmp_path):
    info = probe_media(mp4_video)
    result = cut_clip(mp4_video, 1.0, info.duration + 50.0, str(tmp_path / "clamp.mp4"))
    _assert_valid_clip(result, info.duration - 1.0, info.fps)


def test_cut_default_output_path_next_to_source(mp4_video):
    info = probe_media(mp4_video)
    result = cut_clip(mp4_video, 0.5, 1.5)
    folder = os.path.dirname(os.path.abspath(mp4_video))
    assert os.path.dirname(result.path) == folder
    stem = os.path.splitext(os.path.basename(mp4_video))[0]
    assert os.path.basename(result.path).startswith(f"{stem}_cut_")
    _assert_valid_clip(result, 1.0, info.fps)
    # un deuxième cut identique ne doit pas écraser le premier
    second = cut_clip(mp4_video, 0.5, 1.5)
    assert second.path != result.path
    assert os.path.isfile(result.path) and os.path.isfile(second.path)


# --------------------------------------------------------------------------- #
#  Annulation                                                                  #
# --------------------------------------------------------------------------- #
def test_pre_cancelled_token_leaves_no_file(mp4_video, tmp_path):
    token = CancelToken()
    token.cancel()
    out = tmp_path / "cancelled.mp4"
    with pytest.raises(CutCancelled):
        cut_clip(mp4_video, 0.5, 2.0, str(out), cancel=token)
    assert not out.exists()
    assert not list(tmp_path.glob("*.part.*"))


def test_cancel_during_cut_leaves_no_partial_file(large_video, tmp_path):
    token = CancelToken()
    out = tmp_path / "mid_cancel.mp4"
    started = time.monotonic()

    def progress(fraction: float) -> None:
        if fraction >= 0.05:
            token.cancel()

    with pytest.raises(CutCancelled):
        cut_clip(large_video, 0.0, 8.0, str(out), cancel=token, progress=progress)
    assert time.monotonic() - started < 30.0
    assert not out.exists()
    assert not list(tmp_path.glob("*.part.*"))


# --------------------------------------------------------------------------- #
#  Erreurs propres                                                             #
# --------------------------------------------------------------------------- #
def test_empty_selection_raises_cut_error(mp4_video, tmp_path):
    with pytest.raises(CutError) as exc:
        cut_clip(mp4_video, 1.0, 1.0, str(tmp_path / "empty.mp4"))
    assert "Sélection vide" in str(exc.value)


def test_missing_source_raises_cut_error(tmp_path):
    with pytest.raises(CutError):
        cut_clip(str(tmp_path / "missing.mp4"), 0.0, 1.0, str(tmp_path / "x.mp4"))


def test_missing_destination_folder_raises_cut_error(mp4_video, tmp_path):
    with pytest.raises(CutError):
        cut_clip(mp4_video, 0.5, 1.5, str(tmp_path / "nope" / "x.mp4"))


def test_destination_is_directory_raises_cut_error(mp4_video, tmp_path):
    folder = tmp_path / "adirectory"
    folder.mkdir()
    with pytest.raises(CutError):
        cut_clip(mp4_video, 0.5, 1.5, str(folder))


# --------------------------------------------------------------------------- #
#  Rafale de cuts                                                              #
# --------------------------------------------------------------------------- #
def test_rapid_sequential_cuts_all_valid(mp4_video, tmp_path):
    """6 cuts enchaînés (dont des annulations au vol) : jamais de crash,
    jamais de fichier .part résiduel, les clips aboutis sont valides."""
    info = probe_media(mp4_video)
    produced = 0
    cancelled = 0
    for index in range(6):
        out = tmp_path / f"burst_{index}.mp4"
        token = CancelToken()
        if index % 3 == 1:
            token.cancel()                      # annulation immédiate
        start, end = 0.4 + 0.1 * index, 1.6 + 0.1 * index
        try:
            result = cut_clip(mp4_video, start, end, str(out), cancel=token)
        except CutCancelled:
            cancelled += 1
            assert not out.exists()
        else:
            produced += 1
            _assert_valid_clip(result, result.end - result.start, info.fps)
    assert produced == 4 and cancelled == 2
    assert not list(tmp_path.glob("*.part.*"))


# --------------------------------------------------------------------------- #
#  Outils                                                                      #
# --------------------------------------------------------------------------- #
def test_available_engines_lists_ffmpeg():
    assert "ffmpeg" in available_engines()


def test_unique_path_avoids_overwrite(tmp_path):
    target = tmp_path / "clip.mp4"
    target.write_bytes(b"x")
    assert unique_path(str(target)) == str(tmp_path / "clip_2.mp4")
    (tmp_path / "clip_2.mp4").write_bytes(b"x")
    assert unique_path(str(target)) == str(tmp_path / "clip_3.mp4")


def test_default_output_path_format(tmp_path):
    src = tmp_path / "film.mkv"
    src.write_bytes(b"x")
    path = default_output_path(str(src), 1.24, 65.5)
    assert os.path.basename(path) == "film_cut_00m01s240-01m05s500.mp4"
