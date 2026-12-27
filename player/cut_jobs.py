"""Exécution des découpes hors du thread UI.

:class:`CutManager` possède un pool de threads (1 par défaut : les découpes
s'exécutent en série) et expose des signaux Qt. Il est conçu pour qu'une
rafale de demandes — l'utilisateur qui clique « Cut » dix fois de suite —
ne puisse jamais planter l'application :

* chaque demande reçoit un identifiant et un jeton d'annulation ;
* une nouvelle demande annule toutes les découpes encore en vol (le
  sous-processus ffmpeg est tué, le fichier temporaire supprimé) ;
* un travail déjà annulé avant de démarrer sort immédiatement ;
* toute exception dans le thread de travail est convertie en signal
  ``job_failed`` — jamais de traceback qui remonte dans Qt.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from player.cutter import CancelToken, CutCancelled, CutError, CutResult, cut_clip


@dataclass
class CutJob:
    id: int
    source: str
    start: float
    end: float
    out_path: str
    token: CancelToken = field(default_factory=CancelToken)

    @property
    def cancelled(self) -> bool:
        return self.token.is_cancelled()


class _CutRunnable(QRunnable):
    """Travail exécuté dans le pool ; ne touche jamais aux attributs du manager."""

    def __init__(self, manager: "CutManager", job: CutJob) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._manager = manager
        self._job = job

    def run(self) -> None:  # noqa: D401 (méthode Qt)
        job = self._job
        manager = self._manager
        try:
            if job.token.is_cancelled():
                raise CutCancelled("Découpe annulée")
            manager.started_from_worker.emit(job.id)

            def report(fraction: float) -> None:
                manager.progress_from_worker.emit(job.id, float(fraction))

            result: CutResult = cut_clip(
                job.source, job.start, job.end, job.out_path,
                progress=report, cancel=job.token,
            )
        except CutCancelled:
            manager.cancelled_from_worker.emit(job.id)
        except CutError as exc:
            manager.failed_from_worker.emit(job.id, str(exc))
        except Exception as exc:  # filet de sécurité : le thread ne crashe jamais
            manager.failed_from_worker.emit(job.id, f"Erreur inattendue : {exc}")
        else:
            manager.finished_from_worker.emit(job.id, result)


class CutManager(QObject):
    """File de découpes asynchrone avec annulation."""

    job_queued = Signal(int, str)        # id, destination
    job_started = Signal(int, str)       # id, destination
    job_progress = Signal(int, float)    # id, fraction 0..1
    job_finished = Signal(int, object)   # id, CutResult
    job_failed = Signal(int, str)        # id, message
    job_cancelled = Signal(int)          # id
    busy_changed = Signal(bool)
    all_finished = Signal()

    # signaux internes émis depuis le thread de travail (connexion queued)
    started_from_worker = Signal(int)
    progress_from_worker = Signal(int, float)
    finished_from_worker = Signal(int, object)
    failed_from_worker = Signal(int, str)
    cancelled_from_worker = Signal(int)

    def __init__(self, parent: QObject | None = None, max_parallel: int = 1) -> None:
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max(1, int(max_parallel)))
        self._jobs: dict[int, CutJob] = {}
        self._latest_id: int | None = None
        self._ids = itertools.count(1)

        from PySide6.QtCore import Qt

        queued = Qt.QueuedConnection
        self.started_from_worker.connect(self._handle_started, queued)
        self.progress_from_worker.connect(self._handle_progress, queued)
        self.finished_from_worker.connect(self._handle_finished, queued)
        self.failed_from_worker.connect(self._handle_failed, queued)
        self.cancelled_from_worker.connect(self._handle_cancelled, queued)

    # ------------------------------------------------------------------ #
    #  API publique                                                       #
    # ------------------------------------------------------------------ #
    def submit(self, source: str, start: float, end: float, out_path: str) -> int:
        """Met une découpe en file. Toute découpe en vol est d'abord annulée."""
        self.cancel_all()
        job = CutJob(id=next(self._ids), source=source, start=float(start),
                     end=float(end), out_path=out_path)
        self._jobs[job.id] = job
        self._latest_id = job.id
        was_idle = len(self._jobs) == 1
        self.job_queued.emit(job.id, job.out_path)
        self._pool.start(_CutRunnable(self, job))
        if was_idle:
            self.busy_changed.emit(True)
        return job.id

    def cancel(self, job_id: int | None = None) -> None:
        """Annule un travail précis (ou le dernier soumis si ``None``)."""
        target = self._latest_id if job_id is None else job_id
        job = self._jobs.get(target) if target is not None else None
        if job is not None:
            job.token.cancel()

    def cancel_all(self) -> None:
        """Annule tous les travaux en vol (en cours ou en attente)."""
        for job in list(self._jobs.values()):
            job.token.cancel()

    def is_busy(self) -> bool:
        return bool(self._jobs)

    def active_job_id(self) -> int | None:
        """Identifiant du dernier travail soumis s'il est encore en vol."""
        return self._latest_id if self._latest_id in self._jobs else None

    def job(self, job_id: int) -> CutJob | None:
        return self._jobs.get(job_id)

    def wait_for_idle(self, timeout_ms: int = 30_000) -> bool:
        """Attend la fin de tous les travaux (tests / fermeture de l'app)."""
        return self._pool.waitForDone(int(timeout_ms))

    def shutdown(self, timeout_ms: int = 5_000) -> None:
        """Annule tout et attend la fin des threads (appel à la fermeture)."""
        self.cancel_all()
        self._pool.waitForDone(int(timeout_ms))

    # ------------------------------------------------------------------ #
    #  Slots (thread principal)                                           #
    # ------------------------------------------------------------------ #
    def _handle_started(self, job_id: int) -> None:
        job = self._jobs.get(job_id)
        if job is not None:
            self.job_started.emit(job_id, job.out_path)

    def _handle_progress(self, job_id: int, fraction: float) -> None:
        if job_id in self._jobs:
            self.job_progress.emit(job_id, max(0.0, min(1.0, float(fraction))))

    def _handle_finished(self, job_id: int, result: object) -> None:
        job = self._jobs.pop(job_id, None)
        if job is None:
            return  # travail déjà annulé/remplacé : résultat obsolète ignoré
        self._latest_id = None if self._latest_id == job_id else self._latest_id
        self.job_finished.emit(job_id, result)
        self._maybe_idle()

    def _handle_failed(self, job_id: int, message: str) -> None:
        job = self._jobs.pop(job_id, None)
        if job is None:
            return
        self._latest_id = None if self._latest_id == job_id else self._latest_id
        self.job_failed.emit(job_id, message)
        self._maybe_idle()

    def _handle_cancelled(self, job_id: int) -> None:
        job = self._jobs.pop(job_id, None)
        if job is None:
            return
        self._latest_id = None if self._latest_id == job_id else self._latest_id
        self.job_cancelled.emit(job_id)
        self._maybe_idle()

    def _maybe_idle(self) -> None:
        if not self._jobs:
            self._latest_id = None
            self.busy_changed.emit(False)
            self.all_finished.emit()
