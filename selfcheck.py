"""Auto-test fonctionnel de l'exécutable publié (``--selftest``).

Rejoue, dans l'application elle-même (exe Windows gelé comme dépôt source), le
parcours d'acceptation de la release :

    1. fenêtre + zones (squelette) et version ;
    2. ouverture d'une vidéo (durée, images/s) ;
    3. lecture réelle (la position avance) puis pause (la position gèle) ;
    4. seek à mi-parcours ;
    5. flou glassmorphisme alimenté pendant la lecture, arrêté en pause ;
    6. sélection début/fin (in/out) posée au curseur, à l'image près ;
    7. Cut (ffmpeg embarqué dans ``bin/`` ou dans le PATH) → clip lisible ;
    8. relecture du clip exporté.

Le rapport JSON est écrit dans le fichier passé à ``--report`` (et sur la sortie
standard). Code de sortie 0 si tous les points sont « ok », 2 sinon.
"""
from __future__ import annotations

import json
import os
import platform
import sys
import time

from player.version import __version__

TOL_SEEK_S = 0.6
TOL_FRAME_FACTOR = 2.0


# --------------------------------------------------------------------------- #
#  Boucle d'événements Qt                                                     #
# --------------------------------------------------------------------------- #
def pump(app, predicate=lambda: False, timeout: float = 10.0, step: float = 0.02) -> bool:
    """Fait tourner la boucle Qt jusqu'à ce que ``predicate()`` soit vrai."""
    deadline = time.monotonic() + timeout
    while True:
        app.processEvents()
        try:
            if predicate():
                return True
        except Exception:
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(step)


def wait_until(app, predicate, timeout: float) -> bool:
    return pump(app, predicate, timeout=timeout)


class Report:
    def __init__(self) -> None:
        self.checks: list[dict] = []

    def add(self, item: str, ok: bool, observed, detail: str = "") -> bool:
        self.checks.append({
            "item": item,
            "status": "ok" if ok else "fail",
            "observed": observed,
            "detail": detail,
        })
        print(f"[{'ok' if ok else 'fail':4s}] {item} · {observed}", flush=True)
        return bool(ok)

    def failures(self) -> list[dict]:
        return [c for c in self.checks if c["status"] == "fail"]


