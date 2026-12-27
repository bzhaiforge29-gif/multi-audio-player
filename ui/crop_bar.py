"""Barre de crop : ruban à vignettes, poignées « début » / « fin » et « Cut ».

Deux composants :

* :class:`CropTrack` — le ruban peint à la main : pellicule de vignettes, zone
  hors sélection assombrie, poignées déplaçables (cyan = début, violette = fin),
  tête de lecture. Souris : glisser une poignée pour régler in/out ; cliquer
  sur le ruban déplace la tête de lecture. Molette / ← → : ±1 image (×10 avec
  Maj). Toutes les positions sont alignées sur la grille des images par
  :class:`player.crop.CropSelection` -> précision à l'image près.
* :class:`CropBar` — la carte complète : chips de temps (in, out, durée en
  images), statut, barre de progression, boucle, bouton « Cut », bouton
  « Annuler ».

La barre ne découpe rien elle-même : elle émet ``cut_requested`` et affiche
l'état (``set_busy`` / ``set_progress`` / ``set_status``). ``MainWindow``
branche :class:`player.cut_jobs.CutManager` (découpe hors thread UI).
"""
from __future__ import annotations

import time

from PySide6.QtCore import (QObject, QPointF, QRectF, QRunnable, Qt, QThreadPool,
                            Signal)
