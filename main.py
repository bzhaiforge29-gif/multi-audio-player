"""Point d'entrée du lecteur vidéo.

Usage :
    python main.py [FICHIER_VIDEO]   lance le lecteur (ouvre le fichier s'il est fourni)
    python main.py --smoke-test      démarre, vérifie que la fenêtre s'ouvre, quitte

`--smoke-test` est la vérification automatisée « l'application démarre sans
erreur » : elle vaut aussi bien sous Windows 11 que sous Linux (xvfb ou
QT_QPA_PLATFORM=offscreen). Code de sortie 0 si le squelette est en place,
2 sinon (le détail est écrit sur la sortie standard).
"""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from ui.main_window import MainWindow
from ui.style import STYLESHEET

SMOKE_DURATION_MS = 1500


def _parse_args(argv: list[str]) -> tuple[bool, str | None, list[str]]:
    """Sépare nos options des arguments Qt ; retourne (smoke, fichier, argv Qt)."""
    smoke = False
    path: str | None = None
    qt_argv = [argv[0]]
    for arg in argv[1:]:
        if arg == "--smoke-test":
            smoke = True
        elif arg.startswith("-"):
            qt_argv.append(arg)          # options Qt (-platform, -style, ...)
        elif path is None:
            path = arg                   # premier argument positionnel = vidéo
        else:
            qt_argv.append(arg)
    return smoke, path, qt_argv


def check_skeleton(win: MainWindow) -> list[str]:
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
    smoke, path, qt_argv = _parse_args(list(sys.argv))

    app = QApplication(qt_argv)
    app.setApplicationName("MultiAudio Player")
    app.setStyleSheet(STYLESHEET)
    win = MainWindow()
    win.show()
    # Initialise mpv une fois la fenêtre affichée : le winId natif est alors valide.
    win.start_player()
    if path:
        win.load_file(os.path.abspath(path))

    if smoke:
        def finish() -> None:
            problems = check_skeleton(win)
            if problems:
                print("SMOKE_FAIL: " + " | ".join(problems), flush=True)
                app.exit(2)
            else:
                print("SMOKE_OK: fenêtre principale, zone vidéo, barre de contrôle "
                      "et module de lecture prêts", flush=True)
                app.exit(0)

        QTimer.singleShot(SMOKE_DURATION_MS, finish)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
