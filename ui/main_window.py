"""Fenêtre principale : vidéo centrée + barre de contrôles flottante,
dock latéral « pistes audio », menus, raccourcis, drag & drop avec halo.

L'habillage est en glassmorphisme : fond « aurore » peint par la fenêtre
(:class:`ui.glass.AuroraBackdrop`), panneaux de verre translucides
(:class:`ui.glass.GlassSurface`) et flou léger temps réel derrière la barre de
contrôle (:class:`ui.glass.VideoFrost`). L'ensemble est piloté par
:class:`ui.glass.GlassController`.
"""
from __future__ import annotations

import os

from PySide6.QtCore import QRectF, Qt, QUrl
from PySide6.QtGui import QAction, QColor, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (QDockWidget, QFileDialog, QGridLayout,
                               QMainWindow, QWidget)

from player.backend import MpvBackend, VIDEO_EXTS
from player.mixer import AudioMixer
from ui.audio_panel import AudioPanel
from ui.backdrop import BackdropMode
from ui.controls import ControlsBar
from ui.glass import GlassController
from ui.video_widget import VideoWidget

VIDEO_FILTER = "Vidéos (*" + " *".join(VIDEO_EXTS) + ");;Tous les fichiers (*)"


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("MultiAudio Player")
        self.resize(1120, 680)
        self.setMinimumSize(760, 460)
        self.setAcceptDrops(True)

        # --- moteur + mixeur ---
        self.backend = MpvBackend()
        self.mixer = AudioMixer(self.backend)

        # --- zone vidéo + barre flottante superposée (même cellule) ---
        self.video = VideoWidget()
        self.controls = ControlsBar()
        self.controls.setMaximumWidth(900)

        central = QWidget()
        grid = QGridLayout(central)
        grid.setContentsMargins(14, 14, 14, 14)
        grid.setSpacing(0)
        grid.addWidget(self.video, 0, 0)
        grid.addWidget(self.controls, 0, 0, Qt.AlignBottom | Qt.AlignHCenter)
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

        # --- menu ---
        menu = self.menuBar().addMenu("&Fichier")
        open_act = QAction("Ouvrir…", self)
        open_act.setShortcut(QKeySequence.Open)
        open_act.triggered.connect(self.open_file_dialog)
        quit_act = QAction("Quitter", self)
        quit_act.setShortcut(QKeySequence.Quit)
        quit_act.triggered.connect(self.close)
        menu.addAction(open_act)
        menu.addAction(quit_act)

        # --- raccourcis ---
        QShortcut(QKeySequence("Space"), self, activated=self.backend.toggle_pause)
        QShortcut(QKeySequence("F"), self, activated=self.toggle_fullscreen)
        QShortcut(QKeySequence("Left"), self, activated=lambda: self.backend.seek_relative(-5))
        QShortcut(QKeySequence("Right"), self, activated=lambda: self.backend.seek_relative(5))
        QShortcut(QKeySequence("O"), self, activated=self.open_file_dialog)

        # --- backend -> UI ---
        self.backend.position_changed.connect(self.controls.set_position)
        self.backend.duration_changed.connect(self.controls.set_duration)
        self.backend.pause_changed.connect(self.controls.set_paused)
        self.backend.pause_changed.connect(lambda paused: self.glass.set_playing(not paused))
        self.backend.file_loaded.connect(self._on_file_loaded)
        self.backend.eof_reached.connect(lambda: self.controls.set_paused(True))
        self.backend.audio_tracks_changed.connect(self._on_audio_tracks)

        # --- UI -> backend ---
        self.controls.play_pause_clicked.connect(self.backend.toggle_pause)
        self.controls.stop_clicked.connect(self.backend.stop)
        self.controls.seek_requested.connect(self.backend.seek)
        self.controls.volume_changed.connect(self.backend.set_volume)
        self.controls.fullscreen_clicked.connect(self.toggle_fullscreen)
        self.controls.open_clicked.connect(self.open_file_dialog)
        self.video.double_clicked.connect(self.toggle_fullscreen)
        self.audio_panel.tracks_changed.connect(self.mixer.schedule_apply)
        self.mixer.mix_applied.connect(self._on_mix_applied)

        self.statusBar().showMessage("Glissez-déposez une vidéo ou Fichier > Ouvrir…")

    # ------------------------------------------------------------------ #
    def start_player(self) -> None:
        """À appeler après show() : le winId natif est alors disponible."""
        self.glass.install()
        self.backend.attach_video(int(self.video.winId()))
        self.backend.set_volume(self.controls.volume_slider.value())

    # ------------------------------------------------------------------ #
    def open_file_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Ouvrir une vidéo", "", VIDEO_FILTER)
        if path:
            self.load_file(path)

    def load_file(self, path: str) -> None:
        self.video.overlay.hide()  # la vidéo prend la place de la carte de drop
        self.video.set_drag_active(False)
        self.backend.load(path)
        self.glass.set_playing(True)   # le flou vidéo redémarre avec la lecture

    def _on_file_loaded(self, path: str) -> None:
        name = os.path.basename(path) if path else "MultiAudio Player"
        self.setWindowTitle(f"{name} — MultiAudio Player")

    def _on_audio_tracks(self, raw_tracks: list[dict]) -> None:
        # Panneau d'abord, mix ensuite : une erreur de mix ne masque jamais les pistes.
        self.mixer.set_tracks(raw_tracks)
        self.audio_panel.set_tracks(self.mixer.tracks)
        self.mixer.apply()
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
        glass = getattr(self, "glass", None)
        if glass is not None:
            glass.shutdown()
        super().closeEvent(event)

    # ------------------------------------------------------------------ #
    def closeEvent(self, event) -> None:  # noqa: N802 (Qt)
        """Arrête libmpv avant la destruction des widgets : sinon mpv peut
        émettre un signal vers un QObject déjà supprimé (RuntimeError)."""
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
