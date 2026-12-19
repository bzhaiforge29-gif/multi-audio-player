"""Backend de lecture : encapsule python-mpv.

Les callbacks/observers mpv tournent dans le thread interne de libmpv :
on les redirige vers des signaux Qt (connexion queued automatique entre
threads), ce qui rend l'UI thread-safe sans aucun lock.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from mpv import MPV

VIDEO_EXTS = (".mkv", ".mp4", ".avi", ".mov", ".webm", ".flv", ".wmv",
              ".m4v", ".mpg", ".mpeg", ".ts", ".ogm", ".3gp")


class MpvBackend(QObject):
    position_changed = Signal(float)      # position de lecture (s)
    duration_changed = Signal(float)      # durée totale (s)
    pause_changed = Signal(bool)
    eof_reached = Signal()
    file_loaded = Signal(str)             # chemin du fichier chargé
    audio_tracks_changed = Signal(list)   # [{id, lang, title, codec}] pistes audio

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._mpv = MPV(
            ytdl=False,
            input_default_bindings=False,   # on gère les raccourcis nous-mêmes
            input_vo_keyboard=False,
            osc=False,                      # pas d'OSD mpv, on a notre UI
            keep_open=True,                 # en fin de fichier, on ne ferme pas
            force_window=True,
            vid="auto",
        )
        self._mpv.observe_property("time-pos", self._on_time_pos)
        self._mpv.observe_property("duration", self._on_duration)
        self._mpv.observe_property("pause", self._on_pause)
        # Canal fiable : mpv notifie "track-list" à chaque changement
        # (chargement de fichier, ajout de piste, etc.)
        self._mpv.observe_property("track-list", self._on_track_list)
        self._mpv.register_event_callback(self._on_event)

    # ------------------------------------------------------------------ #
    #  Branchement vidéo                                                  #
    # ------------------------------------------------------------------ #
    def attach_video(self, wid: int) -> None:
        """Accroche le rendu mpv à la fenêtre native du widget Qt (winId)."""
        self._mpv.wid = str(wid)

    # ------------------------------------------------------------------ #
    #  Callbacks mpv (thread libmpv -> signaux Qt)                        #
    # ------------------------------------------------------------------ #
    def _on_time_pos(self, value) -> None:
        if value is not None:
            self.position_changed.emit(float(value))

    def _on_duration(self, value) -> None:
        if value is not None:
            self.duration_changed.emit(float(value))

    def _on_pause(self, value) -> None:
        self.pause_changed.emit(bool(value))

    def _on_track_list(self, value) -> None:
        """mpv a notifié un changement de la liste des pistes."""
        if isinstance(value, list):
            self._emit_audio_tracks(value)

    def _on_event(self, event) -> None:
        name = event.get("name") if isinstance(event, dict) else getattr(event, "name", None)
        if name == "file-loaded":
            path = self._mpv.path or ""
            self.file_loaded.emit(path)
            # Sécurité : réémettre depuis l'état courant (track-list est déjà à jour)
            self._emit_audio_tracks()
        elif name == "end-file":
            self.eof_reached.emit()

    def _emit_audio_tracks(self, raw=None) -> None:
        if raw is None:
            raw = self._mpv.track_list or []
        # Debug : visible dans la console (utile si exe lancé depuis un terminal)
        print("[backend] track-list brut:", raw, flush=True)
        tracks = []
        for t in raw:
            if not isinstance(t, dict) or t.get("type") != "audio":
                continue
            tid = t.get("id")
            if tid is None:
                continue
            tracks.append({
                "id": int(tid),
                "lang": t.get("lang") or "",
                "title": t.get("title") or "",
                "codec": t.get("codec") or "",
            })
        tracks.sort(key=lambda x: x["id"])
        print(f"[backend] {len(tracks)} piste(s) audio détectée(s): {tracks}", flush=True)
        self.audio_tracks_changed.emit(tracks)

    # ------------------------------------------------------------------ #
    #  Commandes de lecture                                               #
    # ------------------------------------------------------------------ #
    def load(self, path: str) -> None:
        # Do not let the previous file's amix graph or track selection leak into this one.
        self.reset_audio()
        self._mpv.loadfile(path)

    def play(self) -> None:
        self._mpv.pause = False

    def pause(self) -> None:
        self._mpv.pause = True

    def toggle_pause(self) -> None:
        self._mpv.pause = not self._mpv.pause

    def stop(self) -> None:
        self._mpv.command("stop")

    def seek(self, seconds: float) -> None:
        try:
            self._mpv.time_pos = max(0.0, float(seconds))
        except Exception:
            pass  # aucun fichier chargé

    def seek_relative(self, delta: float) -> None:
        try:
            pos = self._mpv.time_pos or 0.0
        except Exception:
            pos = 0.0
        self.seek(pos + delta)

    def set_volume(self, volume: int) -> None:
        self._mpv.volume = max(0, min(100, int(volume)))

    # ------------------------------------------------------------------ #
    #  Mixage audio (lavfi-complex)                                       #
    # ------------------------------------------------------------------ #
    def set_lavfi_complex(self, graph: str) -> None:
        """Applique le graphe lavfi (reconstruit à la volée par le mixer)."""
        self._mpv.lavfi_complex = graph

    def clear_audio(self) -> None:
        """Coupe l'audio lorsque des pistes existent mais aucune n'est active."""
        self._mpv.lavfi_complex = ""
        self._mpv.aid = "no"

    def reset_audio(self) -> None:
        """Retire le mixeur et restaure le choix audio automatique de mpv."""
        self._mpv.lavfi_complex = ""
        self._mpv.aid = "auto"

    def current_video_id(self) -> int | None:
        for t in (self._mpv.track_list or []):
            if isinstance(t, dict) and t.get("type") == "video" and t.get("id") is not None:
                return int(t["id"])
        return None
