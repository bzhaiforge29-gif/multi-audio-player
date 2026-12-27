"""Panneau des pistes audio : une carte de verre par piste.

Chaque carte = case à cocher (nom/langue/codec) + rangée volume :
icône, slider, pourcentage, boutons M (mute) et S (solo).
En-tête avec compteur et raccourcis « Tout » / « Aucun ».

Les cartes et le panneau sont des :class:`ui.glass.GlassSurface` : fond
translucide, bordure 1 px claire, coins arrondis, ombre douce. La carte active
passe en bordure cyan, la carte muette en bordure pointillée.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSlider, QVBoxLayout, QWidget)

from player.tracks import AudioTrack
from ui.glass import (GLASS_CARD, GLASS_CARD_ACTIVE, GLASS_CARD_MUTED,
                      GLASS_PANEL, GlassSurface)


class AudioTrackCard(GlassSurface):
    """Une carte = une piste audio."""

    changed = Signal()

    def __init__(self, track: AudioTrack, parent: QWidget | None = None) -> None:
        super().__init__(parent, palette=GLASS_CARD)
        self.setObjectName("trackCard")
        self.track = track

        # --- rangée 1 : activation + identité de la piste ---
        self.check = QCheckBox(track.label)
        self.check.setObjectName("trackCheck")
        self.check.setChecked(track.enabled)
        self.check.setToolTip("Inclure cette piste dans le mix")

        # --- rangée 2 : volume individuel + mute + solo ---
        self.vol_icon = QLabel("🔊")
        self.vol_icon.setObjectName("volIcon")

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setValue(track.volume)
        self.slider.setToolTip("Volume individuel de la piste")

        self.pct = QLabel(f"{track.volume}%")
        self.pct.setObjectName("volPct")
        self.pct.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.mute_btn = QPushButton("M")
        self.mute_btn.setObjectName("miniBtn")
        self.mute_btn.setCheckable(True)
        self.mute_btn.setChecked(track.muted)
        self.mute_btn.setToolTip("Mute (volume 0, le slider garde sa valeur)")

        self.solo_btn = QPushButton("S")
        self.solo_btn.setObjectName("miniBtn")
        self.solo_btn.setCheckable(True)
        self.solo_btn.setChecked(track.solo)
        self.solo_btn.setToolTip("Solo : ne mixer que cette piste")

        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(8)
        row2.addWidget(self.vol_icon)
        row2.addWidget(self.slider, 1)
        row2.addWidget(self.pct)
        row2.addWidget(self.mute_btn)
        row2.addWidget(self.solo_btn)

        layout = QVBoxLayout(self)
        self.fit_layout(layout, base=(12, 10, 12, 10))
        layout.setSpacing(8)
        layout.addWidget(self.check)
        layout.addLayout(row2)

        self.check.toggled.connect(self._on_check)
        self.slider.valueChanged.connect(self._on_slider)
        self.mute_btn.toggled.connect(self._on_mute)
        self.solo_btn.toggled.connect(self._on_solo)
        self._refresh_style()

    # ------------------------------------------------------------------ #
    def _on_check(self, on: bool) -> None:
        self.track.enabled = on
        self._refresh_style()
        self.changed.emit()

    def _on_slider(self, v: int) -> None:
        self.track.volume = v
        self.pct.setText(f"{v}%")
        self._refresh_style()
        self.changed.emit()

    def _on_mute(self, on: bool) -> None:
        self.track.muted = on
        self.vol_icon.setText("🔇" if on else "🔊")
        self._refresh_style()
        self.changed.emit()

    def _on_solo(self, on: bool) -> None:
        self.track.solo = on
        self.changed.emit()

    def _refresh_style(self) -> None:
        """Reflète l'état (active / muette) dans la bordure de la carte."""
        active = self.track.enabled and not self.track.muted and self.track.volume > 0
        self.setProperty("active", "true" if active else "false")
        self.setProperty("muted", "true" if self.track.muted else "false")
        if self.track.muted:
            self.set_palette(GLASS_CARD_MUTED)
        elif active:
            self.set_palette(GLASS_CARD_ACTIVE)
        else:
            self.set_palette(GLASS_CARD)

    def set_interactive(self, on: bool) -> None:
        self.check.setEnabled(on)
        self.slider.setEnabled(on)


class AudioPanel(GlassSurface):
    """Liste scrollable des pistes + en-tête Tout / Aucun."""

    tracks_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, palette=GLASS_PANEL)
        self.setObjectName("audioPanel")
        self._rows: list[AudioTrackCard] = []

        # --- en-tête ---
        self.title = QLabel("Pistes audio")
        self.title.setObjectName("panelTitle")
        self.count = QLabel("")
        self.count.setObjectName("panelCount")
        self.all_btn = QPushButton("Tout")
        self.all_btn.setObjectName("ghostBtn")
        self.all_btn.setToolTip("Cocher toutes les pistes")
        self.none_btn = QPushButton("Aucun")
        self.none_btn.setObjectName("ghostBtn")
        self.none_btn.setToolTip("Décocher toutes les pistes")

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        header.addWidget(self.title)
        header.addWidget(self.count, 1)
        header.addWidget(self.all_btn)
        header.addWidget(self.none_btn)

        # --- liste ---
        self._inner = QWidget()
        self._layout = QVBoxLayout(self._inner)
        self._layout.setAlignment(Qt.AlignTop)
        self._layout.setSpacing(8)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setWidget(self._inner)

        outer = QVBoxLayout(self)
        self.fit_layout(outer, base=(10, 10, 10, 10))
        outer.setSpacing(10)
        outer.addLayout(header)
        outer.addWidget(scroll, 1)

        self.all_btn.clicked.connect(lambda: self._set_all(True))
        self.none_btn.clicked.connect(lambda: self._set_all(False))

    # ------------------------------------------------------------------ #
    def set_tracks(self, tracks: list[AudioTrack]) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._rows = []
        if not tracks:
            empty = QLabel("🎧  Aucune piste audio détectée.")
            empty.setObjectName("emptyLabel")
            self._layout.addWidget(empty)
            self.count.setText("")
            return
        for t in tracks:
            t.enabled = True  # chaque nouveau fichier démarre avec toutes les pistes mixées
            row = AudioTrackCard(t)
            row.changed.connect(self._on_row_changed)
            self._layout.addWidget(row)
            self._rows.append(row)
        self.count.setText(f"{len(tracks)} piste(s)")
        self._refresh_solo_state()

    def _set_all(self, on: bool) -> None:
        for r in self._rows:
            r.check.setChecked(on)   # toggled -> changed -> mix recalé (debounced)

    def _on_row_changed(self) -> None:
        self._refresh_solo_state()
        self.tracks_changed.emit()

    def _refresh_solo_state(self) -> None:
        any_solo = any(r.track.solo for r in self._rows)
        for r in self._rows:
            r.set_interactive(r.track.solo or not any_solo)
