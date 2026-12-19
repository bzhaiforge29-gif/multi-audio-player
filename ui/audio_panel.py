"""Panneau des pistes audio : checkbox + slider de volume + Mute + Solo par piste."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSlider, QVBoxLayout, QWidget)

from player.tracks import AudioTrack


class AudioTrackRow(QWidget):
    """Une ligne = une piste audio."""
    changed = Signal()   # émis à chaque modification (checkbox, slider, mute, solo)

    def __init__(self, track: AudioTrack, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.track = track

        self.check = QCheckBox(track.label)
        self.check.setChecked(track.enabled)
        self.check.setToolTip("Inclure cette piste dans le mix")

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setValue(track.volume)
        self.slider.setFixedWidth(110)

        self.mute_btn = QPushButton("M")
        self.mute_btn.setCheckable(True)
        self.mute_btn.setChecked(track.muted)
        self.mute_btn.setFixedWidth(34)
        self.mute_btn.setToolTip("Mute (volume 0, le slider garde sa valeur)")

        self.solo_btn = QPushButton("S")
        self.solo_btn.setCheckable(True)
        self.solo_btn.setChecked(track.solo)
        self.solo_btn.setFixedWidth(34)
        self.solo_btn.setToolTip("Solo : ne mixer que cette piste")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 2, 6, 2)
        layout.addWidget(self.check, 1)
        layout.addWidget(QLabel("Vol"))
        layout.addWidget(self.slider)
        layout.addWidget(self.mute_btn)
        layout.addWidget(self.solo_btn)

        self.check.toggled.connect(self._on_check)
        self.slider.valueChanged.connect(self._on_slider)
        self.mute_btn.toggled.connect(self._on_mute)
        self.solo_btn.toggled.connect(self._on_solo)

    def _on_check(self, on: bool) -> None:
        self.track.enabled = on
        self.changed.emit()

    def _on_slider(self, v: int) -> None:
        self.track.volume = v
        self.changed.emit()

    def _on_mute(self, on: bool) -> None:
        self.track.muted = on
        self.changed.emit()

    def _on_solo(self, on: bool) -> None:
        self.track.solo = on
        self.changed.emit()

    def set_interactive(self, on: bool) -> None:
        """Un solo actif désactive les contrôles des autres pistes."""
        self.check.setEnabled(on)
        self.slider.setEnabled(on)


class AudioPanel(QWidget):
    """Liste scrollable des pistes audio."""
    tracks_changed = Signal()   # -> le mixer doit reconstruire le graphe (debouncé)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rows: list[AudioTrackRow] = []
        self._inner = QWidget()
        self._layout = QVBoxLayout(self._inner)
        self._layout.setAlignment(Qt.AlignTop)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setWidget(self._inner)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    def set_tracks(self, tracks: list[AudioTrack]) -> None:
        # Vide l'ancien contenu
        while self._layout.count():
            item = self._layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._rows = []
        if not tracks:
            self._layout.addWidget(QLabel("Aucune piste audio détectée."))
            return
        for t in tracks:
            # Chaque nouveau fichier commence avec toutes ses pistes incluses.
            t.enabled = True
            row = AudioTrackRow(t)
            row.changed.connect(self._on_row_changed)
            self._layout.addWidget(row)
            self._rows.append(row)
        self._refresh_solo_state()

    def _on_row_changed(self) -> None:
        self._refresh_solo_state()
        self.tracks_changed.emit()

    def _refresh_solo_state(self) -> None:
        any_solo = any(r.track.solo for r in self._rows)
        for r in self._rows:
            r.set_interactive(r.track.solo or not any_solo)
