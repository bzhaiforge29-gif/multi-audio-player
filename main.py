"""Point d'entrée du lecteur vidéo.

Usage :
    python main.py [FICHIER_VIDEO]        lance le lecteur (ouvre le fichier s'il est fourni)
    python main.py --smoke-test           démarre, vérifie que la fenêtre s'ouvre, quitte
    python main.py --selftest VIDEO       auto-test complet (démarrage + lecture + Cut)
    python main.py --version              affiche la version et quitte

`--smoke-test` est la vérification automatisée « l'application démarre sans
erreur » : elle vaut aussi bien sous Windows 11 que sous Linux (xvfb ou
QT_QPA_PLATFORM=offscreen). Code de sortie 0 si le squelette est en place,
2 sinon (le détail est écrit sur la sortie standard).

`--selftest VIDEO [--report FICHIER]` va plus loin (utilisé sur l'exécutable
gelé publié) : ouverture, lecture réelle, pause, seek, flou glassmorphisme,
sélection in/out, Cut et relecture du clip. Voir ``selfcheck.py``.
"""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from player.version import APP_NAME, __version__

SMOKE_DURATION_MS = 1500


def _setup_frozen_runtime() -> None:
    """Rend ``mpv-2.dll`` (et les DLL embarquées) trouvable dans l'exe PyInstaller.

    python-mpv cherche ``mpv-2.dll`` via ``ctypes.util.find_library`` puis à côté
    de son propre module ; en bundle gelé il faut donc le dossier de l'exe et
    ``sys._MEIPASS`` dans ``PATH`` et dans les dossiers de recherche de DLL.
    """
    meipass = getattr(sys, "_MEIPASS", None)
    if not getattr(sys, "frozen", False) and not meipass:
        return
    bases = [os.path.dirname(os.path.abspath(sys.executable))]
    if meipass:
        bases.append(meipass)
    path = os.environ.get("PATH", "")
    parts = path.split(os.pathsep) if path else []
    for folder in bases:
        if folder and os.path.isdir(folder) and folder not in parts:
            path = folder + os.pathsep + path
            parts.insert(0, folder)
        if folder and os.path.isdir(folder) and hasattr(os, "add_dll_directory"):
            try:
                os.add_dll_directory(folder)
            except OSError:
                pass
    os.environ["PATH"] = path


def _parse_args(argv: list[str]) -> tuple[bool, str | None, str | None, bool, str | None, list[str]]:
    """Sépare nos options des arguments Qt.

    Retourne (smoke, selftest, report, version, fichier, argv Qt).
    """
    smoke = False
    selftest: str | None = None
    report: str | None = None
    show_version = False
    path: str | None = None
    qt_argv = [argv[0]]
    i = 1
    while i < len(argv):
        arg = argv[i]
        if arg == "--smoke-test":
            smoke = True
        elif arg == "--version":
            show_version = True
        elif arg in ("--selftest", "--report"):
            i += 1
            value = argv[i] if i < len(argv) else ""
            if arg == "--selftest":
                selftest = value
            else:
                report = value
        elif arg.startswith("-"):
            qt_argv.append(arg)          # options Qt (-platform, -style, ...)
        elif path is None:
            path = arg                   # premier argument positionnel = vidéo
        else:
            qt_argv.append(arg)
        i += 1
    return smoke, selftest, report, show_version, path, qt_argv


def check_skeleton(win: "MainWindow") -> list[str]:
    """Vérifie que les 4 zones du squelette sont en place ; retourne les manques."""
    problems: list[str] = []
    if not win.windowTitle():
        problems.append("titre de fenêtre absent")
    for label, widget, expected in (
        ("zone d'affichage vidéo", win.video, "videoArea"),
        ("barre de contrôle", win.controls, "controlsBar"),
        ("barre de crop", win.crop, "cropBar"),
    ):
        if widget.objectName() != expected:
            problems.append(f"{label} : objectName {widget.objectName()!r} != {expected!r}")
    # Barre de crop : les deux poignées (in / out) et l'action Cut sont exposées.
    for attr in ("track", "cut_btn", "in_chip", "out_chip"):
        if getattr(win.crop, attr, None) is None:
            problems.append(f"barre de crop : {attr} manquant")
    if not callable(getattr(win.crop, "set_in_at_playhead", None)):
        problems.append("barre de crop : set_in_at_playhead() manquant")
    if not callable(getattr(win.crop, "set_out_at_playhead", None)):
        problems.append("barre de crop : set_out_at_playhead() manquant")
    for method in ("load", "play", "pause", "toggle_pause", "seek", "seek_relative", "set_volume"):
        if not callable(getattr(win.backend, method, None)):
            problems.append(f"module de lecture : {method}() manquant")
    return problems


def main() -> None:
    smoke, selftest, report, show_version, path, qt_argv = _parse_args(list(sys.argv))

    if show_version:
        print(f"{APP_NAME} {__version__}", flush=True)
        sys.exit(0)

    _setup_frozen_runtime()

    from ui.main_window import MainWindow
    from ui.style import STYLESHEET

    app = QApplication(qt_argv)
    app.setApplicationName(APP_NAME)
    app.setStyleSheet(STYLESHEET)
    win = MainWindow()
    win.show()
    # Initialise mpv une fois la fenêtre affichée : le winId natif est alors valide.
    win.start_player()
    if path and not selftest:
        win.load_file(os.path.abspath(path))

    if selftest:
        from selfcheck import run_selftest

        code = run_selftest(app, win, os.path.abspath(selftest), report, check_skeleton)
        # Fenêtre fermée avant la sortie : libmpv est arrêté proprement (sinon
        # son thread émet un signal vers un QObject déjà détruit).
        win.close()
        app.processEvents()
        sys.exit(code)

    if smoke:
        def finish() -> None:
            problems = check_skeleton(win)
            if problems:
                print("SMOKE_FAIL: " + " | ".join(problems), flush=True)
                win.close()
                app.exit(2)
            else:
                print("SMOKE_OK: fenêtre principale, zone vidéo, barre de contrôle "
                      "et module de lecture prêts", flush=True)
                win.close()
                app.exit(0)

        QTimer.singleShot(SMOKE_DURATION_MS, finish)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
