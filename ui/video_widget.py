"""Zone vidéo : cadre noir arrondi, état vide « carte de verre » centrée,
halo cyan pendant un drag & drop, double-clic = plein écran."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from ui.glass import GLASS_DROP, GlassSurface


class DropCard(GlassSurface):
    """Carte « dépose une vidéo ici » : surface de verre, bordure pointillée."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, palette=GLASS_DROP)
        self.setObjectName("dropCard")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


class VideoWidget(QWidget):
    double_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("videoArea")
        self.setMinimumSize(320, 180)

        # Carte centrale affichée tant qu'aucune vidéo n'est chargée.
        self.overlay = DropCard(self)

        icon = QLabel("🎬", self.overlay)
        icon.setObjectName("dropIcon")
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)

        title = QLabel("Dépose une vidéo ici", self.overlay)
        title.setObjectName("dropTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        sub = QLabel("ou Fichier → Ouvrir… (O)", self.overlay)
        sub.setObjectName("dropSub")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)

        overlay_layout = QVBoxLayout(self.overlay)
        self.overlay.fit_layout(overlay_layout, base=(36, 28, 36, 28))
        overlay_layout.setSpacing(6)
        overlay_layout.addWidget(icon)
        overlay_layout.addWidget(title)
        overlay_layout.addWidget(sub)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.overlay, 0, Qt.AlignmentFlag.AlignCenter)

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt)
        # La carte de drop reste centrée et compacte quelle que soit la taille.
        m = self.overlay.shadow_margins()
        pad_w = m[0] + m[2]
        pad_h = m[1] + m[3]
        self.overlay.setFixedSize(
            min(420, max(160, self.width() - 60 - pad_w)) + pad_w,
            min(190, max(90, self.height() - 60 - pad_h)) + pad_h,
        )
        super().resizeEvent(event)

    def set_drag_active(self, on: bool) -> None:
        """Halo cyan sur la zone vidéo pendant un drag & drop."""
        self.setProperty("drag", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 (Qt)
        self.double_clicked.emit()
        super().mouseDoubleClickEvent(event)
