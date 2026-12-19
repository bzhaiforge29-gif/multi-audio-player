"""Mixage multi-pistes via lavfi-complex + amix, reconstruit à la volée.

Schéma du graphe construit (exemple 2 pistes cochées, vidéo id=1) :
    [vid1]null[vo];
    [aid1]volume=0.800[a0];[aid3]volume=1.000[a1];
    [a0][a1]amix=inputs=2:duration=longest:normalize=0[ao]

Points clés :
- normalize=0 : amix ne divise pas le volume par le nombre d'entrées
  (les volumes individuels restent fidèles aux sliders).
- duration=longest : le mix dure tant que la piste la plus longue joue.
- 1 piste cochée  -> pas d'amix : [aidN]volume=X[ao] directement.
- 0 piste cochée  -> graphe vide + aid=no : silence total, sans erreur mpv.
- Le rebuild est « debouncé » (150 ms) : déplacer un slider ne reconstruit
  pas le graphe à chaque pixel, et la lecture n'est jamais coupée.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QTimer, Signal

from .tracks import AudioTrack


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
        """Nouveau fichier : on reconstruit la liste des pistes puis le graphe."""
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
        self.apply()

    def schedule_apply(self) -> None:
        """Appelé à chaque interaction (checkbox/slider/bouton) : debouncé."""
        self._debounce.start()

    def apply(self) -> None:
        self._debounce.stop()
        self._apply_now()

    def active_tracks(self) -> list[AudioTrack]:
        """Pistes réellement mixées : cochées, et si un solo existe, seules les pistes en solo."""
        any_solo = any(t.solo for t in self.tracks)
        return [t for t in self.tracks if t.enabled and (t.solo or not any_solo)]

    # ------------------------------------------------------------------ #
    #  Construction du graphe lavfi-complex (partie critique)             #
    # ------------------------------------------------------------------ #
    def build_filter(self) -> str:
        parts: list[str] = []
        # Branche vidéo : on la route à travers un no-op pour garder [vo]
        if self._vid is not None:
            parts.append(f"[vid{self._vid}]null[vo]")

        active = self.active_tracks()
        if not active:
            return ""   # silence géré par backend.clear_audio()

        # Une branche volume par piste active
        for i, t in enumerate(active):
            parts.append(f"[aid{t.id}]volume={t.effective_volume:.3f}[a{i}]")

        # Mix final
        if len(active) == 1:
            parts.append("[a0]anull[ao]")
        else:
            inputs = "".join(f"[a{i}]" for i in range(len(active)))
            parts.append(
                f"{inputs}amix=inputs={len(active)}:duration=longest:normalize=0[ao]"
            )
        return ";".join(parts)

    def _apply_now(self) -> None:
        graph = self.build_filter()
        if graph:
            self.backend.set_lavfi_complex(graph)
        else:
            self.backend.clear_audio()
        self.mix_applied.emit(len(self.active_tracks()))
