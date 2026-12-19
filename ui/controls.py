"""Barre de contrôles : lecture/pause, stop, seek, temps, volume global, plein écran."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSlider, QWidget


def format_time(seconds: float) -> str:
    seconds = max(0, int(seconds))
    m, s = divmod(seconds, 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


class ControlsBar(QWidget):
    play_pause_clicked = Signal()
    stop_clicked = Signal()
    seek_requested = Signal(float)   # position absolue (s)
    volume_changed = Signal(int)     # 0-100
    fullscreen_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._duration = 0.0

        self.play_btn = QPushButton("▶")
        self.play_btn.setFixedWidth(44)
        self.stop_btn = QPushButton("■")
        self.stop_btn.setFixedWidth(44)
        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setObjectName("timeLabel")

        self.seek_slider = QSlider(Qt.Horizontal)
        self.seek_slider.setRange(0, 1000)

        self.volume_slider = QSlider(Qt.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(80)
        self.volume_slider.setFixedWidth(110)

        self.fs_btn = QPushButton("⛶")
        self.fs_btn.setFixedWidth(44)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.addWidget(self.play_btn)
        layout.addWidget(self.stop_btn)
        layout.addWidget(self.time_label)
        layout.addWidget(self.seek_slider, 1)
        layout.addWidget(QLabel("🔊"))
        layout.addWidget(self.volume_slider)
        layout.addWidget(self.fs_btn)

        self.play_btn.clicked.connect(self.play_pause_clicked)
        self.stop_btn.clicked.connect(self.stop_clicked)
        self.fs_btn.clicked.connect(self.fullscreen_clicked)
        self.volume_slider.valueChanged.connect(self.volume_changed)
        # On ne cherche que quand l'utilisateur relâche le slider
        self.seek_slider.sliderReleased.connect(self._on_seek_released)

    def _on_seek_released(self) -> None:
        if self._duration > 0:
            self.seek_requested.emit(self._duration * self.seek_slider.value() / 1000.0)

    def set_duration(self, duration: float) -> None:
        self._duration = duration
        self._refresh_time()

    def set_position(self, position: float) -> None:
        if not self.seek_slider.isSliderDown() and self._duration > 0:
            self.seek_slider.setValue(int(1000 * position / self._duration))
        self._refresh_time(position)

    def _refresh_time(self, position: float | None = None) -> None:
        if position is None:
            try:
                position = self._duration * self.seek_slider.value() / 1000.0
            except Exception:
                position = 0.0
        self.time_label.setText(f"{format_time(position)} / {format_time(self._duration)}")

    def set_paused(self, paused: bool) -> None:
        self.play_btn.setText("▶" if paused else "⏸")
