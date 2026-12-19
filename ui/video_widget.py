"""Zone vidéo noire avec indice de drop en état vide + double-clic plein écran."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget


class VideoWidget(QWidget):
    double_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("videoArea")
        self.setStyleSheet(
            "#videoArea { background-color: #000; border-radius: 14px; }"
        )
        self.setMinimumSize(320, 180)

        self.overlay = QLabel("🎬  Dépose un fichier vidéo ici", self)
        self.overlay.setObjectName("dropHint")
        self.overlay.setAlignment(Qt.AlignCenter)
        self.overlay.setAttribute(Qt.WA_TransparentForMouseEvents)
        layout = QVBoxLayout(self)
        layout.addWidget(self.overlay)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 (Qt)
        self.double_clicked.emit()
        super().mouseDoubleClickEvent(event)
