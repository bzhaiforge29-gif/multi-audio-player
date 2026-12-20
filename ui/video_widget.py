"""Zone vidéo : cadre noir arrondi, état vide « carte de drop » centrée,
halo cyan pendant un drag & drop, double-clic = plein écran."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget


class VideoWidget(QWidget):
    double_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("videoArea")
        self.setMinimumSize(320, 180)

        # Carte centrale affichée tant qu'aucune vidéo n'est chargée.
        self.overlay = QWidget(self)
        self.overlay.setObjectName("dropCard")
        self.overlay.setAttribute(Qt.WA_TransparentForMouseEvents)

        icon = QLabel("🎬", self.overlay)
        icon.setObjectName("dropIcon")
        icon.setAlignment(Qt.AlignCenter)

        title = QLabel("Dépose une vidéo ici", self.overlay)
        title.setObjectName("dropTitle")
        title.setAlignment(Qt.AlignCenter)

        sub = QLabel("ou Fichier → Ouvrir… (O)", self.overlay)
        sub.setObjectName("dropSub")
        sub.setAlignment(Qt.AlignCenter)

        overlay_layout = QVBoxLayout(self.overlay)
        overlay_layout.setContentsMargins(36, 28, 36, 28)
        overlay_layout.setSpacing(6)
        overlay_layout.addWidget(icon)
        overlay_layout.addWidget(title)
        overlay_layout.addWidget(sub)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.overlay, 0, Qt.AlignCenter)

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt)
        # La carte de drop reste centrée et compacte quelle que soit la taille.
        self.overlay.setFixedSize(min(420, self.width() - 60), min(190, self.height() - 60))
        super().resizeEvent(event)

    def set_drag_active(self, on: bool) -> None:
        """Halo cyan sur la zone vidéo pendant un drag & drop."""
        self.setProperty("drag", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 (Qt)
        self.double_clicked.emit()
        super().mouseDoubleClickEvent(event)
