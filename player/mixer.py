"""Mixage multi-pistes via lavfi-complex + amix, reconstruit à la volée.

Schéma du graphe construit (exemple 2 pistes cochées et non muettes) :
    [aid1]volume=1.0[a1];[aid3]volume=0.8[a2];
    [a1][a2]amix=inputs=2:duration=longest[ao]

Le filtre est calculé dans une fonction pure pour être testable sans Qt ni mpv.
Le rebuild interactif est « debouncé » (150 ms) pour éviter de reconstruire
le graphe à chaque pixel pendant le déplacement d'un slider.
"""
from __future__ import annotations

# Keep the pure filter builder importable in a minimal/headless Python environment.
try:
    from PySide6.QtCore import QObject, QTimer, Signal
except ImportError:  # pragma: no cover - only used by the standalone filter tests
    class QObject:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

    class QTimer:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

    class _Signal:
        def connect(self, *_args, **_kwargs) -> None:
            pass

        def emit(self, *_args, **_kwargs) -> None:
            pass

    def Signal(*_args, **_kwargs):
        return _Signal()

from .tracks import AudioTrack


def build_lavfi_filter(tracks: list[AudioTrack], video_id: int | None = None) -> str:
    """Build an amix graph from selected, non-muted tracks (independent of Qt/mpv)."""
    any_solo = any(t.solo for t in tracks)
    active = [
        t for t in tracks
        if t.enabled and not t.muted and (t.solo or not any_solo)
    ]
    if not active:
        return ""

    parts: list[str] = []
    if video_id is not None:
        parts.append(f"[vid{video_id}]null[vo]")

    # Each selected aid gets its own volume stage; labels and amix input count
    # are built from the same active list so muting/unchecking rebuilds cleanly.
    for index, track in enumerate(active, start=1):
        parts.append(f"[aid{track.id}]volume={track.effective_volume:.1f}[a{index}]")

    if len(active) == 1:
        # Route a single selected aid straight to ao; amix is only needed for layers.
        parts.append("[a1]anull[ao]")
    else:
        inputs = "".join(f"[a{index}]" for index in range(1, len(active) + 1))
        parts.append(f"{inputs}amix=inputs={len(active)}:duration=longest[ao]")
    return ";".join(parts)


class AudioMixer(QObject):
    mix_applied = Signal(int)   # nombre de pistes réellement mixées

    def __init__(self, backend, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.backend = backend
        self.tracks: list[AudioTrack] = []
        self._vid: int | None = None
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(150)   # ms
        self._debounce.timeout.connect(self._apply_now)

    # ------------------------------------------------------------------ #
    def set_tracks(self, raw_tracks: list[dict]) -> None:
        """Nouveau fichier : on reconstruit la liste des pistes.

        ⚠️ On n'applique PAS le graphe ici : c'est la fenêtre qui met d'abord
        à jour le panneau (pour que les pistes soient toujours visibles), puis
        appelle apply() elle-même.
        """
        self.tracks = [
            AudioTrack(
                id=int(t["id"]),
                lang=t.get("lang") or "",
                title=t.get("title") or "",
                codec=t.get("codec") or "",
            )
            for t in raw_tracks
        ]
        self._vid = self.backend.current_video_id()

    def schedule_apply(self) -> None:
        """Appelé à chaque interaction (checkbox/slider/bouton) : debouncé."""
        self._debounce.start()

    def apply(self) -> None:
        self._debounce.stop()
        self._apply_now()

    def active_tracks(self) -> list[AudioTrack]:
        """Pistes cochées et non muettes (solo limite encore la sélection)."""
        any_solo = any(t.solo for t in self.tracks)
        return [
            t for t in self.tracks
            if t.enabled and not t.muted and (t.solo or not any_solo)
        ]

    # ------------------------------------------------------------------ #
    #  Construction du graphe lavfi-complex (partie critique)             #
    # ------------------------------------------------------------------ #
    def build_filter(self) -> str:
        return build_lavfi_filter(self.tracks, self._vid)

    def _apply_now(self) -> None:
        graph = self.build_filter()
        if graph:
            self.backend.set_lavfi_complex(graph)
        elif not self.tracks:
            # Aucun flux audio connu : retire notre filtre, mpv choisit son aid par défaut.
            self.backend.reset_audio()
        else:
            # Il y a des pistes mais aucune active (désactivées/muettes) : silence explicite.
            self.backend.clear_audio()
        self.mix_applied.emit(len(self.active_tracks()))
