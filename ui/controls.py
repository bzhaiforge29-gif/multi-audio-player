"""Barre de contrôles flottante : surface de verre (glassmorphisme).

Une seule rangée, bien aérée :  ouvrir | lecture | stop | temps | progression
|| volume global | plein écran. Le bouton lecture est la pilule dégradée,
c'est le seul élément « fort » de la barre. Le fond translucide (alpha
0.24), la bordure 1 px claire, les coins arrondis et l'ombre douce sont
peints par :class:`ui.glass.GlassSurface` ; le flou vidéo temps réel y est
appliqué par :class:`ui.glass.VideoFrost`.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSlider, QWidget

from ui.glass import GLASS_OVERLAY, GlassSurface


def fmt_time(seconds: float) -> str:
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


class ControlsBar(GlassSurface):
    play_pause_clicked = Signal()
    stop_clicked = Signal()
    seek_requested = Signal(float)     # position visée en secondes
    volume_changed = Signal(int)       # 0-100
    fullscreen_clicked = Signal()
    open_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, palette=GLASS_OVERLAY)
        self.setObjectName("controlsBar")
        self._duration = 0.0
        self._position = 0.0
        self._seeking = False
        self._last_volume = 80

        self.open_btn = QPushButton("📂")
        self.open_btn.setObjectName("iconBtn")
        self.open_btn.setToolTip("Ouvrir une vidéo (O)")
        self.open_btn.setFixedSize(40, 40)

        self.play_btn = QPushButton("▶")
        self.play_btn.setObjectName("playBtn")
        self.play_btn.setToolTip("Lecture / Pause (Espace)")
        self.play_btn.setFixedSize(52, 52)

        self.stop_btn = QPushButton("⏹")
        self.stop_btn.setObjectName("iconBtn")
        self.stop_btn.setToolTip("Stop")
        self.stop_btn.setFixedSize(40, 40)

        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setObjectName("timeLabel")

        self.progress = QSlider(Qt.Horizontal)
        self.progress.setObjectName("progressSlider")
        self.progress.setRange(0, 1000)
        self.progress.setToolTip("Progression — glissez pour naviguer")

        self.vol_btn = QPushButton("🔊")
        self.vol_btn.setObjectName("iconBtn")
        self.vol_btn.setToolTip("Volume global — cliquez pour couper / rétablir le son")
        self.vol_btn.setFixedSize(40, 40)

        self.volume_slider = QSlider(Qt.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(80)
        self.volume_slider.setFixedWidth(100)
        self.volume_slider.setToolTip("Volume global")

        self.fs_btn = QPushButton("⛶")
        self.fs_btn.setObjectName("iconBtn")
        self.fs_btn.setToolTip("Plein écran (F) — double-clic sur la vidéo aussi")
        self.fs_btn.setFixedSize(40, 40)

        layout = QHBoxLayout(self)
        self.fit_layout(layout, base=(12, 10, 12, 10))
        layout.setSpacing(10)
        layout.addWidget(self.open_btn)
        layout.addWidget(self.play_btn)
        layout.addWidget(self.stop_btn)
        layout.addWidget(self.time_label)
        layout.addWidget(self.progress, 1)
        layout.addWidget(self.vol_btn)
        layout.addWidget(self.volume_slider)
        layout.addWidget(self.fs_btn)

        self.play_btn.clicked.connect(self.play_pause_clicked)
        self.stop_btn.clicked.connect(self.stop_clicked)
        self.fs_btn.clicked.connect(self.fullscreen_clicked)
        self.open_btn.clicked.connect(self.open_clicked)
        self.volume_slider.valueChanged.connect(self._on_volume_slider)
        self.vol_btn.clicked.connect(self._on_toggle_mute)

        self.progress.sliderPressed.connect(self._on_seek_start)
        self.progress.sliderMoved.connect(self._on_seek_move)
        self.progress.sliderReleased.connect(self._on_seek_end)

    # ------------------------------------------------------------------ #
    #  Volume global : clic sur l'icône = mute / rétablir                #
    # ------------------------------------------------------------------ #
    def _on_volume_slider(self, value: int) -> None:
        if value > 0:
            self._last_volume = value
            self.vol_btn.setText("🔊")
        else:
            self.vol_btn.setText("🔇")
        self.volume_changed.emit(value)

    def _on_toggle_mute(self) -> None:
        if self.volume_slider.value() > 0:
            self._last_volume = self.volume_slider.value()
            self.volume_slider.setValue(0)   # émet volume_changed(0)
        else:
            self.volume_slider.setValue(self._last_volume or 80)

    # ------------------------------------------------------------------ #
    #  Seek : on bloque les mises à jour pendant le drag pour éviter      #
    #  que la lecture "rattrape" le curseur.                              #
    # ------------------------------------------------------------------ #
    def _on_seek_start(self) -> None:
        self._seeking = True

    def _on_seek_move(self, value: int) -> None:
        if self._duration > 0:
            pos = value / 1000.0 * self._duration
            self.time_label.setText(f"{fmt_time(pos)} / {fmt_time(self._duration)}")

    def _on_seek_end(self) -> None:
        self._seeking = False
        if self._duration > 0:
            self.seek_requested.emit(self.progress.value() / 1000.0 * self._duration)

    # ------------------------------------------------------------------ #
    #  Mises à jour depuis le backend                                     #
    # ------------------------------------------------------------------ #
    def set_position(self, pos: float) -> None:
        self._position = pos
        if not self._seeking and self._duration > 0:
            self.progress.blockSignals(True)
            self.progress.setValue(int(pos / self._duration * 1000))
            self.progress.blockSignals(False)
        self._update_time_label()

    def set_duration(self, duration: float) -> None:
        self._duration = max(0.0, duration)
        self._update_time_label()

    def set_paused(self, paused: bool) -> None:
        self.play_btn.setText("▶" if paused else "⏸")

    def _update_time_label(self) -> None:
        self.time_label.setText(f"{fmt_time(self._position)} / {fmt_time(self._duration)}")
