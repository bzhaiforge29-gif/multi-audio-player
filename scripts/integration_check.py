"""Vérification fonctionnelle intégrée du lecteur (checklist exécutable).

Lance la vraie fenêtre ``MainWindow`` (libmpv réel, verre, barre de crop) sur
des fichiers fournis et déroule la checklist d'acceptation :

  ouverture → lecture/pause → seek → volume → flou glassmorphisme pendant la
  lecture → poignées de crop à la souris → lecture bornée à la sélection →
  Cut → relecture du clip exporté.

Un seul cœur libmpv par processus (force_window=True sous X11) : le script
utilise une seule fenêtre et charge les fichiers les uns après les autres.

Exemple (Linux headless, un serveur X est requis) :

    xvfb-run -a -s "-screen 0 1440x900x24" \\
        python scripts/integration_check.py \\
        --out rapport.json --screenshots docs/verif

Sortie : code 0 si tous les points sont « ok » ou « limitation », 1 sinon.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from player.cutter import probe_media  # noqa: E402

#: Tolérances (runners lents, Xvfb sans accélération GPU).
TOL_SEEK_S = 0.6
TOL_FRAME_FACTOR = 2.0


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mp4", default="", help="MP4 1080p")
    ap.add_argument("--mkv", default="", help="MKV ou AVI")
    ap.add_argument("--short", default="", help="fichier court (< 10 s)")
    ap.add_argument("--out", default="", help="rapport JSON")
    ap.add_argument("--screenshots", default="", help="dossier des captures")
    return ap.parse_args()


# --------------------------------------------------------------------------- #
#  Utilitaires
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


def ffprobe_duration(path: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, timeout=60)
    try:
        return float(out.stdout.decode().strip())
    except Exception:
        return -1.0


def ffprobe_streams(path: str) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,codec_name", "-of", "csv=p=0", path],
        capture_output=True, timeout=60)
    text = out.stdout.decode("utf-8", "replace").strip().replace("\n", " ")
    return {"streams": text}


class Report:
    def __init__(self) -> None:
        self.checks: list[dict] = []

    def add(self, file_label: str, item: str, status: str, observed, detail: str = "") -> None:
        self.checks.append({
            "file": file_label, "item": item, "status": status,
            "observed": observed, "detail": detail,
        })
        print(f"[{status:10s}] {file_label} · {item} · {observed}", flush=True)

    def failures(self) -> list[dict]:
        return [c for c in self.checks if c["status"] == "fail"]


# --------------------------------------------------------------------------- #
#  Points de la checklist
# --------------------------------------------------------------------------- #
def drag_handle(app, bar, which: str, to_seconds: float) -> None:
    """Glisse une poignée du ruban à la souris (vrais événements QTest)."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    track = bar.track
    y = track.height() // 2
    x_from = track.handle_x(which)
    x_to = track.x_for_time(to_seconds)
    QTest.mousePress(track, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(int(round(x_from)), y))
    QTest.mouseMove(track, QPoint(int(round(x_to)), y))
    app.processEvents()
    QTest.mouseRelease(track, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       QPoint(int(round(x_to)), y))
    app.processEvents()


def capture_screen(app, win, path: str) -> dict:
    """Capture l'écran X (vidéo mpv incluse) et le rendu widget."""
    from PySide6.QtGui import QGuiApplication

    win.grab().save(path.replace(".png", "_widget.png"))
    screen = QGuiApplication.primaryScreen()
    if screen is None:
        return {"saved": False}
    geo = screen.geometry()
    pix = screen.grabWindow(0, 0, 0, geo.width(), geo.height())
    ok = pix.save(path)
    return {"saved": bool(ok), "path": path, "size": [geo.width(), geo.height()]}