from PySide6.QtGui import (QBrush, QColor, QFont, QImage, QLinearGradient,
                           QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from player.crop import (DEFAULT_FPS, CropSelection, format_span,
                         format_timecode, frame_duration, sanitize_fps,
                         snap_to_frame)
from player.cutter import CancelToken, CutCancelled
from player.thumbs import extract_thumbnails

TRACK_HEIGHT = 82
THUMB_HEIGHT = 56
HANDLE_WIDTH = 12.0
HANDLE_HIT = 12.0
SIDE_PAD = 11.0
STRIP_PAD_Y = 9.0
SEEK_THROTTLE_S = 0.05

_IDLE_HINT = ("Glisse les poignées du ruban pour régler la plage, puis « Cut ». "
              "I = début, O = fin, ⌫ = effacer.")


# --------------------------------------------------------------------------- #
#  Ruban (timeline)                                                            #
# --------------------------------------------------------------------------- #
class CropTrack(QWidget):
    """Ruban de sélection : vignettes, plage [in, out], poignées, tête de lecture."""

    handle_dragged = Signal(str, float)      # "in" | "out", position demandée (s)
    handle_released = Signal(str, float)     # "in" | "out", position relâchée (s)
    seek_requested = Signal(float)           # position visée (s)
    step_requested = Signal(int)             # nombre d'images (molette / flèches)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("cropTrack")
        self.setMinimumHeight(TRACK_HEIGHT)
        self.setMaximumHeight(TRACK_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip(
            "Glisse les poignées cyan (début) et violette (fin) · clic = déplacer "
            "la tête de lecture · molette / ← → = ±1 image (Maj = ×10)")

        self._selection: CropSelection | None = None
        self._strip: QPixmap | None = None
        self._position = 0.0
        self._drag: str | None = None
        self._hover: str | None = None
        self._last_seek_emit = 0.0

    # ------------------------------------------------------------------ #
    #  Modèle externe                                                    #
    # ------------------------------------------------------------------ #
    def set_selection(self, selection: CropSelection) -> None:
        self._selection = selection
        self.update()

    def set_strip(self, pixmap: QPixmap | None) -> None:
        self._strip = pixmap
        self.update()

    def set_position(self, pos: float) -> None:
        pos = float(pos)
        if abs(pos - self._position) > 1e-4:
            self._position = pos
            self.update()

    @property
    def position(self) -> float:
        return self._position

    def is_ready(self) -> bool:
        return self._selection is not None and self._selection.is_ready()

    def is_dragging(self) -> bool:
        return self._drag is not None

    # ------------------------------------------------------------------ #
    #  Géométrie                                                         #
    # ------------------------------------------------------------------ #
    def _x0(self) -> float:
        return SIDE_PAD

    def _x1(self) -> float:
        return float(max(SIDE_PAD + 2.0, self.width() - SIDE_PAD))

    def _span(self) -> float:
        return max(1.0, self._x1() - self._x0())

    def x_for_time(self, seconds: float) -> float:
        sel = self._selection
        if sel is None or sel.duration <= 0.0:
            return self._x0()
        frac = min(max(float(seconds) / sel.duration, 0.0), 1.0)
        return self._x0() + frac * self._span()

    def time_for_x(self, x: float) -> float:
        sel = self._selection
        if sel is None or sel.duration <= 0.0:
            return 0.0
        frac = min(max((float(x) - self._x0()) / self._span(), 0.0), 1.0)
        return frac * sel.duration

    def _hit_handle(self, x: float) -> str | None:
        sel = self._selection
        if sel is None or not sel.is_ready():
            return None
        xi = self.x_for_time(sel.in_s)
        xo = self.x_for_time(sel.out_s)
        di, do = abs(x - xi), abs(x - xo)
        if di <= HANDLE_HIT and di <= do:
            return "in"
        if do <= HANDLE_HIT:
            return "out"
        return None

    # ------------------------------------------------------------------ #
    #  Souris                                                            #
    # ------------------------------------------------------------------ #
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.is_ready():
            x = event.position().x()
            which = self._hit_handle(x)
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            if which is not None:
                self._drag = which
                self._hover = which
                self.setCursor(Qt.CursorShape.SizeHorCursor)
                self.update()
                return
            self._drag = "playhead"
            self._emit_seek(self.time_for_x(x), force=True)
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        x = event.position().x()
        if self._drag in ("in", "out"):
            self.handle_dragged.emit(self._drag, self.time_for_x(x))
            return
        if self._drag == "playhead":
            self._emit_seek(self.time_for_x(x))
            return
        which = self._hit_handle(x) if self.is_ready() else None
        if which != self._hover:
            self._hover = which
            self.setCursor(Qt.CursorShape.SizeHorCursor if which
                           else Qt.CursorShape.ArrowCursor)
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._drag in ("in", "out") and event.button() == Qt.MouseButton.LeftButton:
            which = self._drag
            self._drag = None
            self.setCursor(Qt.CursorShape.SizeHorCursor if self._hover
                           else Qt.CursorShape.ArrowCursor)
            self.handle_released.emit(which, self.time_for_x(event.position().x()))
            self.update()
            return
        if self._drag == "playhead" and event.button() == Qt.MouseButton.LeftButton:
            self._drag = None
            self._emit_seek(self.time_for_x(event.position().x()), force=True)
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._hover is not None and self._drag is None:
            self._hover = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.update()
        super().leaveEvent(event)

    def wheelEvent(self, event) -> None:  # noqa: N802
        if not self.is_ready():
            return
        delta = event.angleDelta().y()
        if delta == 0:
            return
        steps = 1 if delta > 0 else -1
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            steps *= 10
        self.step_requested.emit(steps)
        event.accept()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if self.is_ready():
            key = event.key()
            if key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
                steps = 1 if key == Qt.Key.Key_Right else -1
                if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    steps *= 10
                self.step_requested.emit(steps)
                return
            if key == Qt.Key.Key_Home:
                self.seek_requested.emit(0.0)
                return
            if key == Qt.Key.Key_End:
                self.seek_requested.emit(self._selection.duration)
                return
        super().keyPressEvent(event)

    def _emit_seek(self, seconds: float, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_seek_emit < SEEK_THROTTLE_S:
            return
        self._last_seek_emit = now
        self.seek_requested.emit(max(0.0, float(seconds)))

    # ------------------------------------------------------------------ #
    #  Peinture                                                          #
    # ------------------------------------------------------------------ #
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        w = float(self.width())
        h = float(self.height())
        radius = 14.0
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), radius, radius)
        painter.fillPath(clip, QColor(10, 9, 18, 235))
        painter.setClipPath(clip)

        body = QRectF(self._x0(), STRIP_PAD_Y, self._span(), h - 2.0 * STRIP_PAD_Y)
        sel = self._selection
        ready = sel is not None and sel.is_ready()

        # --- pellicule de vignettes (ou fond neutre) -------------------- #
        if ready and self._strip is not None and not self._strip.isNull():
            painter.drawPixmap(body, self._strip, QRectF(self._strip.rect()))
        else:
            painter.fillRect(body, QColor(255, 255, 255, 14))
            if not ready:
                painter.setPen(QColor(157, 151, 181))
                font = QFont(self.font())
                font.setPixelSize(12)
                painter.setFont(font)
                painter.drawText(body, Qt.AlignmentFlag.AlignCenter,
                                 "Charge une vidéo pour définir la plage à découper")
            else:
                painter.setPen(QPen(QColor(255, 255, 255, 40), 1.0,
                                    Qt.PenStyle.DashLine))
                painter.drawLine(QPointF(body.left(), body.center().y()),
                                 QPointF(body.right(), body.center().y()))

        if not ready:
            painter.setClipping(False)
            painter.end()
            return

        xi = self.x_for_time(sel.in_s)
        xo = self.x_for_time(sel.out_s)

        # --- hors sélection : assombri ---------------------------------- #
        shade = QColor(7, 6, 14, 170)
        if xi > self._x0():
            painter.fillRect(QRectF(self._x0(), body.top(), xi - self._x0(),
                                    body.height()), shade)
        if xo < self._x1():
            painter.fillRect(QRectF(xo, body.top(), self._x1() - xo,
                                    body.height()), shade)

        # --- plage sélectionnée : voile dégradé + liseré ---------------- #
        selected = QRectF(xi, body.top(), max(1.0, xo - xi), body.height())
        grad = QLinearGradient(xi, 0.0, max(xi + 1.0, xo), 0.0)
        grad.setColorAt(0.0, QColor(34, 211, 238, 36))
        grad.setColorAt(1.0, QColor(167, 139, 250, 36))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawRect(selected)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(34, 211, 238, 200), 1.5))
        painter.drawRect(selected.adjusted(0.75, 0.75, -0.75, -0.75))

        # --- tête de lecture -------------------------------------------- #
        xp = self.x_for_time(min(max(self._position, 0.0), sel.duration))
        painter.setPen(QPen(QColor(255, 255, 255, 45), 6.0))
        painter.drawLine(QPointF(xp, body.top()), QPointF(xp, body.bottom()))
        painter.setPen(QPen(QColor(255, 255, 255, 235), 2.0))
        painter.drawLine(QPointF(xp, body.top()), QPointF(xp, body.bottom()))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 240))
        painter.drawEllipse(QPointF(xp, body.top() + 4.0), 3.6, 3.6)

        # --- poignées (au-dessus de tout) ------------------------------- #
        self._paint_handle(painter, xi, QColor(34, 211, 238), "in", h)
        self._paint_handle(painter, xo, QColor(167, 139, 250), "out", h)

        painter.setClipping(False)
        painter.end()

    def _paint_handle(self, painter: QPainter, x: float, color: QColor,
                      which: str, height: float) -> None:
        active = self._drag == which or self._hover == which
        half = HANDLE_WIDTH / 2.0
        rect = QRectF(x - half, 4.0, HANDLE_WIDTH, height - 8.0)
        if active:
            glow = QColor(color)
            glow.setAlpha(80)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            painter.drawRoundedRect(rect.adjusted(-3.0, -1.0, 3.0, 1.0), 9.0, 9.0)
        fill = QColor(color)
        if active:
            fill = fill.lighter(118)
        painter.setPen(QPen(QColor(255, 255, 255, 215 if active else 150), 1.0))
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, 5.0, 5.0)
        # stries de préhension
        painter.setPen(QPen(QColor(255, 255, 255, 230), 1.4))
        cy = rect.center().y()
        for dy in (-5.0, 0.0, 5.0):
            painter.drawLine(QPointF(x - 1.6, cy + dy), QPointF(x + 1.6, cy + dy))

    # -- tests (accès à la géométrie) ------------------------------------ #
    def handle_x(self, which: str) -> float:
        """Abscisse (px) de la poignée « in » ou « out » — utile aux tests."""
        sel = self._selection
        if sel is None:
            return self._x0()
        return self.x_for_time(sel.in_s if which == "in" else sel.out_s)


