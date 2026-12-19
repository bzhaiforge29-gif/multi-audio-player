from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget


class VideoWidget(QWidget):
    """Zone de rendu vidéo : mpv se branche sur sa fenêtre native (winId)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(480, 270)
        self.setAttribute(Qt.WA_NativeWindow, True)
        self.setAttribute(Qt.WA_DontCreateNativeAncestors, True)
        self.setStyleSheet("background-color: black;")