def check_file(app, win, report: Report, label: str, path: str, shots: str,
               short_edge_case: bool = False) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    state: dict = {"loaded": [], "duration": None}

    def on_loaded(p) -> None:
        state["loaded"].append(p)

    def on_duration(d) -> None:
        state["duration"] = d

    h1 = win.backend.file_loaded.connect(on_loaded)
    h2 = win.backend.duration_changed.connect(on_duration)
    try:
        # ---------------- 1. ouverture ---------------------------------- #
        state["loaded"].clear()
        state["duration"] = None
        win.load_file(path)
        ok = wait_until(app, lambda: bool(state["loaded"]) and win.crop.selection.is_ready()
                        and (state["duration"] or 0) > 0, timeout=25.0)
        loaded_path = state["loaded"][-1] if state["loaded"] else ""
        sel = win.crop.selection
        dur = sel.duration
        fps = sel.fps
        frame = 1.0 / max(1.0, fps)
        if ok and os.path.abspath(loaded_path) == os.path.abspath(path) and dur > 0:
            report.add(label, "ouverture du fichier", "ok",
                       {"path": os.path.basename(path), "duration_s": round(dur, 3),
                        "fps": fps, "frames": int(round(dur * fps)),
                        "title": win.windowTitle()})
        else:
            report.add(label, "ouverture du fichier", "fail",
                       {"loaded": loaded_path, "duration": dur})
            return

        # ---------------- 2. lecture / pause ---------------------------- #
        # État de départ déterministe : au chargement mpv démarre la lecture
        # tout seul, donc on met d'abord en pause avant de tester le bouton.
        win.backend.pause()
        paused0 = wait_until(app, lambda: win.backend.is_paused(), timeout=5.0)
        pump(app, timeout=0.3)
        text_paused0 = win.controls.play_btn.text()
        win.seek_to(0.5)
        pump(app, timeout=0.3)
        QTest.mouseClick(win.controls.play_btn, Qt.MouseButton.LeftButton)
        started = paused0 and wait_until(app, lambda: not win.backend.is_paused(), timeout=6.0)
        pump(app, timeout=0.5)
        text_playing = win.controls.play_btn.text()
        pos_a = win.backend._mpv.time_pos or 0.0
        pump(app, timeout=0.7)
        pos_b = win.backend._mpv.time_pos or 0.0
        advanced = pos_b - pos_a
        # pause par clic sur le bouton
        QTest.mouseClick(win.controls.play_btn, Qt.MouseButton.LeftButton)
        paused = wait_until(app, lambda: win.backend.is_paused(), timeout=6.0)
        pump(app, timeout=0.3)
        text_paused = win.controls.play_btn.text()
        pos_c = win.backend._mpv.time_pos or 0.0
        pump(app, timeout=0.6)
        pos_d = win.backend._mpv.time_pos or 0.0
        frozen = abs(pos_d - pos_c)
        ok_play = (started and advanced > 0.2 and text_playing == "⏸"
                   and paused and frozen < 0.12 and text_paused == "▶")
        status = "ok" if ok_play else "fail"
        report.add(label, "lecture / pause (bouton de la barre)", status,
                   {"bouton_avant_clic": text_paused0, "avance_s": round(advanced, 3),
                    "bouton_en_lecture": text_playing,
                    "bouton_en_pause": text_paused, "derive_en_pause_s": round(frozen, 3)},
                   "au chargement, mpv démarre sans changer la propriété pause : "
                   "pause_changed est réémis sur FILE_LOADED (correctif d'intégration)")

        # ---------------- 3. seek --------------------------------------- #
        target = round(dur * 0.5, 2)
        prog = win.controls.progress
        prog.sliderPressed.emit()
        val = int(target / dur * 1000)
        prog.setValue(val)
        prog.sliderMoved.emit(val)
        prog.sliderReleased.emit()
        reached = wait_until(
            app, lambda: abs((win.backend._mpv.time_pos or 0.0) - target) <= TOL_SEEK_S,
            timeout=8.0)
        pos_after = win.backend._mpv.time_pos or 0.0
        # seek relatif (raccourci ←/→ = ±5 s), borné au début du fichier
        before = pos_after
        rel_target = max(0.0, before - 5.0)
        win.seek_relative(-5)
        reached_rel = wait_until(
            app, lambda: abs((win.backend._mpv.time_pos or 0.0) - rel_target) <= TOL_SEEK_S,
            timeout=8.0)
        after_rel = win.backend._mpv.time_pos or 0.0
        rel_delta = after_rel - before
        ok_seek = reached and reached_rel
        report.add(label, "seek (barre de progression + saut relatif)", "ok" if ok_seek else "fail",
                   {"cible_s": target, "position_s": round(pos_after, 3),
                    "ecart_s": round(abs(pos_after - target), 3),
                    "delta_relatif_s": round(rel_delta, 3),
                    "cible_relatif_s": round(rel_target, 3)})

        # ---------------- 4. volume ------------------------------------- #
        vol_slider = win.controls.volume_slider
        vol_slider.setValue(35)
        pump(app, timeout=0.2)
        vol_mpv = win.backend._mpv.volume
        win.controls.vol_btn.click()          # mute
        pump(app, timeout=0.2)
        muted = win.backend._mpv.volume
        win.controls.vol_btn.click()          # rétablit
        pump(app, timeout=0.2)
        restored = win.backend._mpv.volume
        ok_vol = abs(vol_mpv - 35) <= 1 and abs(muted) <= 1 and abs(restored - 35) <= 1
        report.add(label, "volume (slider + bouton mute)", "ok" if ok_vol else "fail",
                   {"slider_35": vol_mpv, "mute": muted, "retabli": restored})
        vol_slider.setValue(80)

        # ---------------- 5. flou glassmorphisme ------------------------ #
        win.seek_to(1.0)
        win.backend.play()
        wait_until(app, lambda: not win.backend.is_paused(), timeout=5.0)
        frosts = win.glass.video_frosts()
        vf = frosts[0] if frosts else None
        if vf is not None:
            c0, h0 = vf.captures, vf.hits
            pump(app, timeout=1.5)
            c1, h1_ = vf.captures, vf.hits
            frost_img = vf.image()
            panel_has_frost = win.controls.frost_image() is not None
            caps_during_play = c1 - c0
            hits_during_play = h1_ - h0
            shot = {}
            if shots:
                os.makedirs(shots, exist_ok=True)
                shot = capture_screen(app, win, os.path.join(
                    shots, f"lecture_{label.replace(' ', '_')}.png"))
            # à la pause, la capture doit s'arrêter
            win.backend.pause()
            wait_until(app, lambda: win.backend.is_paused(), timeout=4.0)
            pump(app, timeout=0.3)
            c2 = vf.captures
            pump(app, timeout=0.8)
            caps_paused_delta = vf.captures - c2
            from ui.backdrop import BackdropMode
            ok_glass = (win.glass.mode is BackdropMode.IN_APP_GLASS and vf.fps == 6
                        and caps_during_play >= 4 and hits_during_play >= 2
                        and frost_img is not None and not frost_img.isNull()
                        and panel_has_frost and caps_paused_delta == 0)
            report.add(label, "flou glassmorphisme pendant la lecture", "ok" if ok_glass else "fail",
                       {"mode": win.glass.mode.value, "frost_fps": vf.fps,
                        "captures_1_5s": caps_during_play, "hits_1_5s": hits_during_play,
                        "image_flou_px": None if frost_img is None else
                        [frost_img.width(), frost_img.height()],
                        "panneau_verre_alimente": panel_has_frost,
                        "captures_en_pause": caps_paused_delta,
                        "screenshot": shot.get("path", "")})
        else:
            report.add(label, "flou glassmorphisme pendant la lecture", "fail",
                       {"mode": win.glass.mode.value, "frosts": len(frosts)},
                       "aucun VideoFrost branché sur la barre de contrôle")

        # ---------------- 6. poignées de crop à la souris --------------- #
        win.backend.pause()
        wait_until(app, lambda: win.backend.is_paused(), timeout=4.0)
        win.crop.reset_selection()
        pump(app, timeout=0.2)
        in_target = round(dur * 0.2, 2)
        out_target = round(dur * 0.6, 2)
        drag_handle(app, win.crop, "in", in_target)
        pump(app, timeout=0.3)
        drag_handle(app, win.crop, "out", out_target)
        pump(app, timeout=0.3)
        s2 = win.selection
        d_in = abs(s2.in_s - in_target)
        d_out = abs(s2.out_s - out_target)
        chips = {"in": win.crop.in_chip.text(), "out": win.crop.out_chip.text(),
                 "span": win.crop.span_chip.text()}
        ok_crop = (d_in <= TOL_FRAME_FACTOR * frame and d_out <= TOL_FRAME_FACTOR * frame
                   and s2.in_s < s2.out_s
                   and "In" in chips["in"] and "img" in chips["span"])
        report.add(label, "poignées de crop début/fin (glisser à la souris)",
                   "ok" if ok_crop else "fail",
                   {"in_s": round(s2.in_s, 3), "in_cible_s": in_target,
                    "out_s": round(s2.out_s, 3), "out_cible_s": out_target,
                    "ecart_in_s": round(d_in, 3), "ecart_out_s": round(d_out, 3),
                    "chips": chips, "images": s2.frames})

        # ---------------- 7. lecture bornée à la sélection -------------- #
        win.seek_to(s2.in_s)
        pump(app, timeout=0.3)
        win.backend.play()
        wait_until(app, lambda: not win.backend.is_paused(), timeout=5.0)
        span = s2.out_s - s2.in_s
        stopped = wait_until(app, lambda: win.backend.is_paused(), timeout=span + 6.0)
        end_pos = win.backend._mpv.time_pos or 0.0
        expected = s2.out_s - frame
        ok_bound = stopped and abs(end_pos - expected) <= TOL_FRAME_FACTOR * frame
        report.add(label, "lecture bornée à la sélection (arrêt sur out)",
                   "ok" if ok_bound else "fail",
                   {"arret_s": round(end_pos, 3), "attendu_s": round(expected, 3),
                    "out_s": round(s2.out_s, 3), "ecart_images": round(abs(end_pos - expected) / frame, 2)})

        # ---------------- 8. Cut + clip exporté ------------------------- #
        win.last_cut = None
        QTest.mouseClick(win.crop.cut_btn, Qt.MouseButton.LeftButton)
        done = wait_until(app, lambda: win.last_cut is not None and not win.crop.busy,
                          timeout=180.0)
        cut = win.last_cut
        status_text = win.crop.status.text()
        if done and cut is not None and os.path.isfile(cut.path):
            clip_dur = ffprobe_duration(cut.path)
            streams = ffprobe_streams(cut.path)
            expected_dur = s2.out_s - s2.in_s
            ok_cut = abs(clip_dur - expected_dur) <= 0.25 and "h264" in streams["streams"]
            report.add(label, "Cut (clic sur ✂ Cut) → clip exporté",
                       "ok" if ok_cut else "fail",
                       {"clip": os.path.basename(cut.path),
                        "duree_clip_s": round(clip_dur, 3),
                        "duree_attendue_s": round(expected_dur, 3),
                        "codecs": streams["streams"], "statut": status_text})
            clip_path = cut.path
        else:
            report.add(label, "Cut (clic sur ✂ Cut) → clip exporté", "fail",
                       {"statut": status_text, "cut": getattr(cut, "path", None)})
            clip_path = ""

        # ---------------- 9. relecture du clip exporté ------------------ #
        if clip_path:
            state["loaded"].clear()
            state["duration"] = None
            win.load_file(clip_path)
            ok_reload = wait_until(
                app, lambda: bool(state["loaded"]) and (state["duration"] or 0) > 0, timeout=20.0)
            pump(app, timeout=0.4)
            win.backend.play()
            started2 = wait_until(app, lambda: not win.backend.is_paused(), timeout=5.0)
            p0 = win.backend._mpv.time_pos or 0.0
            pump(app, timeout=0.7)
            p1 = win.backend._mpv.time_pos or 0.0
            win.backend.pause()
            wait_until(app, lambda: win.backend.is_paused(), timeout=4.0)
            clip_dur2 = ffprobe_duration(clip_path)
            ok_reread = (ok_reload and started2 and (p1 - p0) > 0.15
                         and abs((state["duration"] or 0) - clip_dur2) <= 0.3)
            report.add(label, "relecture du fichier exporté (clip)",
                       "ok" if ok_reread else "fail",
                       {"charge": ok_reload, "duree_mpv_s": round(state["duration"] or 0, 3),
                        "duree_ffprobe_s": round(clip_dur2, 3),
                        "avance_s": round(p1 - p0, 3)})

        # ---------------- 10. cas limite : in = 0, out = fin ------------ #
        if short_edge_case:
            # le clip exporté est encore chargé (étape 9) : on revient au fichier
            # d'origine (durée pleine) pour tester les bornes in = 0 / out = fin.
            state["loaded"].clear()
            state["duration"] = None
            win.load_file(path)
            ok_back = wait_until(app, lambda: bool(state["loaded"])
                                 and win.crop.selection.is_ready()
                                 and (state["duration"] or 0) > 0, timeout=25.0)
            win.backend.pause()
            wait_until(app, lambda: win.backend.is_paused(), timeout=5.0)
            pump(app, timeout=0.3)
            if not ok_back:
                report.add(label, "cas limite in = 0, out = fin (vidéo entière)", "fail",
                           {"rechargement": state["loaded"]})
                win.crop.set_media("", 0.0, 0.0)
                return
            win.crop.reset_selection()
            pump(app, timeout=0.3)
            s3 = win.selection
            ok_edges = (abs(s3.in_s) <= 1e-6 and abs(s3.out_s - dur) <= TOL_FRAME_FACTOR * frame)
            win.seek_to(0.0)
            pump(app, timeout=0.2)
            win.backend.play()
            wait_until(app, lambda: not win.backend.is_paused(), timeout=5.0)
            ended = wait_until(app, lambda: win.backend.is_paused(), timeout=dur + 6.0)
            end_pos2 = win.backend._mpv.time_pos or 0.0
            ok_play_edge = ended and end_pos2 >= dur - 3 * frame
            win.last_cut = None
            QTest.mouseClick(win.crop.cut_btn, Qt.MouseButton.LeftButton)
            done2 = wait_until(app, lambda: win.last_cut is not None and not win.crop.busy,
                               timeout=120.0)
            cut2 = win.last_cut
            clip2_dur = ffprobe_duration(cut2.path) if (done2 and cut2) else -1.0
            ok_cut_edge = done2 and cut2 is not None and abs(clip2_dur - dur) <= 0.25
            status = "ok" if (ok_edges and ok_play_edge and ok_cut_edge) else "fail"
            report.add(label, "cas limite in = 0, out = fin (vidéo entière)", status,
                       {"in_s": round(s3.in_s, 4), "out_s": round(s3.out_s, 3),
                        "duree_s": round(dur, 3),
                        "lecture_jusquau_bout": ended,
                        "position_fin_s": round(end_pos2, 3),
                        "clip": os.path.basename(cut2.path) if cut2 else "",
                        "duree_clip_s": round(clip2_dur, 3)})
            win.crop.set_media("", 0.0, 0.0)
    finally:
        try:
            win.backend.file_loaded.disconnect(h1)
            win.backend.duration_changed.disconnect(h2)
        except Exception:
            pass