# --------------------------------------------------------------------------- #
#  Extraction des vignettes (thread de fond)                                   #
# --------------------------------------------------------------------------- #
class _ThumbSignals(QObject):
    done = Signal(int, object)      # génération, list[ThumbFrame]
    failed = Signal(int, str)


class _ThumbRunnable(QRunnable):
    """Extrait les vignettes hors du thread UI ; ne touche à aucun widget."""

    def __init__(self, signals: _ThumbSignals, generation: int, path: str,
                 count: int, height: int, token: CancelToken) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._signals = signals
        self._generation = generation
        self._path = path
        self._count = count
        self._height = height
        self._token = token

    def run(self) -> None:  # noqa: D401 (méthode Qt)
        try:
            frames = extract_thumbnails(self._path, count=self._count,
                                        height=self._height, cancel=self._token)
        except CutCancelled:
            return
        except Exception as exc:  # jamais de traceback dans le pool Qt
            try:
                self._signals.failed.emit(self._generation, f"{exc}")
            except RuntimeError:
                pass
            return
        try:
            self._signals.done.emit(self._generation, frames)
        except RuntimeError:
            pass  # le widget a été détruit entre-temps


# --------------------------------------------------------------------------- #
#  Carte « Crop »                                                              #
# --------------------------------------------------------------------------- #
class CropBar(QWidget):
    """Carte de sélection : chips de temps, ruban, boucle, Cut, annulation."""

    selection_changed = Signal(float, float)   # in, out (s)
    seek_requested = Signal(float)             # position visée (s)
    step_requested = Signal(int)               # ±n images
    cut_requested = Signal()
    cancel_requested = Signal()
    loop_toggled = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("cropBar")

        self.selection = CropSelection(0.0, DEFAULT_FPS)
        self._path = ""
        self._duration = 0.0
        self._fps = DEFAULT_FPS
        self._position = 0.0
        self._generation = 0
        self._thumb_token: CancelToken | None = None
        self._thumbs_pending = False
        self._busy = False

        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._signals = _ThumbSignals(self)
        self._signals.done.connect(self._on_thumbs_done)
        self._signals.failed.connect(self._on_thumbs_failed)

        self._build_ui()
        self._update_chips()
        self._refresh_enabled()

    # ------------------------------------------------------------------ #
    #  Construction                                                      #
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        self.title = QLabel("✂  Crop")
        self.title.setObjectName("cropTitle")

        self.in_chip = QLabel()
        self.in_chip.setObjectName("chipIn")
        self.in_chip.setToolTip("Point de début de la sélection")
        self.out_chip = QLabel()
        self.out_chip.setObjectName("chipOut")
        self.out_chip.setToolTip("Point de fin de la sélection")
        self.span_chip = QLabel()
        self.span_chip.setObjectName("chipSpan")
        self.span_chip.setToolTip("Durée de la sélection")

        self.reset_btn = QPushButton("↺")
        self.reset_btn.setObjectName("ghostBtn")
        self.reset_btn.setFixedSize(32, 28)
        self.reset_btn.setToolTip("Effacer la sélection — revenir à la vidéo entière (⌫)")

        self.loop_btn = QPushButton("🔁")
        self.loop_btn.setObjectName("ghostBtn")
        self.loop_btn.setCheckable(True)
        self.loop_btn.setFixedSize(38, 28)
        self.loop_btn.setToolTip("Boucler la lecture sur la sélection (L)")

        self.cut_btn = QPushButton("✂  Cut")
        self.cut_btn.setObjectName("cutBtn")
        self.cut_btn.setToolTip("Exporter la plage [In, Out] en clip MP4 (Ctrl+Entrée)")

        self.cancel_btn = QPushButton("Annuler")
        self.cancel_btn.setObjectName("cancelBtn")
        self.cancel_btn.setToolTip("Annuler la découpe en cours")
        self.cancel_btn.setVisible(False)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)
        header.addWidget(self.title)
        header.addWidget(self.in_chip)
        header.addWidget(self.out_chip)
        header.addWidget(self.span_chip)
        header.addStretch(1)
        header.addWidget(self.reset_btn)
        header.addWidget(self.loop_btn)
        header.addWidget(self.cut_btn)
        header.addWidget(self.cancel_btn)

        self.track = CropTrack()
        self.track.set_selection(self.selection)

        self.status = QLabel(_IDLE_HINT)
        self.status.setObjectName("cropStatus")
        self.status.setProperty("kind", "info")
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status.setMinimumWidth(60)

        self.progress = QProgressBar()
        self.progress.setObjectName("cutProgress")
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.setFixedWidth(160)
        self.progress.setVisible(False)

        footer = QHBoxLayout()
        footer.setContentsMargins(2, 0, 2, 0)
        footer.setSpacing(8)
        footer.addWidget(self.status, 1)
        footer.addWidget(self.progress)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 9, 12, 9)
        root.setSpacing(6)
        root.addLayout(header)
        root.addWidget(self.track)
        root.addLayout(footer)

        # --- signaux internes ------------------------------------------- #
        self.track.handle_dragged.connect(self._on_handle_dragged)
        self.track.handle_released.connect(self._on_handle_released)
        self.track.seek_requested.connect(self._on_track_seek)
        self.track.step_requested.connect(self.step_requested)
        self.loop_btn.toggled.connect(self._on_loop_toggled)
        self.cut_btn.clicked.connect(self._on_cut_clicked)
        self.cancel_btn.clicked.connect(self.cancel_requested)
        self.reset_btn.clicked.connect(self.reset_selection)

    # ------------------------------------------------------------------ #
    #  API publique                                                      #
    # ------------------------------------------------------------------ #
    @property
    def loop_enabled(self) -> bool:
        return self.loop_btn.isChecked()

    @property
    def busy(self) -> bool:
        return self._busy

    def set_loop(self, enabled: bool) -> None:
        self.loop_btn.setChecked(bool(enabled))

    def toggle_loop(self) -> None:
        self.loop_btn.toggle()

    def set_media(self, path: str, duration: float, fps: float = DEFAULT_FPS) -> None:
        """Nouvelle vidéo : sélection = plage entière, vignettes en fond."""
        self._cancel_thumbs()
        self._generation += 1
        self._path = path or ""
        self._duration = max(0.0, float(duration))
        self._fps = sanitize_fps(fps)
        self.selection.reset(self._duration, self._fps)
        self._position = 0.0
        self.track.set_position(0.0)
        self.track.set_strip(None)
        self._thumbs_pending = False
        self._emit_selection()
        if self.selection.is_ready():
            self.set_status("Extraction des vignettes…")
            self._request_thumbs()
        else:
            self.set_status("Durée inconnue : la sélection sera disponible dès la lecture.")
        self._refresh_enabled()

    def clear_media(self) -> None:
        self._cancel_thumbs()
        self._generation += 1
        self._path = ""
        self._duration = 0.0
        self._position = 0.0
        self.selection.reset(0.0, self._fps)
        self.track.set_position(0.0)
        self.track.set_strip(None)
        self._emit_selection()
        self.set_status(_IDLE_HINT)
        self._refresh_enabled()

    def set_position(self, pos: float) -> None:
        self._position = max(0.0, float(pos))
        self.track.set_position(self._position)

    def set_in_at_playhead(self) -> None:
        if not self.selection.is_ready():
            return
        value = self.selection.set_in(self._position)
        self._emit_selection()
        self.seek_requested.emit(value)
        self.set_status(
            f"Début défini à {format_timecode(value)} — image {self.selection.frame_of_in()}")

    def set_out_at_playhead(self) -> None:
        if not self.selection.is_ready():
            return
        value = self.selection.set_out(self._position)
        self._emit_selection()
        preview = max(self.selection.in_s,
                      snap_to_frame(value - frame_duration(self.selection.fps),
                                    self.selection.fps))
        self.seek_requested.emit(preview)
        self.set_status(
            f"Fin définie à {format_timecode(value)} — image {self.selection.frame_of_out()}")

    def reset_selection(self) -> None:
        if not self.selection.is_ready():
            return
        self.selection.reset(self._duration, self._fps)
        self._emit_selection()
        self.set_status("Sélection réinitialisée : vidéo entière.")

    def set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self.cancel_btn.setVisible(self._busy)
        self.progress.setVisible(self._busy)
        if self._busy:
            self.progress.setValue(0)
        self._refresh_enabled()

    def set_progress(self, fraction: float) -> None:
        self.progress.setValue(int(max(0.0, min(1.0, float(fraction))) * 1000))

    def set_status(self, text: str, kind: str = "info") -> None:
        text = text or ""
        self.status.setText(text)
        self.status.setToolTip(text)
        if self.status.property("kind") != kind:
            self.status.setProperty("kind", kind)
            style = self.status.style()
            if style is not None:
                style.unpolish(self.status)
                style.polish(self.status)

    def shutdown(self) -> None:
        """Arrête l'extraction de vignettes (fermeture de l'application)."""
        self._cancel_thumbs()
        self._pool.waitForDone(2000)

    # ------------------------------------------------------------------ #
    #  Vignettes                                                         #
    # ------------------------------------------------------------------ #
    def _cancel_thumbs(self) -> None:
        if self._thumb_token is not None:
            self._thumb_token.cancel()
            self._thumb_token = None

    def _request_thumbs(self) -> None:
        if not self._path or self._duration <= 0.0:
            return
        token = CancelToken()
        self._thumb_token = token
        self._thumbs_pending = True
        count = max(6, min(16, int(max(self.width(), 240) / 90)))
        self._pool.start(_ThumbRunnable(self._signals, self._generation, self._path,
                                        count, THUMB_HEIGHT, token))

    def _on_thumbs_done(self, generation: int, frames: object) -> None:
        if generation != self._generation:
            return  # résultat d'une vidéo précédente
        self._thumbs_pending = False
        strip = self._build_strip(frames or [])
        self.track.set_strip(strip)
        if self.status.text() == "Extraction des vignettes…":
            self.set_status(_IDLE_HINT if strip is not None else
                            "Vignettes indisponibles — le ruban reste utilisable.")

    def _on_thumbs_failed(self, generation: int, message: str) -> None:
        if generation != self._generation:
            return
        self._thumbs_pending = False
        self.track.set_strip(None)
        if self.status.text() == "Extraction des vignettes…":
            self.set_status("Vignettes indisponibles — le ruban reste utilisable.", "info")

    @staticmethod
    def _build_strip(frames: list) -> QPixmap | None:
        pixmaps: list[QPixmap] = []
        for frame in frames:
            width = int(getattr(frame, "width", 0))
            height = int(getattr(frame, "height", 0))
            rgb = getattr(frame, "rgb", b"")
            if width <= 0 or height <= 0 or not rgb:
                continue
            image = QImage(rgb, width, height, int(frame.stride),
                           QImage.Format.Format_RGB888).copy()
            pixmaps.append(QPixmap.fromImage(image))
        if not pixmaps:
            return None
        total_w = sum(p.width() for p in pixmaps)
        height = max(p.height() for p in pixmaps)
        if total_w <= 0 or height <= 0:
            return None
        strip = QPixmap(total_w, height)
        strip.fill(QColor(0, 0, 0, 0))
        painter = QPainter(strip)
        x = 0
        for pixmap in pixmaps:
            painter.drawPixmap(x, (height - pixmap.height()) // 2, pixmap)
            x += pixmap.width()
        painter.end()
        return strip

    # ------------------------------------------------------------------ #
    #  Poignées / ruban                                                  #
    # ------------------------------------------------------------------ #
    def _on_handle_dragged(self, which: str, seconds: float) -> None:
        if not self.selection.is_ready():
            return
        if which == "in":
            self.selection.set_in(seconds)
        else:
            self.selection.set_out(seconds)
        self._emit_selection()
        value = self.selection.in_s if which == "in" else self.selection.out_s
        label = "Début" if which == "in" else "Fin"
        self.set_status(f"{label} : {format_timecode(value)} · "
                        f"{format_span(self.selection.length)} "
                        f"({self.selection.frames} img)")

    def _on_handle_released(self, which: str, seconds: float) -> None:
        if not self.selection.is_ready():
            return
        if which == "in":
            value = self.selection.set_in(seconds)
        else:
            value = self.selection.set_out(seconds)
        self._emit_selection()
        sel = self.selection
        if which == "in":
            preview = sel.in_s
        else:
            preview = max(sel.in_s, snap_to_frame(sel.out_s - frame_duration(sel.fps), sel.fps))
        self._position = preview
        self.track.set_position(preview)
        self.seek_requested.emit(preview)

    def _on_track_seek(self, seconds: float) -> None:
        if not self.selection.is_ready():
            return
        clamped = self.selection.clamp_position(seconds)
        self._position = clamped
        self.track.set_position(clamped)
        self.seek_requested.emit(clamped)

    def _on_loop_toggled(self, enabled: bool) -> None:
        self.loop_toggled.emit(bool(enabled))

    def _on_cut_clicked(self) -> None:
        if self.cut_btn.isEnabled():
            self.cut_requested.emit()

    # ------------------------------------------------------------------ #
    #  Affichage                                                         #
    # ------------------------------------------------------------------ #
    def _emit_selection(self) -> None:
        self._update_chips()
        self.track.update()
        self.selection_changed.emit(self.selection.in_s, self.selection.out_s)

    def _update_chips(self) -> None:
        sel = self.selection
        if not sel.is_ready():
            self.in_chip.setText("In  –")
            self.out_chip.setText("Out  –")
            self.span_chip.setText("Sélection  –")
            self.span_chip.setToolTip("Durée de la sélection")
            return
        self.in_chip.setText(f"In  {format_timecode(sel.in_s)}")
        self.out_chip.setText(f"Out  {format_timecode(sel.out_s)}")
        self.span_chip.setText(f"{format_span(sel.length)} · {sel.frames} img")
        self.span_chip.setToolTip(
            f"Durée : {format_span(sel.length)} · {sel.frames} images à {sel.fps:g} i/s "
            f"(images {sel.frame_of_in()} → {sel.frame_of_out()})")

    def _refresh_enabled(self) -> None:
        ready = self.selection.is_ready()
        self.cut_btn.setEnabled(ready and not self._busy)
        self.reset_btn.setEnabled(ready and not self._busy)
        self.loop_btn.setEnabled(ready)
