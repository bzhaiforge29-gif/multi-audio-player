"""Glassmorphisme : surfaces de verre peintes + flou léger temps réel.

Deux briques complémentaires, toutes deux sans shader ni calcul par image
vidéo :

* :func:`paint_glass` / :class:`GlassSurface` — le panneau lui-même : fond
  translucide (alpha 0.15-0.25), bordure 1 px claire, coins arrondis, ombre
  douce peinte.
* :func:`frosted_image` — l'équivalent d'un ``backdrop-filter: blur()`` léger :
  l'image source est réduite à 1/16, floutée en C++ (``QGraphicsBlurEffect``)
  puis remise à l'échelle. Le coût porte sur 1/256 des pixels.

:class:`VideoFrost` alimente ce flou avec la vraie trame vidéo (bande située
juste au-dessus du panneau, capturée à basse fréquence par
``QScreen.grabWindow``) ; :class:`AuroraBackdrop` fournit le même service pour
le fond dégradé de la fenêtre. Le tout est piloté par :class:`GlassController`.
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass, replace

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (QBrush, QColor, QImage, QLinearGradient, QPainter,
                           QPainterPath, QPixmap, QRadialGradient)
from PySide6.QtWidgets import (QApplication, QGraphicsBlurEffect, QGraphicsPixmapItem,
                               QGraphicsScene, QWidget)

from ui.backdrop import (BackdropMode, BackdropResult, glass_enabled,
                         install_window_backdrop, preferred_mode)

#: Fréquence du flou vidéo (Hz). 6 Hz suffit : le verre reste « vivant » et le
#: coût mesuré reste sous 1 % de CPU (voir GLASSMORPHISM.md).
FROST_FPS = 6
#: Opacité du voile flou : garde de la transparence (la vidéo réelle dessous
#: reste perceptible) tout en rendant le flou lisible.
FROST_OPACITY = 0.82


# --------------------------------------------------------------------------- #
#  Palette de verre
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class GlassPalette:
    """Paramètres d'une surface de verre (valeurs par défaut = DA demandée)."""

    name: str = "panel"
    fill_alpha: float = 0.22        # fond translucide : 0.15 - 0.25
    sheen_alpha: float = 0.07       # reflet blanc en haut de la surface
    border_alpha: float = 0.30      # bordure 1 px claire
    border_width: float = 1.0
    border_rgb: tuple[int, int, int] = (255, 255, 255)
    border_style: str = "solid"     # "solid" | "dashed"
    radius: float = 20.0
    shadow_alpha: float = 0.32
    shadow_spread: int = 10         # épaisseur de l'ombre peinte (px)
    shadow_offset_y: float = 5.0
    tint: tuple[int, int, int] = (14, 12, 24)

    def validate(self) -> "GlassPalette":
        """Vérifie les bornes de la DA (alpha 0.15-0.25, bordure 1 px)."""
        if not (0.15 <= self.fill_alpha <= 0.25):
            raise ValueError(f"fill_alpha {self.fill_alpha} hors de 0.15-0.25")
        if not (0.0 <= self.border_alpha <= 1.0):
            raise ValueError(f"border_alpha {self.border_alpha} hors de 0-1")
        if self.radius <= 0:
            raise ValueError("radius doit être > 0")
        if self.border_width != 1.0:
            raise ValueError("la bordure doit faire 1 px")
        if self.border_style not in ("solid", "dashed"):
            raise ValueError(f"border_style inconnu : {self.border_style}")
        return self


#: Barre de contrôle flottante, posée sur la vidéo (un peu plus dense).
GLASS_OVERLAY = GlassPalette(name="overlay", fill_alpha=0.24, border_alpha=0.30, radius=22.0)
#: Panneau posé sur le fond de la fenêtre (dock, cartes).
GLASS_PANEL = GlassPalette(name="panel", fill_alpha=0.18, border_alpha=0.26, radius=18.0)
#: Carte de piste / carte de dépôt.
GLASS_CARD = GlassPalette(name="card", fill_alpha=0.16, border_alpha=0.22, radius=14.0,
                          shadow_alpha=0.20, shadow_spread=6, shadow_offset_y=3.0)
