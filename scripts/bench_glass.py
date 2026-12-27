"""Mesure le coût CPU du glassmorphisme pendant une lecture vidéo réelle.

Le script lance la vraie fenêtre ``MainWindow`` (backend mpv + mixeur + verre),
charge une vidéo en boucle et compare, entre deux exécutions, le CPU consommé
avec le verre actif (défaut) puis sans verre (``MULTIAUDIO_GLASS=0``).

Exemple (Linux headless, Xvfb fournit un serveur X pour le rendu mpv) :

    xvfb-run -a -s "-screen 0 1440x900x24" \
        python scripts/bench_glass.py --video fixture_1080p.mp4 --seconds 8 \
        --glass on --out glass_on.json

    xvfb-run -a -s "-screen 0 1440x900x24" \
        python scripts/bench_glass.py --video fixture_1080p.mp4 --seconds 8 \
        --glass off --out glass_off.json

Mesures : CPU process (toutes threads, en % d'un cœur), drops de frames mpv,
latence max de la boucle d'événements Qt (proxy de saccade), coût moyen d'un
rafraîchissement du flou. Résultats documentés dans GLASSMORPHISM.md.
"""
from __future__ import annotations

import argparse
import json
import os
import resource
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--video", required=True, help="fichier vidéo (1080p de préférence)")
    ap.add_argument("--seconds", type=float, default=8.0, help="durée de la mesure")
    ap.add_argument("--warmup", type=float, default=3.0, help="démarrage avant mesure")
    ap.add_argument("--glass", choices=("on", "off"), default="on")
    ap.add_argument("--repeat", type=int, default=0,
                    help="nombre de lectures de la vidéo avant d'arrêter (0 = boucle infinie)")
    ap.add_argument("--out", default="", help="fichier JSON de sortie")
    return ap.parse_args()


def cpu_seconds() -> float:
    """CPU user+sys de tout le process (mpv est dans le même process)."""
    ru = resource.getrusage(resource.RUSAGE_SELF)
    return ru.ru_utime + ru.ru_stime


def rss_mb() -> float | None:
    """RSS courant du process en Mo (Linux : /proc/self/statm)."""
    try:
        with open("/proc/self/statm", encoding="ascii") as fh:
            champs = fh.read().split()
        pages = int(champs[1])
        return round(pages * os.sysconf("SC_PAGE_SIZE") / 1048576.0, 1)
    except Exception:
        return None


def mpv_prop(backend, name: str):
    """Lit une propriété mpv par son nom exact (``frame-drop-count``…)."""
    try:
        return backend._mpv._get_property(name)
    except Exception:
        return None


PROPS = (
    "time-pos", "frame-drop-count", "vo-delayed-frame-count",
    "decoder-frame-drop-count", "playback-time", "display-fps",
    "estimated-vf-fps", "current-vo",
)


def main() -> int:
    args = parse_args()
    os.environ["MULTIAUDIO_GLASS"] = "1" if args.glass == "on" else "0"

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv)
    from ui.main_window import MainWindow
    from ui.style import STYLESHEET

    app.setStyleSheet(STYLESHEET)
    win = MainWindow()
    win.resize(1280, 800)
    win.show()
    app.processEvents()
    win.start_player()
    app.processEvents()

    # Boucle infinie pour mesurer sur une durée arbitraire.
    try:
        win.backend._mpv.loop_file = "inf"
    except Exception:
        pass

    win.load_file(args.video)

    lag = {"max_ms": 0.0, "samples": 0, "over_50ms": 0, "rss": []}
    last = [time.perf_counter()]

    def tick() -> None:
        now = time.perf_counter()
        delta = (now - last[0]) * 1000.0
        # l'intervalle attendu est 20 ms : au-delà de 50 ms, un tick a été retardé
        if lag["samples"] > 0 and delta > 50.0:
            lag["over_50ms"] += 1
        lag["max_ms"] = max(lag["max_ms"], delta if lag["samples"] else 0.0)
        lag["samples"] += 1
        last[0] = now
        rss = rss_mb()
        if rss is not None:
            lag["rss"].append(rss)

    ticker = QTimer()
    ticker.setInterval(20)
    ticker.timeout.connect(tick)

    state: dict = {}

    def start_measure() -> None:
        ticker.start()
        last[0] = time.perf_counter()
        state["t0"] = time.perf_counter()
        state["cpu0"] = cpu_seconds()
        state["rss0"] = rss_mb()
        state["props0"] = {p: mpv_prop(win.backend, p) for p in PROPS}

    def finish() -> None:
        ticker.stop()
        t1 = time.perf_counter()
        cpu1 = cpu_seconds()
        elapsed = t1 - state["t0"]
        cpu_pct = (cpu1 - state["cpu0"]) / elapsed * 100.0
        frosts = win.glass.video_frosts()
        frost_stats = [{
            "fps": vf.fps,
            "captures": vf.captures,
            "hits": vf.hits,
            "avg_ms": round(vf.total_ms / vf.hits, 3) if vf.hits else None,
            "total_ms": round(vf.total_ms, 1),
            "cpu_pct_of_one_core": round(vf.total_ms / 1000.0 / max(1e-9, elapsed) * 100.0, 2)
            if vf.hits else None,
        } for vf in frosts]
        # total_ms est en millisecondes -> /1000 pour des secondes.
        frost_cpu_pct = sum(vf.total_ms for vf in frosts) / 1000.0 / max(1e-9, elapsed) * 100.0
        props1 = {p: mpv_prop(win.backend, p) for p in PROPS}

        def delta(name: str):
            a, b = state["props0"].get(name), props1.get(name)
            try:
                return round(b - a, 3) if (a is not None and b is not None) else None
            except Exception:
                return None

        result = {
            "glass": args.glass,
            "mode": str(win.glass.mode.value),
            "video": os.path.basename(args.video),
            "elapsed_s": round(elapsed, 3),
            "cpu_pct_of_one_core": round(cpu_pct, 2),
            "cpu_seconds": round(cpu1 - state["cpu0"], 3),
            "pos_start": state["props0"].get("time-pos"),
            "pos_end": props1.get("time-pos"),
            "frame_drops": delta("frame-drop-count"),
            "vo_delayed_frames": delta("vo-delayed-frame-count"),
            "decoder_drops": delta("decoder-frame-drop-count"),
            "playback_time": delta("playback-time"),
            "current_vo": props1.get("current-vo"),
            "estimated_vf_fps": props1.get("estimated-vf-fps"),
            "event_loop_max_lag_ms": round(lag["max_ms"], 1),
            "event_loop_ticks": lag["samples"],
            "event_loop_over_50ms": lag["over_50ms"],
            "video_frosts": frost_stats,
            "frost_cpu_pct_of_one_core": round(frost_cpu_pct, 2),
            "panel_cache_builds": {
                "controls": win.controls.cache_builds,
                "audio_panel": win.audio_panel.cache_builds,
            },
            "rss_mb_start": state.get("rss0"),
            "rss_mb_avg": round(sum(lag["rss"]) / len(lag["rss"]), 1) if lag["rss"] else None,
            "rss_mb_peak": max(lag["rss"]) if lag["rss"] else None,
            "cores": os.cpu_count(),
        }
        text = json.dumps(result, indent=2, ensure_ascii=False)
        print(text)
        if args.out:
            with open(args.out, "w", encoding="utf-8") as fh:
                fh.write(text + "\n")
        win.close()
        app.quit()

    QTimer.singleShot(int(args.warmup * 1000), start_measure)
    QTimer.singleShot(int((args.warmup + args.seconds) * 1000), finish)
    app.exec()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
