"""Modèle de données pour une piste audio détectée dans le fichier lu."""
from __future__ import annotations
from dataclasses import dataclass


@dataclass
class AudioTrack:
    id: int                    # track ID mpv -> référence [aidN] dans lavfi-complex
    lang: str = ""
    title: str = ""
    codec: str = ""
    enabled: bool = True       # case à cocher : la piste participe au mix
    volume: int = 100          # slider individuel 0-100
    muted: bool = False        # bouton Mute (le slider garde sa valeur)
    solo: bool = False         # bouton Solo

    @property
    def label(self) -> str:
        parts = [f"#{self.id}"]
        if self.lang:
            parts.append(self.lang.upper())
        if self.title:
            parts.append(self.title)
        if self.codec:
            parts.append(f"[{self.codec}]")
        return "  ".join(parts)

    @property
    def effective_volume(self) -> float:
        """Volume réellement injecté dans le filtre (0.0 si muet, sinon 0.0-1.0)."""
        return 0.0 if self.muted else max(0, min(100, self.volume)) / 100.0

    def toggle_mute(self) -> None:
        self.muted = not self.muted