#: Carte de piste active (bordure cyan) et carte muette (bordure en pointillés).
GLASS_CARD_ACTIVE = replace(GLASS_CARD, name="card-active", fill_alpha=0.18,
                            border_alpha=0.55, border_rgb=(34, 211, 238))
GLASS_CARD_MUTED = replace(GLASS_CARD, name="card-muted", border_alpha=0.12, border_style="dashed")
#: Carte d'état vide « dépose une vidéo ici ».
GLASS_DROP = replace(GLASS_CARD, name="drop", fill_alpha=0.20, border_alpha=0.45,
                     border_style="dashed", radius=18.0)

for _p in (GLASS_OVERLAY, GLASS_PANEL, GLASS_CARD, GLASS_CARD_ACTIVE, GLASS_CARD_MUTED, GLASS_DROP):
    _p.validate()

GLASS_PALETTES = {p.name: p for p in (GLASS_OVERLAY, GLASS_PANEL, GLASS_CARD,
                                      GLASS_CARD_ACTIVE, GLASS_CARD_MUTED, GLASS_DROP)}


# --------------------------------------------------------------------------- #
#  Peinture du verre
# --------------------------------------------------------------------------- #
def glass_path(rect: QRectF, radius: float) -> QPainterPath:
    path = QPainterPath()
    r = min(radius, rect.width() / 2.0, rect.height() / 2.0)
    path.addRoundedRect(rect, r, r)
    return path


def paint_soft_shadow(painter: QPainter, rect: QRectF, palette: GlassPalette) -> None:
    """Ombre douce : anneaux arrondis d'alpha décroissant sous la surface."""
    spread = int(palette.shadow_spread)
    if spread <= 0 or palette.shadow_alpha <= 0:
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    base = rect.translated(0.0, palette.shadow_offset_y)
    for i in range(spread, 0, -1):
        t = i / spread
        alpha = palette.shadow_alpha * (1.0 - t) ** 2 * 0.55
        if alpha <= 0.002:
            continue
        r = base.adjusted(-i, -i, i, i)
        painter.fillPath(glass_path(r, palette.radius + i),
                         QColor(0, 0, 0, int(alpha * 255)))
    painter.restore()


def paint_glass(painter: QPainter, rect: QRectF, palette: GlassPalette,
                frost: QImage | None = None) -> None:
    """Peint une surface de verre : fond translucide + bordure 1 px claire.

    ``frost`` (optionnel) est l'image de fond déjà floutée : elle est découpée
    par les coins arrondis puis recouverte de la teinte de verre.
    """
    if rect.width() <= 1 or rect.height() <= 1:
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    path = glass_path(rect.adjusted(0.5, 0.5, -0.5, -0.5), palette.radius)

    if frost is not None and not frost.isNull():
        painter.save()
        painter.setClipPath(path)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        # Le flou n'est pas un aplat : la vidéo réelle reste visible par
        # transparence sous le voile dépoli (véritable effet « verre »).
        painter.setOpacity(FROST_OPACITY)
        painter.drawImage(rect, frost)
        painter.restore()

    r, g, b = palette.tint
    fill = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    fill.setColorAt(0.0, QColor(r, g, b, int(round((palette.fill_alpha + palette.sheen_alpha) * 255))))
    fill.setColorAt(0.45, QColor(r, g, b, int(round(palette.fill_alpha * 255))))
    fill.setColorAt(1.0, QColor(r, g, b, int(round(palette.fill_alpha * 255))))
    painter.fillPath(path, QBrush(fill))

    pen = painter.pen()
    pen.setColor(QColor(*palette.border_rgb, int(round(palette.border_alpha * 255))))
    pen.setWidthF(palette.border_width)
    if palette.border_style == "dashed":
        pen.setStyle(Qt.PenStyle.DashLine)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(path)
    painter.restore()