def main() -> int:
    args = parse_args()
    if not os.environ.get("DISPLAY"):
        print("DISPLAY absent : lancer sous xvfb-run (la plateforme Qt xcb est "
              "nécessaire pour attacher libmpv).", file=sys.stderr)
        return 2
    os.environ.pop("QT_QPA_PLATFORM", None)

    from PySide6.QtWidgets import QApplication
    app = QApplication([sys.argv[0]])
    from ui.main_window import MainWindow
    from ui.style import STYLESHEET
    app.setStyleSheet(STYLESHEET)

    win = MainWindow()
    win.resize(1280, 800)
    win.show()
    pump(app, timeout=0.3)
    win.start_player()
    pump(app, timeout=0.4)

    report = Report()
    plan = [
        ("MP4 1080p", args.mp4, False),
        ("MKV 360p", args.mkv, False),
        ("AVI court", args.short, True),
    ]
    for label, path, edge in plan:
        if not path:
            continue
        if not os.path.isfile(path):
            report.add(label, "ouverture du fichier", "fail", {"path": path},
                       "fixture introuvable")
            continue
        check_file(app, win, report, label, os.path.abspath(path), args.screenshots,
                   short_edge_case=edge)

    win.close()
    pump(app, timeout=0.5)

    failures = report.failures()
    payload = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "glass_mode": "in_app_glass / disabled",
        "checks_total": len(report.checks),
        "checks_failed": len(failures),
        "checks": report.checks,
    }
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    print("\n" + text)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
