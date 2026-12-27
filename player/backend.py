"""Backend de lecture : encapsule python-mpv.

Les callbacks/observers mpv tournent dans le thread interne de libmpv :
on les redirige vers des signaux Qt (connexion queued automatique entre
threads), ce qui rend l'UI thread-safe sans aucun lock.

⚠️ Signatures python-mpv (v1.0.x) — cause racine du panneau vide :
- un observer de propriété est appelé avec DEUX arguments : (name, value)
- le callback d'événement reçoit UN objet MpvEvent ; on lit event.event_id
  (à comparer avec mpv.MpvEventID.FILE_LOADED / END_FILE).
Avec une mauvaise signature, python-mpv avale l'exception dans son thread :
la vidéo joue (mpv gère la lecture tout seul, piste 1 par défaut) mais
AUCUN signal Qt n'est émis → le panneau de pistes reste vide.
"""
from __future__ import annotations

import traceback

from PySide6.QtCore import QObject, QTimer, Signal
from mpv import MPV

try:  # python-mpv >= 1.0 expose MpvEventID
    from mpv import MpvEventID
    _FILE_LOADED = int(MpvEventID.FILE_LOADED)
    _END_FILE = int(MpvEventID.END_FILE)
except Exception:  # fallback : ids d'événements mpv stables
    _FILE_LOADED = 8
    _END_FILE = 7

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
        self._last_tracks_sig: list | None = None
        self._closed = False
        self._mpv = MPV(
            ytdl=False,
            input_default_bindings=False,   # on gère les raccourcis nous-mêmes
            input_vo_keyboard=False,
            osc=False,                      # pas d'OSD mpv, on a notre UI
            keep_open=True,                 # en fin de fichier, on ne ferme pas
            force_window=True,
            vid="auto",
        )
        # Observers de propriétés : signature (name, value) — 2 arguments !
        self._mpv.observe_property("time-pos", self._on_time_pos)
        self._mpv.observe_property("duration", self._on_duration)
        self._mpv.observe_property("pause", self._on_pause)
        # Canal fiable : mpv notifie "track-list" à chaque changement
        # (chargement de fichier, pistes ajoutées, etc.)
        self._mpv.observe_property("track-list", self._on_track_list)
        self._mpv.register_event_callback(self._on_event)
        # Relecture différée des pistes après le chargement, dans le thread Qt
        # (track-list peut n'être complète qu'un peu après file-loaded).
        self.file_loaded.connect(self._schedule_track_reread)

    # ------------------------------------------------------------------ #
    #  Branchement vidéo                                                  #
    # ------------------------------------------------------------------ #
    def attach_video(self, wid: int) -> None:
        """Accroche le rendu mpv à la fenêtre native du widget Qt (winId)."""
        self._mpv.wid = str(wid)

    # ------------------------------------------------------------------ #
    #  Arrêt propre                                                       #
    # ------------------------------------------------------------------ #
    def shutdown(self) -> None:
        """Arrête libmpv avant la destruction des objets Qt.

        Sans cela, le thread d'événements de mpv peut émettre un signal après
        la suppression des QObject → RuntimeError « Signal source has been
        deleted » à la fermeture de la fenêtre.
        """
        if self._closed:
            return
        self._closed = True
        try:
            self._mpv.terminate()
        except Exception:
            traceback.print_exc()

    # ------------------------------------------------------------------ #
    #  Callbacks mpv (thread libmpv -> signaux Qt)                        #
    # ------------------------------------------------------------------ #
    # python-mpv appelle les observers avec (name, value) : 2 arguments.
    def _on_time_pos(self, name, value) -> None:
        if self._closed:
            return
        try:
            if value is not None:
                self.position_changed.emit(float(value))
        except Exception:
            traceback.print_exc()

    def _on_duration(self, name, value) -> None:
        if self._closed:
            return
        try:
            if value is not None:
                self.duration_changed.emit(float(value))
        except Exception:
            traceback.print_exc()

    def _on_pause(self, name, value) -> None:
        if self._closed:
            return
        try:
            self.pause_changed.emit(bool(value))
        except Exception:
            traceback.print_exc()

    def _on_track_list(self, name, value) -> None:
        """mpv a notifié un changement de la liste des pistes."""
        if self._closed:
            return
        try:
            if isinstance(value, list):
                self._emit_audio_tracks(value)
        except Exception:
            traceback.print_exc()

    @staticmethod
    def _event_id(event) -> int:
        """Id numérique d'un MpvEvent (thread libmpv).

        python-mpv 1.0.x expose `event.event_id` comme un ctypes `MpvEventID`
        (c_int) : l'entier se lit via `.value`. Un `int()` direct échoue
        (`ValueError: invalid literal for int()` sur un buffer de 4 octets),
        ce qui faisait échouer `_on_event` à chaque événement mpv.
        """
        raw = getattr(event, "event_id", -1)
        value = getattr(raw, "value", raw)
        if isinstance(value, (bytes, bytearray)):
            return int.from_bytes(bytes(value[:4]).ljust(4, b"\0"), "little")
        try:
            return int(value)
        except (TypeError, ValueError):
            return -1

    def _on_event(self, event) -> None:
        """Le callback reçoit un objet MpvEvent : l'id se lit via event.event_id
        (ce n'est PAS un dict, il n'y a pas de clé "name")."""
        if self._closed:
            return
        try:
            eid = self._event_id(event)
            if eid == _FILE_LOADED:
                path = self._mpv.path or ""
                self.file_loaded.emit(path)
                # Sécurité : réémettre depuis l'état courant.
                self._emit_audio_tracks()
                # mpv démarre la lecture sans changer la propriété « pause »
                # (elle était déjà False) : l'observer ne se déclenche donc pas
                # et l'UI resterait sur ▶ pendant la lecture. On réémet l'état
                # réel après chaque chargement.
                self.pause_changed.emit(self.is_paused())
            elif eid == _END_FILE:
                self.eof_reached.emit()
        except Exception:
            traceback.print_exc()

    def _schedule_track_reread(self) -> None:
        """Exécuté dans le thread Qt (via le signal file_loaded) : on relit
        track-list à 300 ms et 1,2 s après le chargement. C'est idempotent
        (on n'émet que si la liste a changé) et ça garantit l'affichage de
        TOUTES les pistes même si mpv les découvre en plusieurs fois."""
        QTimer.singleShot(300, lambda: self._emit_audio_tracks())
        QTimer.singleShot(1200, lambda: self._emit_audio_tracks())

    def _emit_audio_tracks(self, raw=None) -> None:
        if self._closed:
            return
        try:
            if raw is None:
                raw = self._mpv.track_list or []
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
            # N'émettre que si la liste a réellement changé (évite les rebuilds inutiles)
            sig = [(t["id"], t["lang"], t["title"]) for t in tracks]
            if sig == self._last_tracks_sig:
                return
            self._last_tracks_sig = sig
            print(f"[backend] {len(tracks)} piste(s) audio détectée(s): {tracks}", flush=True)
            self.audio_tracks_changed.emit(tracks)
        except Exception:
            traceback.print_exc()

    # ------------------------------------------------------------------ #
    #  Commandes de lecture                                               #
    # ------------------------------------------------------------------ #
    def load(self, path: str) -> None:
        # Do not let the previous file's amix graph or track selection leak into this one.
        self._last_tracks_sig = None
        self.reset_audio()
        self._mpv.loadfile(path)

    def play(self) -> None:
        self._mpv.pause = False

    def pause(self) -> None:
        self._mpv.pause = True

    def toggle_pause(self) -> None:
        self._mpv.pause = not self._mpv.pause

    def is_paused(self) -> bool:
        """État de pause réel de mpv (l'UI ne doit pas se fier à un miroir local :
        mpv démarre non pausé et peut changer d'état sans notifier si la valeur
        n'a pas varié)."""
        try:
            return bool(self._mpv.pause)
        except Exception:
            return True

    def stop(self) -> None:
        self._mpv.command("stop")

    # ------------------------------------------------------------------ #
    #  Bornes de lecture imposées par mpv (sélection de crop)             #
    # ------------------------------------------------------------------ #
    def set_playback_range(self, in_s: float | None, out_s: float | None,
                           loop: bool = False) -> None:
        """Impose à mpv la plage ``[in, out]`` de la sélection.

        * ``end`` : mpv s'arrête de lui-même sur la dernière image avant
          ``out`` (précision à l'image ; sans cela l'arrêt dépend de la
          fréquence des observations ``time-pos``, ~0,15 s de dépassement) ;
        * ``ab-loop-a`` / ``ab-loop-b`` : boucle native de ``in`` à ``out``.

        Sans conséquence si aucun fichier n'est chargé.
        """
        try:
            if out_s is not None:
                self._mpv.end = max(0.0, float(out_s))
            if loop and in_s is not None and out_s is not None:
                self._mpv.command("set", "ab-loop-a", f"{max(0.0, float(in_s)):.6f}")
                self._mpv.command("set", "ab-loop-b", f"{max(0.0, float(out_s)):.6f}")
            else:
                self._mpv.command("set", "ab-loop-a", "no")
                self._mpv.command("set", "ab-loop-b", "no")
        except Exception:
            pass   # mpv sans fichier chargé : propriété refusée, sans conséquence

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