# --------------------------------------------------------------------------- #
#  Flou léger (« backdrop-filter: blur() »)
# --------------------------------------------------------------------------- #
def blur_image(image: QImage, radius: float) -> QImage:
    """Flou gaussien d'une petite image via ``QGraphicsBlurEffect`` (C++)."""
    if image.isNull() or radius <= 0:
        return image
    pad = int(radius * 2) + 1
    padded = QImage(image.width() + 2 * pad, image.height() + 2 * pad,
                    QImage.Format.Format_ARGB32_Premultiplied)
    padded.fill(QColor(0, 0, 0, 0))
    p = QPainter(padded)
    p.drawImage(pad, pad, image)
    p.end()

    scene = QGraphicsScene()
    item = QGraphicsPixmapItem(QPixmap.fromImage(padded))
    effect = QGraphicsBlurEffect()
    effect.setBlurRadius(radius)
    effect.setBlurHints(QGraphicsBlurEffect.BlurHint.QualityHint)
    item.setGraphicsEffect(effect)
    scene.addItem(item)

    out = QImage(padded.size(), QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(QColor(0, 0, 0, 0))
    painter = QPainter(out)
    scene.render(painter, QRectF(out.rect()), QRectF(padded.rect()))
    painter.end()
    scene.clear()
    return out.copy(pad, pad, image.width(), image.height())


def frosted_image(source: QImage, *, scale: int = 16, radius: float = 2.5) -> QImage:
    """Version « verre dépoli » de ``source`` (même taille).

    Réduction à 1/``scale`` → flou → remise à l'échelle lisse : le coût porte
    sur ~1/256 des pixels, d'où un impact CPU négligeable.
    """
    if source.isNull() or source.width() < 1 or source.height() < 1:
        return QImage()
    sw = max(1, source.width() // max(1, scale))
    sh = max(1, source.height() // max(1, scale))
    small = source.scaled(sw, sh, Qt.AspectRatioMode.IgnoreAspectRatio,
                          Qt.TransformationMode.SmoothTransformation)
    blurred = blur_image(small.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied), radius)
    return blurred.scaled(source.width(), source.height(),
                          Qt.AspectRatioMode.IgnoreAspectRatio,
                          Qt.TransformationMode.SmoothTransformation)


# --------------------------------------------------------------------------- #
#  Fond « aurore » de la fenêtre
# --------------------------------------------------------------------------- #
_AURORA_ORBS = (
    (0.16, 0.08, 0.62, (139, 92, 246), 0.22),   # violet
    (0.86, 0.22, 0.55, (34, 211, 238), 0.14),   # cyan
    (0.55, 1.02, 0.60, (99, 102, 241), 0.16),   # indigo
)


def paint_aurora(painter: QPainter, rect: QRectF) -> None:
    """Fond de fenêtre : base sombre + orbes colorés + bokeh discret.

    Le bokeh donne de la structure : sans détail haute fréquence, un dégradé
    lisse ne laisserait voir aucun flou.
    """
    w, h = rect.width(), rect.height()
    if w <= 0 or h <= 0:
        return
    painter.save()
    base = QLinearGradient(rect.topLeft(), rect.bottomRight())
    base.setColorAt(0.0, QColor(12, 10, 20))
    base.setColorAt(0.55, QColor(16, 13, 29))
    base.setColorAt(1.0, QColor(10, 18, 32))
    painter.fillRect(rect, QBrush(base))

    painter.setPen(Qt.PenStyle.NoPen)
    span = max(w, h)
    for cx, cy, rad, rgb, alpha in _AURORA_ORBS:
        grad = QRadialGradient(QPointF(rect.x() + w * cx, rect.y() + h * cy), span * rad)
        c0 = QColor(*rgb)
        c0.setAlphaF(alpha)
        c1 = QColor(*rgb)
        c1.setAlphaF(0.0)
        grad.setColorAt(0.0, c0)
        grad.setColorAt(1.0, c1)
        painter.fillRect(rect, QBrush(grad))

    rng = random.Random(1337)
    for _ in range(44):
        x = rect.x() + rng.random() * w
        y = rect.y() + rng.random() * h
        r = 6.0 + rng.random() * 26.0
        dot = QColor(255, 255, 255) if rng.random() < 0.75 else QColor(167, 139, 250)
        dot.setAlphaF(0.02 + rng.random() * 0.05)
        painter.setBrush(dot)
        painter.drawEllipse(QPointF(x, y), r, r)
    painter.restore()


def aurora_image(size: QSize) -> QImage:
    """Rend le fond aurore dans une QImage (cache du flou statique)."""
    img = QImage(max(1, size.width()), max(1, size.height()),
                 QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(12, 10, 20))
    p = QPainter(img)
    paint_aurora(p, QRectF(0, 0, img.width(), img.height()))
    p.end()
    return img


class AuroraBackdrop(QObject):
    """Fournit le fond aurore et sa version floutée (recalculée au resize).

    Le fond est peint une seule fois par taille dans une QImage : un repaint
    de la fenêtre (curseur, label temps, survol) ne recalcule aucun dégradé.
    """

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self._window = window
        self._size = QSize()
        self._frosted: QImage | None = None
        self._base: QImage | None = None
        self._base_size = QSize()
        self.builds = 0
        self.base_builds = 0

    def base_image(self) -> QImage:
        """Fond aurore opaque en cache (coût nul au repaint)."""
        size = self._window.size()
        if self._base is None or size != self._base_size:
            self._base = aurora_image(size)
            self._base_size = QSize(size)
            self.base_builds += 1
        return self._base

    def paint(self, painter: QPainter, rect: QRectF) -> None:
        img = self.base_image()
        painter.drawImage(QRectF(0, 0, img.width(), img.height()), img)

    def invalidate(self) -> None:
        self._size = QSize()
        self._frosted = None

    def frosted(self) -> QImage | None:
        size = self._window.size()
        if size.width() <= 0 or size.height() <= 0:
            return None
        if self._frosted is None or size != self._size:
            self._frosted = frosted_image(self.base_image(), scale=16, radius=3.0)
            self._size = QSize(size)
            self.builds += 1
        return self._frosted

    def frost_for(self, rect_window: QRect) -> QImage | None:
        """Découpe le fond flouté au rectangle du panneau (coords fenêtre)."""
        img = self.frosted()
        if img is None:
            return None
        r = rect_window.intersected(QRect(0, 0, img.width(), img.height()))
        if r.isEmpty():
            return None
        return img.copy(r)


# --------------------------------------------------------------------------- #
#  Flou vidéo temps réel derrière un panneau
# --------------------------------------------------------------------------- #
class VideoFrost(QObject):
    """Flou « arrière-plan » alimenté par la trame vidéo, à basse fréquence.

    À chaque tick (``fps`` Hz) on capture la bande de vidéo située juste
    au-dessus du panneau, on la réduit, on la floute et on la remet à
    l'échelle. Le panneau la peint sous sa teinte de verre.
    """

    def __init__(self, panel: QWidget, anchor: QWidget, *, fps: int = FROST_FPS,
                 parent: QObject | None = None) -> None:
        super().__init__(parent if parent is not None else panel)
        self.panel = panel
        self.anchor = anchor
        self.fps = max(1, int(fps))
        self._timer = QTimer(self)
        self._timer.setInterval(max(1, 1000 // self.fps))
        self._timer.timeout.connect(self.refresh)
        self._image: QImage | None = None
        self._active = False
        self.captures = 0
        self.hits = 0
        self.total_ms = 0.0
        self.last_ms = 0.0

    # -- pilotage ---------------------------------------------------------- #
    def set_active(self, on: bool) -> None:
        """Active/désactive la capture.

        À la pause, on garde la dernière image floutée (le verre reste dépoli
        sur une video arrêtée) et on coupe juste le timer : zéro capture.
        """
        self._active = bool(on)
        if self._active:
            if not self._timer.isActive():
                self._timer.start()
            self.refresh()
        elif self._timer.isActive():
            self._timer.stop()

    def clear(self) -> None:
        """Oublie l'image floutée (nouveau fichier / panneau caché)."""
        self._image = None
        self.panel.set_frost_image(None)

    def stop(self) -> None:
        self.set_active(False)
        self.clear()

    def image(self) -> QImage | None:
        return self._image

    # -- géométrie --------------------------------------------------------- #
    def panel_window_rect(self) -> QRect:
        """Rect de la surface de verre (hors marge d'ombre) en coords fenêtre."""
        getter = getattr(self.panel, "glass_window_rect", None)
        if getter is not None:
            return getter()
        win = self.panel.window()
        return QRect(self.panel.mapTo(win, QPoint(0, 0)), self.panel.size())

    def capture_band(self) -> QRect | None:
        """Bande vidéo (coordonnées écran) à échantillonner, ou ``None``."""
        win = self.panel.window()
        if not self.panel.isVisible() or not win.isVisible():
            return None
        panel_rect = self.panel_window_rect()
        if panel_rect.width() < 8 or panel_rect.height() < 4:
            return None
        anchor_tl = self.anchor.mapTo(win, QPoint(0, 0))
        anchor_rect = QRect(anchor_tl, self.anchor.size())
        h = panel_rect.height()
        band = QRect(panel_rect.x(), panel_rect.top() - h - 4, panel_rect.width(), h)
        if not band.intersects(anchor_rect):
            band = QRect(panel_rect.x(), panel_rect.bottom() + 4, panel_rect.width(), h)
        band = band.intersected(anchor_rect)
        if band.width() < 8 or band.height() < 4:
            return None
        return QRect(win.mapToGlobal(band.topLeft()), band.size())

    # -- capture ----------------------------------------------------------- #
    def refresh(self) -> bool:
        t0 = time.perf_counter()
        band = self.capture_band()
        if band is None:
            self._image = None
            return False
        screen = QApplication.screenAt(band.center()) or QApplication.primaryScreen()
        if screen is None:
            return False
        sg = screen.geometry()
        local = QRect(band)
        local.translate(-sg.x(), -sg.y())
        local = local.intersected(QRect(0, 0, sg.width(), sg.height()))
        if local.width() < 8 or local.height() < 4:
            return False
        pix = screen.grabWindow(0, local.x(), local.y(), local.width(), local.height())
        self.captures += 1
        if pix is None or pix.isNull():
            self._image = None
            self.last_ms = (time.perf_counter() - t0) * 1000.0
            return False
        frosted = frosted_image(pix.toImage(), scale=12, radius=2.0)
        if frosted.isNull():
            self._image = None
            return False
        self._image = frosted
        self.hits += 1
        self.last_ms = (time.perf_counter() - t0) * 1000.0
        self.total_ms += self.last_ms
        self.panel.set_frost_image(frosted)
        return True


# --------------------------------------------------------------------------- #
#  Widget « surface de verre »
# --------------------------------------------------------------------------- #
class GlassSurface(QWidget):
    """Widget dont le fond est une surface de verre peinte par QPainter.

    Les sous-classes créent leur layout puis appellent :meth:`fit_layout` pour
    réserver la marge de l'ombre peinte.
    """

    def __init__(self, parent: QWidget | None = None, *,
                 palette: GlassPalette = GLASS_PANEL, shadow: bool = True) -> None:
        super().__init__(parent)
        self._palette = palette.validate()
        self._shadow = shadow
        self._frost: QImage | None = None
        self._glass_on = glass_enabled()
        self._cache = None                 # QPixmap : panneau déjà peint
        self._cache_meta: tuple | None = None
        self._cache_frost: QImage | None = None
        self.cache_builds = 0
        # WA_TranslucentBackground n'a de sens que pour une fenêtre de premier
        # niveau. Sur un widget enfant (barre de contrôle posée sur la surface
        # vidéo native mpv), il forcerait une fenêtre native à fond
        # translucide — non compositée de façon fiable sous mpv/--wid. Un
        # enfant non natif est de toute façon peint par-dessus le fond déjà
        # peint de son parent : le verre translucide y fonctionne nativement.
        if parent is None:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)

    # -- API --------------------------------------------------------------- #
    def palette(self) -> GlassPalette:
        return self._palette

    def set_palette(self, palette: GlassPalette) -> None:
        self._palette = palette.validate()
        self.update()

    def shadow_margins(self) -> tuple[int, int, int, int]:
        if not self._shadow:
            return (0, 0, 0, 0)
        pad = int(self._palette.shadow_spread)
        off = int(round(self._palette.shadow_offset_y))
        return (pad, pad, pad, pad + off)

    def fit_layout(self, layout, base: tuple[int, int, int, int] = (0, 0, 0, 0)) -> None:
        """Ajoute la marge d'ombre aux marges de contenu de ``layout``."""
        m = self.shadow_margins()
        layout.setContentsMargins(base[0] + m[0], base[1] + m[1],
                                  base[2] + m[2], base[3] + m[3])

    def glass_rect(self) -> QRectF:
        m = self.shadow_margins()
        return QRectF(self.rect()).adjusted(m[0], m[1], -m[2], -m[3])

    def set_frost_image(self, image: QImage | None) -> None:
        """Image de fond floutée (ou ``None`` : simple voile translucide)."""
        self._frost = image
        self.update()

    def frost_image(self) -> QImage | None:
        return self._frost

    def window_rect(self) -> QRect:
        """Rectangle du widget dans les coordonnées de sa fenêtre."""
        win = self.window()
        if win is None:
            return self.rect()
        return QRect(self.mapTo(win, QPoint(0, 0)), self.size())

    def glass_window_rect(self) -> QRect:
        """Rectangle de la surface de verre (hors marge d'ombre) en coords fenêtre."""
        win = self.window()
        if win is None:
            return self.rect()
        m = self.shadow_margins()
        r = self.rect().adjusted(m[0], m[1], -m[2], -m[3])
        return QRect(self.mapTo(win, r.topLeft()), r.size())

    # -- peinture ---------------------------------------------------------- #
    def _paint_into(self, painter: QPainter) -> None:
        rect = self.glass_rect()
        if not self._glass_on:
            # Repli opaque (MULTIAUDIO_GLASS=0) : aucun flou, aucune transparence.
            r, g, b = self._palette.tint
            painter.fillPath(glass_path(rect, self._palette.radius),
                             QColor(min(255, r + 14), min(255, g + 14), min(255, b + 22)))
            return
        if self._shadow:
            paint_soft_shadow(painter, rect, self._palette)
        paint_glass(painter, rect, self._palette, frost=self._frost)

    def _cached(self):
        """Pixmap du panneau peint, reconstruit seulement si son entrée change.

        Les repaints fréquents (label temps, slider, survol) ne recalculent ni
        l'ombre (10 anneaux) ni la bordure ni la composition du flou.
        """
        meta = (self.width(), self.height(), round(self.devicePixelRatioF(), 3),
                self._palette, self._shadow, self._glass_on)
        if (self._cache is not None and self._cache_meta == meta
                and self._cache_frost is self._frost):
            return self._cache
        w, h = max(1, self.width()), max(1, self.height())
        dpr = self.devicePixelRatioF()
        pm = QPixmap(int(round(w * dpr)), int(round(h * dpr)))
        pm.setDevicePixelRatio(dpr)
        pm.fill(QColor(0, 0, 0, 0))
        p = QPainter(pm)
        self._paint_into(p)
        p.end()
        self._cache, self._cache_meta, self._cache_frost = pm, meta, self._frost
        self.cache_builds += 1
        return pm

    def invalidate_cache(self) -> None:
        self._cache = None
        self._cache_meta = None
        self._cache_frost = None

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt)
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._cached())
        painter.end()


# --------------------------------------------------------------------------- #
#  Contrôleur : assemble backdrop + flou temps réel
# --------------------------------------------------------------------------- #
class GlassController(QObject):
    """Pilote l'effet de verre de la fenêtre principale.

    * décide du backdrop (DWM natif si possible, sinon verre applicatif) ;
    * branche le flou d'aurore sur les panneaux posés sur le fond ;
    * branche le flou vidéo sur les panneaux posés sur la vidéo.
    """

    def __init__(self, window: QWidget, *, over_video: list[QWidget] | None = None,
                 over_chrome: list[QWidget] | None = None,
                 video_anchor: QWidget | None = None, fps: int = FROST_FPS) -> None:
        super().__init__(window)
        self.window = window
        self.over_video = list(over_video or [])
        self.over_chrome = list(over_chrome or [])
        self.video_anchor = video_anchor
        self.fps = fps
        self.aurora = AuroraBackdrop(window)
        self.result: BackdropResult | None = None
        self.mode: BackdropMode = (
            BackdropMode.IN_APP_GLASS if glass_enabled() and preferred_mode() is not BackdropMode.DISABLED
            else BackdropMode.DISABLED)
        self._videos: list[VideoFrost] = []
        self._playing = False
        self._installed = False
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(120)
        self._debounce.timeout.connect(self.refresh_chrome)

    # -- installation ------------------------------------------------------ #
    def install(self) -> BackdropResult:
        prefer = preferred_mode()
        self.result = install_window_backdrop(
            self.window, has_native_child=self.video_anchor is not None,
            prefer=prefer, enabled=glass_enabled() and prefer is not BackdropMode.DISABLED)
        self.mode = self.result.mode
        if self.mode is BackdropMode.DISABLED:
            # Repli opaque : aucun timer, aucun flou, aucun panneau branché.
            for vf in self._videos:
                vf.stop()
            self._installed = True
            self.window.update()
            return self.result
        self._installed = True
        if self.mode is BackdropMode.IN_APP_GLASS:
            for panel in self.over_chrome:
                panel.installEventFilter(self)
            self.refresh_chrome()
            if self.video_anchor is not None and not self._videos:
                for panel in self.over_video:
                    self._videos.append(VideoFrost(panel, self.video_anchor, fps=self.fps))
            for vf in self._videos:
                vf.set_active(self._playing)
        self.window.update()
        return self.result

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 (Qt)
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Move):
            self.schedule_chrome_refresh()
        return False

    def reapply(self) -> BackdropResult:
        """À rappeler quand le handle natif change (plein écran, re-show)."""
        return self.install()

    # -- flou d'aurore ----------------------------------------------------- #
    def refresh_chrome(self) -> None:
        if self.mode is not BackdropMode.IN_APP_GLASS:
            return
        for panel in self.over_chrome:
            setter = getattr(panel, "set_frost_image", None)
            if setter is None or panel.window() is not self.window:
                continue
            getter = getattr(panel, "glass_window_rect", None)
            rect = getter() if getter is not None else panel.window_rect()
            setter(self.aurora.frost_for(rect))
            panel.update()

    def schedule_chrome_refresh(self) -> None:
        """Recalcule le flou d'aurore après un resize (débouncé 120 ms)."""
        if self.mode is BackdropMode.IN_APP_GLASS and not self._debounce.isActive():
            self._debounce.start()

    # -- lecture ----------------------------------------------------------- #
    def set_playing(self, playing: bool) -> None:
        self._playing = bool(playing)
        for vf in self._videos:
            vf.set_active(self._playing)

    def video_frosts(self) -> list[VideoFrost]:
        return list(self._videos)

    def native_active(self) -> bool:
        return self.mode is not BackdropMode.IN_APP_GLASS and bool(self.result and self.result.applied)

    def shutdown(self) -> None:
        for vf in self._videos:
            vf.stop()
