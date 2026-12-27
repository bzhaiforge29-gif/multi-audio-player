"""Modèle de sélection de plage « in / out » pour la barre de crop.

Aucune dépendance Qt ni mpv : ce module est du pur Python, testable seul.
Il porte les invariants de la sélection :

- ``0 <= in < out <= duration`` (toujours au moins une image d'écart) ;
- positions alignées sur la grille des images (``k / fps``) dès que ``fps``
  est connu -> précision « à l'image près » ;
- décisions de lecture : continuer, revenir à ``in``, boucler ou s'arrêter
  à ``out`` (voir :class:`PlaybackAction`).
"""
from __future__ import annotations

import math
from enum import Enum

DEFAULT_FPS = 25.0
MIN_FPS = 1.0
MAX_FPS = 240.0

# Tolérance (s) pour comparer deux positions : bien plus petite qu'une image
# (>= 1/240 s) mais assez large pour absorber les arrondis flottants.
_EPS = 1e-4
# Marge (s) avant d'estimer qu'une position a atteint « out » pendant la lecture.
_END_TOL = 2e-3


class PlaybackAction(Enum):
    """Ce que le contrôleur de lecture doit faire à la position courante."""

    CONTINUE = "continue"     # dans la sélection : rien à faire
    SEEK_IN = "seek_in"       # avant la sélection : revenir à in
    LOOP = "loop"             # dépassé out avec boucle : repartir à in
    STOP = "stop"             # dépassé out sans boucle : se figer sur out


def sanitize_fps(fps: float | None) -> float:
    """Ramène une valeur de fps quelconque dans une plage exploitable."""
    try:
        value = float(fps)
    except (TypeError, ValueError):
        return DEFAULT_FPS
    if not math.isfinite(value) or value < MIN_FPS or value > MAX_FPS:
        return DEFAULT_FPS
    return value


def frame_duration(fps: float) -> float:
    """Durée d'une image (s)."""
    return 1.0 / sanitize_fps(fps)


def snap_to_frame(seconds: float, fps: float) -> float:
    """Arrondit ``seconds`` à l'image la plus proche (multiple de 1/fps)."""
    f = sanitize_fps(fps)
    return max(0.0, round(float(seconds) * f) / f)


def frame_index(seconds: float, fps: float) -> int:
    """Numéro d'image (entier) correspondant à ``seconds``."""
    return int(round(max(0.0, float(seconds)) * sanitize_fps(fps)))


