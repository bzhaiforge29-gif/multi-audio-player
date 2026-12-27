"""Tests du manifeste de version et des options de l'exécutable publié.

Couvre ce dont dépend la release Windows : ``player/version.py`` (source unique
de la version, comparée au tag par le workflow), l'analyse des options
(``--smoke-test``, ``--selftest``, ``--report``, ``--version``) et l'écriture
du rapport de ``--selftest``.
"""
from __future__ import annotations

import json
import os
import re

import pytest


def test_version_manifest_semver():
    from player.version import APP_NAME, __version__

    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__), __version__
    assert APP_NAME


def test_parse_args_defaults_and_options():
    from main import _parse_args

    smoke, selftest, report, version, path, qt_argv = _parse_args(["main.py"])
    assert (smoke, selftest, report, version, path) == (False, None, None, False, None)
    assert qt_argv == ["main.py"]

    smoke, selftest, report, version, path, qt_argv = _parse_args(
        ["main.py", "--smoke-test", "-reverse"])
    assert smoke is True and path is None
    assert qt_argv == ["main.py", "-reverse"]

    smoke, selftest, report, version, path, qt_argv = _parse_args(
        ["main.py", "--selftest", "clip.mp4", "--report", "rapport.json"])
    assert selftest == "clip.mp4" and report == "rapport.json" and path is None

    smoke, selftest, report, version, path, qt_argv = _parse_args(
        ["main.py", "--version"])
    assert version is True

    # fichier positionnel + option de mode : la vidéo reste le fichier
    smoke, selftest, report, version, path, qt_argv = _parse_args(
        ["main.py", "--smoke-test", "video.mkv"])
    assert smoke is True and path == "video.mkv"


def test_selftest_report_written_and_exit_code(tmp_path):
    import selfcheck

    report = selfcheck.Report()
    report.add("point ok", True, {"x": 1})
    out = tmp_path / "rapport.json"
    code = selfcheck._finish(report, str(out), extra={"video": "clip.mp4"})
    assert code == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["kind"] == "selftest"
    assert payload["checks_total"] == 1 and payload["checks_failed"] == 0
    assert payload["video"] == "clip.mp4"
    from player.version import __version__

    assert payload["app_version"] == __version__

    failing = selfcheck.Report()
    failing.add("point ko", False, {})
    assert selfcheck._finish(failing, str(out)) == 2
    assert json.loads(out.read_text(encoding="utf-8"))["checks_failed"] == 1


def test_selftest_rejects_missing_video(tmp_path):
    """--selftest sur un fichier absent : code 2 et rapport écrit, pas de crash."""
    pytest.importorskip("PySide6")
    import main as entry
    from PySide6.QtWidgets import QApplication

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from ui.main_window import MainWindow

    try:
        app = QApplication.instance() or QApplication([])
        win = MainWindow()
    except Exception as exc:  # libmpv absente
        pytest.skip(f"backend mpv indisponible : {exc}")
    try:
        out = tmp_path / "rapport.json"
        import selfcheck

        code = selfcheck.run_selftest(app, win, str(tmp_path / "absent.mp4"),
                                      str(out), entry.check_skeleton)
        assert code == 2
        payload = json.loads(out.read_text(encoding="utf-8"))
        assert payload["checks_failed"] >= 1
        failed = [c for c in payload["checks"] if c["status"] == "fail"]
        assert any("vidéo de test" in c["item"] for c in failed)
    finally:
        win.close()
