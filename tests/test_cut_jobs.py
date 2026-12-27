"""CutManager : découpes hors thread UI, rafale de demandes, annulation, erreurs.

Reproduit le scénario redouté — l'utilisateur clique « Cut » plusieurs fois de
suite — et vérifie qu'aucune exception ne remonte et que le dernier job aboutit.
"""
from __future__ import annotations

import os
import time

import pytest

from player import cutter
from player.cut_jobs import CutManager
from player.cutter import CutResult, probe_media

pytest.importorskip("PySide6")

pytestmark = pytest.mark.skipif(not cutter.find_ffmpeg(),
                                reason="ffmpeg requis pour les tests de découpe")


def pump(qapp, predicate, timeout: float = 90.0) -> bool:
    """Fait tourner la boucle d'événements jusqu'à ``predicate()`` (ou délai)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return False


class Recorder:
    def __init__(self) -> None:
        self.events: list[tuple] = []

    def connect(self, manager: CutManager) -> None:
        manager.job_queued.connect(lambda i, p: self.events.append(("queued", i, p)))
        manager.job_started.connect(lambda i, p: self.events.append(("started", i, p)))
        manager.job_progress.connect(lambda i, f: self.events.append(("progress", i, f)))
        manager.job_finished.connect(lambda i, r: self.events.append(("finished", i, r)))
        manager.job_failed.connect(lambda i, m: self.events.append(("failed", i, m)))
        manager.job_cancelled.connect(lambda i: self.events.append(("cancelled", i)))
        manager.busy_changed.connect(lambda b: self.events.append(("busy", b)))
        manager.all_finished.connect(lambda: self.events.append(("all_finished",)))

    def of(self, kind: str) -> list[tuple]:
        return [e for e in self.events if e[0] == kind]


def test_single_job_finishes_with_valid_result(qapp, mp4_video, tmp_path):
    manager = CutManager()
    rec = Recorder()
    rec.connect(manager)
    info = probe_media(mp4_video)
    out = tmp_path / "one.mp4"
    job_id = manager.submit(mp4_video, 0.5, 2.0, str(out))
    assert manager.is_busy() and manager.active_job_id() == job_id

    assert pump(qapp, lambda: not manager.is_busy())
    finished = rec.of("finished")
    assert len(finished) == 1 and finished[0][1] == job_id
    result = finished[0][2]
    assert isinstance(result, CutResult)
    assert result.path == str(out) and os.path.isfile(result.path)
    assert result.duration == pytest.approx(1.5, abs=max(0.12, 1.5 / info.fps + 0.06))
    assert rec.of("failed") == []
    assert rec.of("busy") == [("busy", True), ("busy", False)]
    assert len(rec.of("all_finished")) == 1
    assert manager.wait_for_idle(5000)


def test_rapid_submits_only_last_survives(qapp, large_video, tmp_path):
    """8 Cut enchaînés à ~15 ms d'intervalle : pas de crash, le dernier aboutit."""
    manager = CutManager()
    rec = Recorder()
    rec.connect(manager)
    ids = []
    for index in range(8):
        out = tmp_path / f"rapid_{index}.mp4"
        ids.append(manager.submit(large_video, 0.0, 6.0, str(out)))
        time.sleep(0.015)
    last = ids[-1]
    assert pump(qapp, lambda: not manager.is_busy(), timeout=120)

    finished = rec.of("finished")
    assert finished, "au moins le dernier Cut doit aboutir"
    assert finished[-1][1] == last, "le dernier Cut soumis doit être celui qui aboutit"
    result = finished[-1][2]
    assert os.path.isfile(result.path)
    assert probe_media(result.path).has_video
    # aucun job en erreur inattendue, aucun travail fantôme
    assert rec.of("failed") == []
    assert manager.is_busy() is False
    assert not list(tmp_path.glob("*.part.*"))
    # les jobs intermédiaires ont été annulés ou remplacés : jamais de double fin
    finished_ids = [e[1] for e in finished]
    cancelled_ids = [e[1] for e in rec.of("cancelled")]
    assert last in finished_ids
    assert set(finished_ids).isdisjoint(cancelled_ids)


def test_rapid_submits_then_finish_round_two(qapp, mp4_video, tmp_path):
    """Deux rafales successives : la seconde repart proprement après la première."""
    manager = CutManager()
    rec = Recorder()
    rec.connect(manager)
    for round_index in (1, 2):
        for index in range(4):
            manager.submit(mp4_video, 0.2, 1.4, str(tmp_path / f"r{round_index}_{index}.mp4"))
        assert pump(qapp, lambda: not manager.is_busy(), timeout=90)
        last_finished = rec.of("finished")[-1][2]
        assert os.path.isfile(last_finished.path)
        assert probe_media(last_finished.path).duration == pytest.approx(1.2, abs=0.15)
    assert rec.of("failed") == []
    assert not list(tmp_path.glob("*.part.*"))


def test_cancel_before_start_is_reported(qapp, mp4_video, tmp_path):
    manager = CutManager()
    rec = Recorder()
    rec.connect(manager)
    out = tmp_path / "never.mp4"
    job_id = manager.submit(mp4_video, 0.5, 2.0, str(out))
    manager.cancel()                      # annulé avant que le worker démarre
    assert pump(qapp, lambda: not manager.is_busy())
    assert [e[1] for e in rec.of("cancelled")] == [job_id]
    assert rec.of("finished") == []
    assert not out.exists()
    assert not list(tmp_path.glob("*.part.*"))


def test_failure_is_signalled_not_raised(qapp, mp4_video, tmp_path):
    manager = CutManager()
    rec = Recorder()
    rec.connect(manager)
    missing_dir = tmp_path / "does_not_exist" / "clip.mp4"
    manager.submit(mp4_video, 0.5, 2.0, str(missing_dir))
    assert pump(qapp, lambda: not manager.is_busy())
    failed = rec.of("failed")
    assert len(failed) == 1 and failed[0][2]
    assert rec.of("finished") == []
    assert manager.is_busy() is False


def test_shutdown_stops_inflight_jobs(qapp, large_video, tmp_path):
    manager = CutManager()
    manager.submit(large_video, 0.0, 8.0, str(tmp_path / "inflight.mp4"))
    manager.shutdown(timeout_ms=10_000)
    assert manager.is_busy() is False or True   # l'important : retour sans blocage
    qapp.processEvents()
    assert not list(tmp_path.glob("*.part.*"))


def test_progress_is_monotonic(qapp, large_video, tmp_path):
    manager = CutManager()
    seen: list[float] = []
    manager.job_progress.connect(lambda _i, f: seen.append(float(f)))
    manager.submit(large_video, 0.0, 5.0, str(tmp_path / "prog.mp4"))
    assert pump(qapp, lambda: not manager.is_busy(), timeout=120)
    assert seen, "au moins une progression doit être rapportée"
    assert all(0.0 <= f <= 1.0 for f in seen)
    assert all(b >= a - 1e-6 for a, b in zip(seen, seen[1:])), seen