def format_timecode(seconds: float, *, millis: bool = True) -> str:
    """``MM:SS.mmm`` (ou ``H:MM:SS.mmm`` au-delà d'une heure)."""
    total_ms = int(round(max(0.0, float(seconds)) * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    if millis:
        if hours:
            return f"{hours}:{minutes:02d}:{secs:02d}.{ms:03d}"
        return f"{minutes:02d}:{secs:02d}.{ms:03d}"
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_file_stamp(seconds: float) -> str:
    """Horodatage compact utilisable dans un nom de fichier (``0001.240``)."""
    total_ms = int(round(max(0.0, float(seconds)) * 1000))
    minutes, rem = divmod(total_ms, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{minutes:02d}m{secs:02d}s{ms:03d}"


def format_span(seconds: float) -> str:
    """Durée lisible avec millisecondes, ex. ``2.500 s``."""
    return f"{max(0.0, float(seconds)):.3f} s"


class CropSelection:
    """Plage [in, out] bornée par ``duration`` et alignée sur les images.

    Le modèle est volontairement permissif aux extrêmes : régler ``in``
    au-delà de ``out`` ne lève pas d'erreur, la valeur est simplement collée
    à la dernière image valide (``out - 1 image``). Idem pour ``out``.
    """

    def __init__(self, duration: float = 0.0, fps: float = DEFAULT_FPS) -> None:
        self.fps: float = sanitize_fps(fps)
        self.duration: float = max(0.0, float(duration))
        self.in_s: float = 0.0
        self.out_s: float = self.duration
        self._clamp_full()

    # ------------------------------------------------------------------ #
    #  Invariants                                                         #
    # ------------------------------------------------------------------ #
    def is_ready(self) -> bool:
        """Vrai dès qu'une durée > 0 est connue (au moins une image)."""
        return self.duration > 0.0

    def _gap(self) -> float:
        """Écart minimal entre in et out : une image (ou la durée entière)."""
        return min(1.0 / self.fps, self.duration) if self.duration > 0 else 0.0

    def _clamp_full(self) -> None:
        """Ramène in/out dans [0, duration] et garantit in < out."""
        if self.duration <= 0.0:
            self.in_s = self.out_s = 0.0
            return
        gap = self._gap()
        self.in_s = min(max(0.0, self.in_s), max(0.0, self.duration - gap))
        self.out_s = min(max(self.out_s, self.in_s + gap), self.duration)

    # ------------------------------------------------------------------ #
    #  Lecture seule                                                      #
    # ------------------------------------------------------------------ #
    @property
    def length(self) -> float:
        """Durée de la sélection (s)."""
        return max(0.0, self.out_s - self.in_s)

    @property
    def frames(self) -> int:
        """Nombre d'images couvertes par la sélection."""
        return int(round(self.length * self.fps))

    def is_full(self) -> bool:
        """Vrai si la sélection couvre toute la vidéo."""
        return self.is_ready() and self.in_s <= _EPS and self.duration - self.out_s <= max(_EPS, self._gap() + _EPS)

    def frame_of_in(self) -> int:
        return frame_index(self.in_s, self.fps)

    def frame_of_out(self) -> int:
        return frame_index(self.out_s, self.fps)

    # ------------------------------------------------------------------ #
    #  Mutations                                                          #
    # ------------------------------------------------------------------ #
    def reset(self, duration: float, fps: float | None = None) -> None:
        """Nouvelle vidéo : sélection = plage complète [0, duration]."""
        if fps is not None:
            self.fps = sanitize_fps(fps)
        self.duration = max(0.0, float(duration))
        self.in_s = 0.0
        self.out_s = self.duration
        self._clamp_full()

    def set_fps(self, fps: float) -> None:
        """Change la cadence en réalignant in/out sur la nouvelle grille."""
        self.fps = sanitize_fps(fps)
        if self.duration > 0.0:
            self.set_range(self.in_s, self.out_s)

    def _snap(self, seconds: float) -> float:
        value = snap_to_frame(seconds, self.fps)
        return min(max(0.0, value), self.duration)

    def latest_in(self) -> float:
        """Plus grande valeur de ``in`` laissant au moins une image avant out."""
        if not self.is_ready():
            return 0.0
        # in <= out - 1 image, aligné sur la grille des images
        last_frame = math.floor((self.out_s - 1.0 / self.fps) * self.fps + 1e-6)
        return max(0.0, last_frame / self.fps)

    def earliest_out(self) -> float:
        """Plus petite valeur de ``out`` laissant au moins une image après in."""
        if not self.is_ready():
            return 0.0
        # out >= in + 1 image, aligné sur la grille des images
        first_frame = math.ceil((self.in_s + 1.0 / self.fps) * self.fps - 1e-6)
        return min(self.duration, first_frame / self.fps)

    def set_in(self, seconds: float) -> float:
        """Règle le début ; renvoie la valeur réellement appliquée."""
        if not self.is_ready():
            self.in_s = 0.0
            return self.in_s
        value = self._snap(seconds)
        limit = self.latest_in()
        self.in_s = max(0.0, min(value, limit))
        return self.in_s

    def set_out(self, seconds: float) -> float:
        """Règle la fin ; renvoie la valeur réellement appliquée."""
        if not self.is_ready():
            self.out_s = 0.0
            return self.out_s
        value = self._snap(seconds)
        floor = self.earliest_out()
        self.out_s = min(max(value, floor), self.duration)
        return self.out_s

    def set_range(self, in_s: float, out_s: float) -> None:
        """Applique les deux bornes en respectant in < out."""
        if not self.is_ready():
            return
        self.in_s = 0.0
        self.out_s = self.duration
        self.set_out(out_s)
        self.set_in(in_s)

    def nudge_in(self, frames: int) -> float:
        return self.set_in(self.in_s + frames / self.fps)

    def nudge_out(self, frames: int) -> float:
        return self.set_out(self.out_s + frames / self.fps)

    # ------------------------------------------------------------------ #
    #  Aide au lecteur                                                    #
    # ------------------------------------------------------------------ #
    def playback_action(self, pos: float, loop: bool = False) -> PlaybackAction:
        """Décide quoi faire quand la lecture atteint ``pos``."""
        if not self.is_ready():
            return PlaybackAction.CONTINUE
        pos = float(pos)
        if pos < self.in_s - _EPS:
            return PlaybackAction.SEEK_IN
        if pos >= self.out_s - _END_TOL:
            return PlaybackAction.LOOP if loop else PlaybackAction.STOP
        return PlaybackAction.CONTINUE

    def clamp_position(self, pos: float) -> float:
        """Ramène une position dans la plage de la sélection."""
        if not self.is_ready():
            return 0.0
        return min(max(float(pos), self.in_s), self.out_s)

    def step_position(self, pos: float, frames: int) -> float:
        """Position après un pas de ``frames`` images (négatif = arrière)."""
        if not self.is_ready():
            return 0.0
        return min(max(0.0, snap_to_frame(pos, self.fps) + frames / self.fps), self.duration)

    def __repr__(self) -> str:  # pragma: no cover - confort de debug
        return (f"CropSelection(in={self.in_s:.3f}, out={self.out_s:.3f}, "
                f"duration={self.duration:.3f}, fps={self.fps:g})")
