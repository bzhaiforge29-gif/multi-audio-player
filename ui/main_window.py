"""Fenêtre principale : vidéo centrée + barre de contrôles flottante,
barre de crop (sélection début/fin + Cut), dock latéral « pistes audio »,
menus, raccourcis, drag & drop avec halo.

Lecture limitée à la sélection : chaque position remontée par mpv est
confrontée à :meth:`player.crop.CropSelection.playback_action` :

* avant ``in``   -> seek sur ``in`` ;
* après ``out``  -> pause sur la dernière image de la sélection (ou retour
  à ``in`` si la boucle est activée).

Les découpes passent par :class:`player.cut_jobs.CutManager` (pool de threads) :
l'UI n'est jamais bloquée, une nouvelle demande annule la précédente.

L'habillage est en glassmorphisme : fond « aurore » peint par la fenêtre
(:class:`ui.glass.AuroraBackdrop`), panneaux de verre translucides
(:class:`ui.glass.GlassSurface`) et flou léger temps réel derrière la barre de
contrôle (:class:`ui.glass.VideoFrost`). L'ensemble est piloté par
:class:`ui.glass.GlassController`.
"""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QRectF, Qt, QUrl
from PySide6.QtGui import QAction, QColor, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (QDockWidget, QFileDialog, QGridLayout,
                               QMainWindow, QWidget)

from player.backend import MpvBackend, VIDEO_EXTS
from player.crop import (DEFAULT_FPS, PlaybackAction, format_span,
                         format_timecode, frame_duration, snap_to_frame)
from player.cut_jobs import CutManager
from player.cutter import CutResult, default_output_path, probe_media
from player.mixer import AudioMixer
from player.version import APP_NAME, __version__
from ui.audio_panel import AudioPanel
from ui.backdrop import BackdropMode
from ui.controls import ControlsBar
from ui.crop_bar import CropBar
from ui.glass import GlassController
from ui.video_widget import VideoWidget