# --------------------------------------------------------------------------- #
#  Auto-test                                                                  #
# --------------------------------------------------------------------------- #
def run_selftest(app, win, video: str, report_path: str | None = None,
                 skeleton_check=None) -> int:
    """Déroule l'auto-test sur ``win`` (déjà affichée, lecteur initialisé)."""
    from player.cutter import probe_media
    from ui.backdrop import BackdropMode

    report = Report()

    # ---------------- 1. fenêtre + version ------------------------------ #
    problems = skeleton_check(win) if skeleton_check else []
    version = win.windowTitle() or ""
    report.add("démarrage : fenêtre, zone vidéo, barre de contrôle, barre de crop",
               not problems and __version__ in version,
               {"titre": version, "version": __version__, "problemes": problems})

    if not os.path.isfile(video):
        report.add("vidéo de test présente", False, {"chemin": video})
        return _finish(report, report_path, extra={"video": video})

    # ---------------- 2. ouverture -------------------------------------- #
    state: dict = {"loaded": [], "duration": None}

    def on_loaded(p) -> None:
        state["loaded"].append(p)

    def on_duration(d) -> None:
        state["duration"] = d

    h1 = win.backend.file_loaded.connect(on_loaded)
    h2 = win.backend.duration_changed.connect(on_duration)
    try:
        win.load_file(video)
        opened = wait_until(
            app,
            lambda: bool(state["loaded"]) and win.crop.selection.is_ready()
            and (state["duration"] or 0) > 0,
            timeout=30.0)
        sel = win.selection
        dur = sel.duration
        fps = sel.fps
        frame = 1.0 / max(1.0, fps)
        report.add("ouverture de la vidéo",
                   opened and dur > 0 and state["loaded"][-1] == os.path.abspath(video),
                   {"fichier": os.path.basename(video), "duree_s": round(dur, 3),
                    "fps": fps, "titre": win.windowTitle()})
        if not opened or dur <= 0:
            return _finish(report, report_path)

        # ---------------- 3. lecture / pause ---------------------------- #
        win.backend.pause()
        wait_until(app, lambda: win.backend.is_paused(), timeout=6.0)
        pump(app, timeout=0.3)
        win.seek_to(0.2)
        pump(app, timeout=0.4)
        win.backend.play()
        started = wait_until(app, lambda: not win.backend.is_paused(), timeout=6.0)
        pump(app, timeout=0.3)
        p0 = win.backend._mpv.time_pos or 0.0
        pump(app, timeout=0.8)
        p1 = win.backend._mpv.time_pos or 0.0
        advance = p1 - p0
        win.backend.pause()
        paused = wait_until(app, lambda: win.backend.is_paused(), timeout=6.0)
        pump(app, timeout=0.3)
        p2 = win.backend._mpv.time_pos or 0.0
        pump(app, timeout=0.6)
        p3 = win.backend._mpv.time_pos or 0.0
        drift = abs(p3 - p2)
        report.add("lecture réelle puis pause",
                   started and advance > 0.2 and paused and drift < 0.12,
                   {"avance_s": round(advance, 3), "derive_en_pause_s": round(drift, 3),
                    "bouton": win.controls.play_btn.text()})

        # ---------------- 4. seek --------------------------------------- #
        target = round(dur * 0.5, 2)
        win.seek_to(target)
        reached = wait_until(
            app,
            lambda: abs((win.backend._mpv.time_pos or 0.0) - target) <= TOL_SEEK_S,
            timeout=8.0)
        pos_after = win.backend._mpv.time_pos or 0.0
        report.add("seek à mi-parcours", reached,
                   {"cible_s": target, "position_s": round(pos_after, 3),
                    "ecart_s": round(abs(pos_after - target), 3)})

        # ---------------- 5. flou glassmorphisme ------------------------ #
        win.crop.reset_selection()
        pump(app, timeout=0.2)
        win.seek_to(0.2)
        pump(app, timeout=0.3)
        win.backend.play()
        wait_until(app, lambda: not win.backend.is_paused(), timeout=6.0)
        frosts = win.glass.video_frosts()
        vf = frosts[0] if frosts else None
        if vf is not None and win.glass.mode is BackdropMode.IN_APP_GLASS:
            c0, h0 = vf.captures, vf.hits
            pump(app, timeout=1.5)
            c1, h1_ = vf.captures, vf.hits
            image = vf.image()
            panel_has_frost = win.controls.frost_image() is not None
            captures = c1 - c0
            hits = h1_ - h0
            win.backend.pause()
            wait_until(app, lambda: win.backend.is_paused(), timeout=5.0)
            pump(app, timeout=0.3)
            c2 = vf.captures
            pump(app, timeout=0.8)
            paused_delta = vf.captures - c2
            report.add("flou glassmorphisme pendant la lecture",
                       captures >= 4 and image is not None and not image.isNull()
                       and panel_has_frost and paused_delta == 0,
                       {"mode": win.glass.mode.value, "frost_fps": vf.fps,
                        "captures_1_5s": captures, "hits_1_5s": hits,
                        "captures_en_pause": paused_delta,
                        "image_flou_px": None if image is None else [image.width(), image.height()],
                        "panneau_verre_alimente": panel_has_frost})
        else:
            report.add("flou glassmorphisme pendant la lecture", False,
                       {"mode": win.glass.mode.value, "frosts": len(frosts)},
                       "aucun VideoFrost branché sur la barre de contrôle")

        # ---------------- 6. sélection in/out --------------------------- #
        win.backend.pause()
        wait_until(app, lambda: win.backend.is_paused(), timeout=5.0)
        in_target = round(dur * 0.2, 2)
        out_target = round(dur * 0.6, 2)
        win.seek_to(in_target)
        pump(app, timeout=0.5)
        win.crop.set_in_at_playhead()
        pump(app, timeout=0.3)
        win.seek_to(out_target)
        pump(app, timeout=0.5)
        win.crop.set_out_at_playhead()
        pump(app, timeout=0.3)
        s2 = win.selection
        d_in = abs(s2.in_s - in_target)
        d_out = abs(s2.out_s - out_target)
        chips = {"in": win.crop.in_chip.text(), "out": win.crop.out_chip.text(),
                 "span": win.crop.span_chip.text()}
        report.add("sélection début/fin (in/out) à l'image près",
                   d_in <= TOL_FRAME_FACTOR * frame and d_out <= TOL_FRAME_FACTOR * frame
                   and s2.in_s < s2.out_s and "In" in chips["in"] and "img" in chips["span"],
                   {"in_s": round(s2.in_s, 3), "in_cible_s": in_target,
                    "out_s": round(s2.out_s, 3), "out_cible_s": out_target,
                    "ecart_in_images": round(d_in / frame, 2),
                    "ecart_out_images": round(d_out / frame, 2),
                    "chips": chips})

        # ---------------- 7. Cut ---------------------------------------- #
        win.last_cut = None
        win.crop.cut_btn.click()
        done = wait_until(app, lambda: win.last_cut is not None and not win.crop.busy,
                          timeout=240.0)
        cut = win.last_cut
        if done and cut is not None and os.path.isfile(cut.path):
            info = probe_media(cut.path)
            expected = s2.out_s - s2.in_s
            clip_path = cut.path
            report.add("Cut → clip exporté lisible",
                       abs(info.duration - expected) <= 0.25 and info.has_video
                       and "264" in (info.video_codec or ""),
                       {"clip": os.path.basename(clip_path),
                        "duree_clip_s": round(info.duration, 3),
                        "duree_attendue_s": round(expected, 3),
                        "codec_video": info.video_codec, "codec_audio": info.audio_codec,
                        "statut": win.crop.status.text()})
        else:
            clip_path = ""
            report.add("Cut → clip exporté lisible", False,
                       {"statut": win.crop.status.text()},
                       "le Cut n'a pas produit de clip")

        # ---------------- 8. relecture du clip -------------------------- #
        if clip_path:
            state["loaded"].clear()
            state["duration"] = None
            win.load_file(clip_path)
            reloaded = wait_until(
                app,
                lambda: bool(state["loaded"]) and (state["duration"] or 0) > 0,
                timeout=25.0)
            pump(app, timeout=0.4)
            win.backend.play()
            restarted = wait_until(app, lambda: not win.backend.is_paused(), timeout=6.0)
            q0 = win.backend._mpv.time_pos or 0.0
            pump(app, timeout=0.7)
            q1 = win.backend._mpv.time_pos or 0.0
            win.backend.pause()
            wait_until(app, lambda: win.backend.is_paused(), timeout=5.0)
            report.add("relecture du clip exporté",
                       reloaded and restarted and (q1 - q0) > 0.15,
                       {"charge": reloaded, "avance_s": round(q1 - q0, 3),
                        "duree_mpv_s": round(state["duration"] or 0, 3)})
    finally:
        try:
            win.backend.file_loaded.disconnect(h1)
            win.backend.duration_changed.disconnect(h2)
        except Exception:
            pass

    return _finish(report, report_path)


def _finish(report: Report, report_path: str | None, extra: dict | None = None) -> int:
    failures = report.failures()
    payload = {
        "kind": "selftest",
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "app_version": __version__,
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "frozen": bool(getattr(sys, "frozen", False)),
        "checks_total": len(report.checks),
        "checks_failed": len(failures),
        "checks": report.checks,
    }
    if extra:
        payload.update(extra)
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    if report_path:
        try:
            with open(report_path, "w", encoding="utf-8") as fh:
                fh.write(text + "\n")
        except OSError as exc:
            print(f"[selftest] rapport non écrit ({report_path}) : {exc}", flush=True)
    print(text, flush=True)
    return 2 if failures else 0