VIDEO_FILTER = "Vidéos (*" + " *".join(VIDEO_EXTS) + ");;Tous les fichiers (*)"
_LIMIT_DEBOUNCE_S = 0.25    # anti-rafale : un seul seek par quart de seconde
_IN_SEEK_GUARD_S = 0.05     # garde-fou court pour le rattrapage vers « in »


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1120, 720)
        self.setMinimumSize(760, 520)
        self.setAcceptDrops(True)

        # --- moteur + mixeur ---
        self.backend = MpvBackend()
        self.mixer = AudioMixer(self.backend)
        self.cut_manager = CutManager(self)

        # --- état de lecture / média ---
        self._current_path = ""
        self._media_fps = DEFAULT_FPS
        self._position = 0.0
        self._paused = True
        self._last_limit_ts = 0.0
        self._last_in_seek_ts = 0.0
        self._current_cut_id: int | None = None
        self.last_cut: CutResult | None = None

        # --- zone vidéo + barre flottante superposée (même cellule) ---
        self.video = VideoWidget()
        self.controls = ControlsBar()
        self.controls.setMaximumWidth(900)

        # --- barre de crop (sélection début/fin + Cut) ---
        self.crop = CropBar()
        self.selection = self.crop.selection      # raccourci

        central = QWidget()
        grid = QGridLayout(central)
        grid.setContentsMargins(14, 14, 14, 14)
        grid.setSpacing(0)
        grid.setVerticalSpacing(10)
        grid.addWidget(self.video, 0, 0)
        grid.addWidget(self.controls, 0, 0, Qt.AlignBottom | Qt.AlignHCenter)
        grid.addWidget(self.crop, 1, 0)
        grid.setRowStretch(0, 1)
        self.setCentralWidget(central)

        # --- dock pistes audio ---
        self.audio_panel = AudioPanel()
        dock = QDockWidget("🎚  Mixage audio", self)
        dock.setObjectName("audioDock")
        dock.setAllowedAreas(Qt.RightDockWidgetArea | Qt.LeftDockWidgetArea)
        dock.setFeatures(QDockWidget.DockWidgetClosable
                         | QDockWidget.DockWidgetMovable
                         | QDockWidget.DockWidgetFloatable)
        dock.setWidget(self.audio_panel)
        dock.setMinimumWidth(340)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)

        # --- glassmorphisme : fond aurore + panneaux de verre + flou vidéo ---
        self.glass = GlassController(self, over_video=[self.controls],
                                     over_chrome=[self.audio_panel],
                                     video_anchor=self.video)

        # --- menus ---
        menu = self.menuBar().addMenu("&Fichier")
        open_act = QAction("Ouvrir…", self)
        open_act.setShortcut(QKeySequence.Open)          # Ctrl+O
        open_act.triggered.connect(self.open_file_dialog)
        quit_act = QAction("Quitter", self)
        quit_act.setShortcut(QKeySequence.Quit)
        quit_act.triggered.connect(self.close)
        menu.addAction(open_act)
        menu.addAction(quit_act)

        crop_menu = self.menuBar().addMenu("&Sélection")
        crop_menu.addAction(self._menu_action("Définir le début (In)", self.crop.set_in_at_playhead))
        crop_menu.addAction(self._menu_action("Définir la fin (Out)", self.crop.set_out_at_playhead))
        crop_menu.addAction(self._menu_action("Effacer la sélection", self.crop.reset_selection))
        crop_menu.addAction(self._menu_action("Boucler sur la sélection", self.crop.toggle_loop))
        crop_menu.addSeparator()
        crop_menu.addAction(self._menu_action("Cut — exporter le clip (Ctrl+Entrée)",
                                              self.cut_selection))
        crop_menu.addAction(self._menu_action("Annuler la découpe", self.cancel_cut))

        # --- raccourcis ---
        QShortcut(QKeySequence("Space"), self, activated=self.toggle_play)
        QShortcut(QKeySequence("F"), self, activated=self.toggle_fullscreen)
        QShortcut(QKeySequence("Left"), self, activated=lambda: self.seek_relative(-5))
        QShortcut(QKeySequence("Right"), self, activated=lambda: self.seek_relative(5))
        QShortcut(QKeySequence("Shift+Left"), self, activated=lambda: self.seek_relative(-1))
        QShortcut(QKeySequence("Shift+Right"), self, activated=lambda: self.seek_relative(1))
        # Sélection : I = début, O = fin, ⌫ = effacer, L = boucle.
        # (Ouvrir reste Ctrl+O — l'ancien raccourci « O » ouvrait un fichier.)
        QShortcut(QKeySequence("I"), self, activated=self.crop.set_in_at_playhead)
        QShortcut(QKeySequence("O"), self, activated=self.crop.set_out_at_playhead)
        QShortcut(QKeySequence("Backspace"), self, activated=self.crop.reset_selection)
        QShortcut(QKeySequence("L"), self, activated=self.crop.toggle_loop)
        QShortcut(QKeySequence(","), self, activated=lambda: self.step_frame(-1))
        QShortcut(QKeySequence("."), self, activated=lambda: self.step_frame(1))
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.cut_selection)

        # --- backend -> UI ---
        self.backend.position_changed.connect(self._on_position)
        self.backend.duration_changed.connect(self._on_duration)
        self.backend.pause_changed.connect(self._on_pause)
        self.backend.pause_changed.connect(lambda paused: self.glass.set_playing(not paused))
        self.backend.file_loaded.connect(self._on_file_loaded)
        self.backend.eof_reached.connect(self._on_eof)
        self.backend.audio_tracks_changed.connect(self._on_audio_tracks)

        # --- UI -> backend ---
        self.controls.play_pause_clicked.connect(self.toggle_play)
        self.controls.stop_clicked.connect(self.stop_playback)
        self.controls.seek_requested.connect(self.seek_to)
        self.controls.volume_changed.connect(self.backend.set_volume)
        self.controls.fullscreen_clicked.connect(self.toggle_fullscreen)
        self.controls.open_clicked.connect(self.open_file_dialog)
        self.video.double_clicked.connect(self.toggle_fullscreen)
        self.audio_panel.tracks_changed.connect(self.mixer.schedule_apply)
        self.mixer.mix_applied.connect(self._on_mix_applied)

        # --- barre de crop ---
        self.crop.seek_requested.connect(self.seek_to)
        self.crop.step_requested.connect(self.step_frame)
        self.crop.selection_changed.connect(self._on_selection_changed)
        self.crop.cut_requested.connect(self.cut_selection)
        self.crop.cancel_requested.connect(self.cancel_cut)
        self.crop.loop_toggled.connect(self._on_loop_toggled)

        # --- découpes (thread de fond) ---
        self.cut_manager.job_progress.connect(self._on_cut_progress)
        self.cut_manager.job_finished.connect(self._on_cut_finished)
        self.cut_manager.job_failed.connect(self._on_cut_failed)
        self.cut_manager.job_cancelled.connect(self._on_cut_cancelled)

        self.statusBar().showMessage("Glissez-déposez une vidéo ou Fichier > Ouvrir…")

    def _menu_action(self, label: str, slot) -> QAction:
        action = QAction(label, self)
        action.triggered.connect(slot)
        return action

    # ------------------------------------------------------------------ #
    def start_player(self) -> None:
        """À appeler après show() : le winId natif est alors disponible."""
        self.glass.install()
        self.backend.attach_video(int(self.video.winId()))
        self.backend.set_volume(self.controls.volume_slider.value())

    # ------------------------------------------------------------------ #
    #  Chargement                                                        #
    # ------------------------------------------------------------------ #
    def open_file_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Ouvrir une vidéo", "", VIDEO_FILTER)
        if path:
            self.load_file(path)

    def load_file(self, path: str) -> None:
        self.video.overlay.hide()  # la vidéo prend la place de la carte de drop
        self.video.set_drag_active(False)
        # toute découpe en cours concerne l'ancienne vidéo
        self.cut_manager.cancel_all()
        self._current_cut_id = None
        self.crop.set_busy(False)

        self._current_path = os.path.abspath(path)
        self._paused = True
        self._position = 0.0
        self._last_limit_ts = 0.0

        duration = 0.0
        fps = DEFAULT_FPS
        try:
            info = probe_media(self._current_path)
            duration = info.duration
            fps = info.fps
        except Exception as exc:  # fichier exotique : mpv donnera la durée
            print(f"[crop] sonde indisponible pour {path} : {exc}", flush=True)
        self._media_fps = fps
        self.crop.set_media(self._current_path, duration, fps)
        self.backend.load(path)
        self.glass.set_playing(True)   # le flou vidéo redémarre avec la lecture

    def _on_file_loaded(self, path: str) -> None:
        name = os.path.basename(path) if path else APP_NAME
        self.setWindowTitle(f"{name} — {APP_NAME} {__version__}")
        # la borne « end » est une option de lecture : on la réapplique au fichier chargé
        self._apply_playback_range()

    # ------------------------------------------------------------------ #
    #  Lecture                                                           #
    # ------------------------------------------------------------------ #
    def _on_position(self, pos: float) -> None:
        raw = float(pos)
        corrected = self._enforce_selection(raw)
        if corrected is not None:
            pos = corrected
        elif self.selection.is_ready() and self.backend.is_paused():
            # mpv peut émettre une position tardive après la pause (au-delà de
            # « out ») : en pause, l'affichage reste borné à la sélection.
            sel = self.selection
            limit = max(sel.in_s, sel.out_s - frame_duration(sel.fps))
            pos = min(max(raw, sel.in_s), limit)
        self._position = float(pos)
        self.controls.set_position(pos)
        self.crop.set_position(pos)

    def _on_duration(self, duration: float) -> None:
        self.controls.set_duration(duration)
        # La sonde a échoué (ou fichier chargé sans probe) : la durée de mpv prend le relais.
        if duration > 0 and not self.selection.is_ready() and self._current_path:
            self.crop.set_media(self._current_path, duration, self._media_fps)

    def _on_pause(self, paused: bool) -> None:
        self._paused = bool(paused)
        self.controls.set_paused(paused)
        if not self._paused:
            self._last_limit_ts = 0.0   # nouvelle lecture : réarme le garde-fou
            self._last_in_seek_ts = 0.0

    def _on_eof(self) -> None:
        sel = self.selection
        if self.crop.loop_enabled and sel.is_ready():
            self._last_limit_ts = 0.0
            self.backend.seek(sel.in_s)
            self.backend.play()
            return
        self._paused = True
        self.controls.set_paused(True)
        self.glass.set_playing(False)

    def _enforce_selection(self, pos: float) -> float | None:
        """Applique la lecture limitée à [in, out] (arrêt ou boucle).

        Renvoie la position à afficher quand une correction a eu lieu, ``None``
        si la position est déjà dans la plage.
        """
        sel = self.selection
        if not sel.is_ready() or self.backend.is_paused():
            return None
        action = sel.playback_action(pos, loop=self.crop.loop_enabled)
        if action is PlaybackAction.CONTINUE:
            return None
        now = time.monotonic()
        if action is PlaybackAction.SEEK_IN:
            # Rattrapage immédiat : un seek vers « in » ne peut pas boucler,
            # inutile de le retarder (garde-fou 50 ms contre les rafales mpv).
            if now - self._last_in_seek_ts < _IN_SEEK_GUARD_S:
                return None
            self._last_in_seek_ts = now
            self.backend.seek(sel.in_s)
            return sel.in_s
        if now - self._last_limit_ts < _LIMIT_DEBOUNCE_S:
            return None
        self._last_limit_ts = now
        if action is PlaybackAction.LOOP:
            self.backend.seek(sel.in_s)
            return sel.in_s
        # STOP : pause sur la dernière image de la sélection
        last_frame = max(sel.in_s,
                         snap_to_frame(sel.out_s - frame_duration(sel.fps), sel.fps))
        last_frame = min(last_frame, max(sel.in_s, sel.out_s - 1e-3))
        self.backend.pause()
        self.backend.seek(last_frame)
        return last_frame

    def toggle_play(self) -> None:
        """Espace / bouton play : repart de ``in`` si la tête est hors sélection."""
        if self.backend.is_paused():
            sel = self.selection
            if sel.is_ready():
                # dernière image jouable : au-delà (ou collé dessus), on repart de in
                last_playable = sel.out_s - frame_duration(sel.fps)
                if self._position < sel.in_s - 1e-3 or self._position > last_playable - 1e-3:
                    self.backend.seek(sel.in_s)
                    self._position = sel.in_s
                    self.controls.set_position(sel.in_s)
                    self.crop.set_position(sel.in_s)
            self._last_limit_ts = 0.0
            self._last_in_seek_ts = 0.0
        self.backend.toggle_pause()

    def stop_playback(self) -> None:
        self.backend.stop()
        self._position = 0.0
        self._paused = True
        self.controls.set_position(0.0)
        self.crop.set_position(0.0)

    def seek_to(self, seconds: float) -> None:
        """Seek (barre de progression, ruban, raccourcis) borné à la sélection."""
        sel = self.selection
        target = max(0.0, float(seconds))
        if sel.is_ready():
            limit = max(sel.in_s, sel.out_s - frame_duration(sel.fps))
            target = min(max(target, sel.in_s), limit)
        self._position = target
        self.controls.set_position(target)
        self.crop.set_position(target)
        self.backend.seek(target)

    def seek_relative(self, delta: float) -> None:
        self.seek_to(self._position + delta)

    def step_frame(self, frames: int) -> None:
        """Pas de ±n images autour de la position courante (snap sur la grille)."""
        sel = self.selection
        if not sel.is_ready():
            return
        self.seek_to(sel.step_position(self._position, frames))

    # ------------------------------------------------------------------ #
    #  Sélection                                                         #
    # ------------------------------------------------------------------ #
    def _on_selection_changed(self, in_s: float, out_s: float) -> None:
        self.statusBar().showMessage(
            f"Sélection : {format_timecode(in_s)} → {format_timecode(out_s)} "
            f"({format_span(out_s - in_s)})")
        if self.crop.track.is_dragging():
            return
        self._apply_playback_range()
        sel = self.selection
        if sel.is_ready() and self.backend.is_paused():
            if self._position < sel.in_s - 1e-3 or self._position > sel.out_s + 1e-3:
                self.seek_to(sel.clamp_position(self._position))

    def _apply_playback_range(self) -> None:
        """Impose la sélection à mpv lui-même (``end`` + ``ab-loop``).

        C'est ce qui garantit l'arrêt à l'image près : le garde-fou
        ``_enforce_selection`` ne voit la position que par à-coups.
        """
        sel = self.selection
        if not sel.is_ready() or not self._current_path:
            return
        self.backend.set_playback_range(sel.in_s, sel.out_s, self.crop.loop_enabled)

    def _on_loop_toggled(self, enabled: bool) -> None:
        self.statusBar().showMessage(
            "Boucle sur la sélection activée" if enabled else "Boucle désactivée")
        self._apply_playback_range()

    # ------------------------------------------------------------------ #
    #  Cut                                                               #
    # ------------------------------------------------------------------ #
    def cut_selection(self) -> None:
        """Exporte [in, out] en clip MP4 (ffmpeg/PyAV) via CutManager."""
        path = self._current_path
        sel = self.selection
        if not path or not os.path.isfile(path):
            self.crop.set_status("Ouvre une vidéo avant de lancer un Cut.", "error")
            return
        if not sel.is_ready():
            self.crop.set_status("Durée inconnue : impossible de découper.", "error")
            return
        try:
            dst = default_output_path(path, sel.in_s, sel.out_s)
        except Exception as exc:
            self.crop.set_status(f"Destination impossible : {exc}", "error")
            return
        self.last_cut = None
        self.crop.set_busy(True)
        self.crop.set_status(f"Cut en cours → {os.path.basename(dst)}")
        self._current_cut_id = self.cut_manager.submit(path, sel.in_s, sel.out_s, dst)

    def cancel_cut(self) -> None:
        if self.cut_manager.is_busy():
            self.crop.set_status("Annulation…")
            self.cut_manager.cancel()

    def _on_cut_progress(self, job_id: int, fraction: float) -> None:
        if job_id != self._current_cut_id:
            return   # travail remplacé par une demande plus récente
        self.crop.set_progress(fraction)

    def _on_cut_finished(self, job_id: int, result: object) -> None:
        if job_id != self._current_cut_id:
            return
        self._current_cut_id = None
        self.last_cut = result if isinstance(result, CutResult) else None
        self.crop.set_busy(False)
        if isinstance(result, CutResult):
            self.crop.set_status(
                f"Clip exporté : {os.path.basename(result.path)} "
                f"({format_span(result.duration)})", "ok")
            self.statusBar().showMessage(f"✂ Clip exporté : {result.path}")
        else:
            self.crop.set_status("Cut terminé.", "ok")

    def _on_cut_failed(self, job_id: int, message: str) -> None:
        if job_id != self._current_cut_id:
            return
        self._current_cut_id = None
        self.crop.set_busy(False)
        self.crop.set_status(f"Échec du Cut : {message}", "error")
        self.statusBar().showMessage(f"✂ Échec du Cut : {message}")

    def _on_cut_cancelled(self, job_id: int) -> None:
        if job_id != self._current_cut_id:
            return
        self._current_cut_id = None
        self.crop.set_busy(False)
        self.crop.set_status("Cut annulé.")
        self.statusBar().showMessage("✂ Cut annulé")

    # ------------------------------------------------------------------ #
    def _on_audio_tracks(self, raw_tracks: list[dict]) -> None:
        # Panneau d'abord, mix ensuite : une erreur de mix ne masque jamais les pistes.
        if getattr(self.backend, "_closed", False):
            return   # signal en retard après fermeture : libmpv est déjà arrêté
        try:
            self.mixer.set_tracks(raw_tracks)
            self.audio_panel.set_tracks(self.mixer.tracks)
            self.mixer.apply()
        except Exception as exc:
            print(f"[mix] mise à jour des pistes ignorée : {exc}", flush=True)
            return
        n = len(raw_tracks)
        if n:
            self.statusBar().showMessage(f"{n} piste(s) audio détectée(s) — mix automatique actif")
        else:
            self.statusBar().showMessage("Aucune piste audio dans ce fichier")

    def _on_mix_applied(self, count: int) -> None:
        if count == 0 and self.mixer.tracks:
            self.statusBar().showMessage("🔇 Aucune piste sélectionnée — silence")
        elif count:
            self.statusBar().showMessage(f"🎚 Mix de {count} piste(s) actif")

    # ------------------------------------------------------------------ #
    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()
        # le handle natif peut changer : on repose le backdrop et le flou d'aurore
        self.glass.reapply()
        self.glass.schedule_chrome_refresh()

    # --- peinture du fond « aurore » (le reste est en QSS / GlassSurface) ---
    def paintEvent(self, event) -> None:  # noqa: N802 (Qt)
        painter = QPainter(self)
        if self.glass.mode is BackdropMode.DISABLED:
            painter.fillRect(self.rect(), QColor(12, 10, 20))   # repli opaque
        elif not self.glass.native_active():
            self.glass.aurora.paint(painter, QRectF(self.rect()))
        painter.end()

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt)
        super().resizeEvent(event)
        glass = getattr(self, "glass", None)
        if glass is not None:
            glass.schedule_chrome_refresh()

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt)
        """Arrête flou, découpes et libmpv avant la destruction des widgets :
        sinon mpv peut émettre un signal vers un QObject déjà supprimé
        (RuntimeError)."""
        glass = getattr(self, "glass", None)
        if glass is not None:
            glass.shutdown()
        try:
            self.crop.shutdown()
        except Exception:
            pass
        try:
            self.cut_manager.shutdown()
        except Exception:
            pass
        self.backend.shutdown()
        super().closeEvent(event)

    # --- drag & drop (avec halo cyan sur la zone vidéo) ---
    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls() and self._first_video_url(event.mimeData().urls()):
            self.video.set_drag_active(True)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls() and self._first_video_url(event.mimeData().urls()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self.video.set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        url = self._first_video_url(event.mimeData().urls())
        if url:
            self.load_file(url.toLocalFile())
            event.acceptProposedAction()
        else:
            event.ignore()

    @staticmethod
    def _first_video_url(urls: list[QUrl]) -> QUrl | None:
        for u in urls:
            if u.isLocalFile() and u.toLocalFile().lower().endswith(VIDEO_EXTS):
                return u
        return None
