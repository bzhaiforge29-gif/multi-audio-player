"""Tests du glassmorphisme (ui.glass) et du backdrop Windows (ui.backdrop).

Exécutables sans écran (``QT_QPA_PLATFORM=offscreen``) et sans Windows :
les appels ``dwmapi`` sont simulés par un faux objet ``api``.
"""
from __future__ import annotations

import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from PySide6.QtCore import QRect, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

import ui.backdrop as backdrop  # noqa: E402
import ui.glass as glass  # noqa: E402
from ui.backdrop import (DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_MAINWINDOW,  # noqa: E402
                         DWMSBT_TRANSIENTWINDOW, BackdropMode,
                         apply_dwm_backdrop, backdrop_material, choose_backdrop,
                         glass_enabled, install_window_backdrop, preferred_mode,
                         supports_native_backdrop)
from ui.glass import (FROST_FPS, GLASS_CARD, GLASS_CARD_ACTIVE, GLASS_DROP,  # noqa: E402
                      GLASS_OVERLAY, GLASS_PALETTES, GLASS_PANEL,
                      AuroraBackdrop, GlassController, GlassPalette,
                      GlassSurface, VideoFrost, frosted_image, paint_glass)
from ui.style import GLASS_TOKENS, STYLESHEET  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


# --------------------------------------------------------------------------- #
#  Palette / DA
# --------------------------------------------------------------------------- #
def test_all_palettes_respect_da_bounds():
    for name, pal in GLASS_PALETTES.items():
        assert 0.15 <= pal.fill_alpha <= 0.25, name
        assert pal.border_width == 1.0, name
        assert pal.radius > 0, name
        assert 0.0 < pal.border_alpha <= 1.0, name
    assert GLASS_CARD.fill_alpha == pytest.approx(0.16)
    assert GLASS_PANEL.fill_alpha == pytest.approx(0.18)
    assert GLASS_OVERLAY.fill_alpha == pytest.approx(0.24)


def test_palette_rejects_out_of_spec_values():
    with pytest.raises(ValueError):
        GlassPalette(fill_alpha=0.05).validate()
    with pytest.raises(ValueError):
        GlassPalette(fill_alpha=0.60).validate()
    with pytest.raises(ValueError):
        GlassPalette(border_width=3.0).validate()
    with pytest.raises(ValueError):
        GlassPalette(radius=0.0).validate()


def test_style_tokens_expose_glass_source_of_truth():
    assert GLASS_TOKENS["overlay_alpha"] == GLASS_OVERLAY.fill_alpha
    assert GLASS_TOKENS["border_width_px"] == 1
    assert "rgba(" in STYLESHEET
    # le fond de fenêtre n'est plus un aplat QSS : il est peint par ui.glass
    assert "QMainWindow { background: transparent" in STYLESHEET


# --------------------------------------------------------------------------- #
#  Décision de backdrop (Windows 11 natif vs verre applicatif)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("build,is_windows,expected", [
    (22621, True, True),
    (26100, True, True),
    (22620, True, False),     # 22H1 : pas de DWMWA_SYSTEMBACKDROP_TYPE
    (19045, True, False),     # Windows 10
    (22631, False, False),    # pas Windows
    (None, False, False),
])
def test_supports_native_backdrop(build, is_windows, expected):
    assert supports_native_backdrop(build, is_windows) is expected


def test_choose_backdrop_matrix():
    # Hors Windows ou build trop ancien -> verre applicatif
    assert choose_backdrop(None, is_windows=False) is BackdropMode.IN_APP_GLASS
    assert choose_backdrop(19045, is_windows=True) is BackdropMode.IN_APP_GLASS
    # Win11 22H2+ sans surface native -> backdrop DWM demandé
    assert choose_backdrop(22621, is_windows=True) is BackdropMode.NATIVE_ACRYLIC
    assert (choose_backdrop(22621, is_windows=True, prefer=BackdropMode.NATIVE_MICA)
            is BackdropMode.NATIVE_MICA)
    # Fenêtre hébergeant le HWND vidéo (--wid mpv) -> jamais de translucidité DWM
    assert (choose_backdrop(22621, is_windows=True, has_native_child=True)
            is BackdropMode.IN_APP_GLASS)


def test_backdrop_material_mapping():
    assert backdrop_material(BackdropMode.NATIVE_ACRYLIC) == DWMSBT_TRANSIENTWINDOW
    assert backdrop_material(BackdropMode.NATIVE_MICA) == DWMSBT_MAINWINDOW


class FakeDwmApi:
    def __init__(self, hr=0, raise_on_set=None):
        self.hr = hr
        self.raise_on_set = raise_on_set
        self.calls: list[tuple[int, int, int]] = []
        self.frames = 0

    def set_attribute(self, hwnd, attr, value):
        if self.raise_on_set is not None:
            raise self.raise_on_set
        self.calls.append((hwnd, attr, value))
        return self.hr if attr == DWMWA_SYSTEMBACKDROP_TYPE else 0

    def extend_frame(self, hwnd):
        self.frames += 1
        return 0


class FakeWindow:
    def __init__(self):
        self.updates = 0

    def winId(self):
        return 0x1234

    def update(self):
        self.updates += 1

    def installEventFilter(self, f):
        pass


def test_apply_dwm_backdrop_success_sets_acrylic():
    api = FakeDwmApi(hr=0)
    res = apply_dwm_backdrop(0x1234, api, BackdropMode.NATIVE_ACRYLIC)
    assert res.applied and res.mode is BackdropMode.NATIVE_ACRYLIC
    assert (0x1234, DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_TRANSIENTWINDOW) in api.calls
    assert api.frames == 1


def test_apply_dwm_backdrop_hr_failure_falls_back_to_glass():
    api = FakeDwmApi(hr=-2147024894)          # E_FAIL-ish
    res = apply_dwm_backdrop(0x1234, api, BackdropMode.NATIVE_ACRYLIC)
    assert res.mode is BackdropMode.IN_APP_GLASS
    assert res.applied is False
    assert "HRESULT" in res.detail


def test_apply_dwm_backdrop_exception_falls_back_to_glass():
    api = FakeDwmApi(raise_on_set=OSError("pas de dwmapi"))
    res = apply_dwm_backdrop(0x1234, api, BackdropMode.NATIVE_ACRYLIC)
    assert res.mode is BackdropMode.IN_APP_GLASS
    assert res.applied is False
    assert "dwmapi" in res.detail


def test_apply_dwm_backdrop_rejects_in_app_mode():
    api = FakeDwmApi()
    res = apply_dwm_backdrop(0x1234, api, BackdropMode.IN_APP_GLASS)
    assert res.mode is BackdropMode.IN_APP_GLASS and not res.applied
    assert api.calls == []


def test_install_native_on_win11_25h2(monkeypatch):
    monkeypatch.setattr(backdrop, "windows_build", lambda: 26100)
    api = FakeDwmApi(hr=0)
    res = install_window_backdrop(FakeWindow(), has_native_child=False,
                                  prefer=BackdropMode.NATIVE_ACRYLIC, enabled=True, api=api)
    assert res.applied and res.mode is BackdropMode.NATIVE_ACRYLIC
    assert res.build == 26100


def test_install_with_video_child_keeps_glass_and_never_sets_backdrop(monkeypatch):
    monkeypatch.setattr(backdrop, "windows_build", lambda: 26100)
    api = FakeDwmApi(hr=0)
    res = install_window_backdrop(FakeWindow(), has_native_child=True,
                                  prefer=BackdropMode.NATIVE_ACRYLIC, enabled=True, api=api)
    assert res.mode is BackdropMode.IN_APP_GLASS and not res.applied
    # seuls des réglages cosmétiques sont posés, jamais SYSTEMBACKDROP_TYPE
    assert all(attr != DWMWA_SYSTEMBACKDROP_TYPE for _, attr, _ in api.calls)


def test_install_off_windows_falls_back_to_glass(monkeypatch):
    monkeypatch.setattr(backdrop, "windows_build", lambda: None)
    res = install_window_backdrop(FakeWindow(), enabled=True, api=FakeDwmApi())
    assert res.mode is BackdropMode.IN_APP_GLASS and not res.applied
    assert "indisponible" in res.detail


def test_env_switches(monkeypatch):
    monkeypatch.delenv("MULTIAUDIO_GLASS", raising=False)
    monkeypatch.delenv("MULTIAUDIO_BACKDROP", raising=False)
    assert glass_enabled() is True
    assert preferred_mode() is BackdropMode.NATIVE_ACRYLIC

    for off in ("0", "off", "false", "NO"):
        monkeypatch.setenv("MULTIAUDIO_GLASS", off)
        assert glass_enabled() is False
    monkeypatch.setenv("MULTIAUDIO_GLASS", "1")
    assert glass_enabled() is True

    monkeypatch.setenv("MULTIAUDIO_BACKDROP", "mica")
    assert preferred_mode() is BackdropMode.NATIVE_MICA
    monkeypatch.setenv("MULTIAUDIO_BACKDROP", "off")
    assert preferred_mode() is BackdropMode.DISABLED
    monkeypatch.setenv("MULTIAUDIO_BACKDROP", "auto")
    assert preferred_mode() is BackdropMode.NATIVE_ACRYLIC


def test_glass_disabled_returns_disabled_without_dwm(monkeypatch):
    monkeypatch.setenv("MULTIAUDIO_GLASS", "0")
    api = FakeDwmApi(hr=0)
    res = install_window_backdrop(FakeWindow(), has_native_child=False, api=api)
    assert res.mode is BackdropMode.DISABLED and not res.applied
    assert api.calls == []


def test_backdrop_off_returns_disabled(monkeypatch):
    monkeypatch.delenv("MULTIAUDIO_GLASS", raising=False)
    monkeypatch.setenv("MULTIAUDIO_BACKDROP", "off")
    api = FakeDwmApi(hr=0)
    res = install_window_backdrop(FakeWindow(), api=api)
    assert res.mode is BackdropMode.DISABLED and api.calls == []


# --------------------------------------------------------------------------- #
#  Flou léger (l'équivalent de backdrop-filter: blur())
# --------------------------------------------------------------------------- #
def _checkerboard(w: int, h: int, cell: int = 8) -> QImage:
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(0, 0, 0))
    p = QPainter(img)
    for y in range(0, h, cell):
        for x in range(0, w, cell):
            if ((x // cell) + (y // cell)) % 2 == 0:
                p.fillRect(x, y, cell, cell, QColor(255, 255, 255))
    p.end()
    return img


def _edge_energy(img: QImage) -> float:
    total = 0.0
    for y in range(1, img.height()):
        for x in range(1, img.width()):
            a = QColor(img.pixel(x, y)).lightness()
            b = QColor(img.pixel(x - 1, y - 1)).lightness()
            total += abs(a - b)
    return total / max(1, img.width() * img.height())


def test_frosted_image_keeps_size_and_reduces_high_frequencies():
    src = _checkerboard(96, 48, 8)
    out = frosted_image(src, scale=8, radius=2.0)
    assert (out.width(), out.height()) == (src.width(), src.height())
    sharp, blurred = _edge_energy(src), _edge_energy(out)
    assert blurred < sharp * 0.5, (sharp, blurred)
    # le flou garde de l'information de couleur : l'image n'est pas unie
    colors = {QColor(out.pixel(x, y)).lightness() for y in range(8, 40, 4) for x in range(8, 88, 4)}
    assert len(colors) > 5


def test_frosted_image_cost_stays_tiny():
    """Une bande de 900x110 (barre de contrôle 1080p) se floute en < 10 ms."""
    src = _checkerboard(900, 110, 12)
    frosted_image(src, scale=12, radius=2.0)        # chauffe
    timings = []
    for _ in range(10):
        t0 = time.perf_counter()
        frosted_image(src, scale=12, radius=2.0)
        timings.append((time.perf_counter() - t0) * 1000.0)
    avg = sum(timings) / len(timings)
    print(f"frosted_image(900x110, scale=12): avg {avg:.2f} ms, max {max(timings):.2f} ms")
    assert avg < 10.0, avg


def test_frosted_image_empty_input():
    assert frosted_image(QImage()).isNull()


# --------------------------------------------------------------------------- #
#  Peinture du verre
# --------------------------------------------------------------------------- #
def _paint_panel(palette: GlassPalette, w: int = 240, h: int = 120,
                 frost: QImage | None = None) -> QImage:
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(0, 0, 0, 0))
    p = QPainter(img)
    paint_glass(p, QRectF(8, 8, w - 16, h - 16), palette, frost=frost)
    p.end()
    return img


def test_paint_glass_is_translucent_rounded_and_bordered():
    img = _paint_panel(GLASS_PANEL)
    center = img.pixelColor(120, 60)
    border = img.pixelColor(120, 9)       # juste sur le trait 1 px
    corner = img.pixelColor(9, 9)         # hors rayon -> vide
    assert 30 <= center.alpha() <= 90, center.alpha()      # alpha 0.18 -> ~46
    assert center.alpha() < 255
    assert border.alpha() > center.alpha()                 # bordure claire visible
    assert corner.alpha() < 40                             # coins arrondis
    assert center.blue() > center.red()                    # teinte violette froide
    # transparence réelle : le fond n'est jamais opaque
    assert center.alpha() < 255


def test_paint_glass_draws_frost_under_tint():
    frost = QImage(240, 120, QImage.Format.Format_ARGB32_Premultiplied)
    frost.fill(QColor(0, 200, 40))            # vert vif
    with_frost = _paint_panel(GLASS_PANEL, frost=frost)
    without = _paint_panel(GLASS_PANEL)
    c0 = without.pixelColor(120, 60)
    c1 = with_frost.pixelColor(120, 60)
    assert c1.green() > c0.green() + 40, (c0.getRgb(), c1.getRgb())
    # le voile flou reste partiellement transparent (la vidéo dessous compte)
    assert 180 <= c1.alpha() < 250, c1.alpha()


def test_frost_alpha_is_light_not_heavy():
    # le verre ajoute ~0.18 d'opacité sur le flou : le fond reste visible
    img = _paint_panel(GLASS_OVERLAY)
    a = img.pixelColor(120, 60).alpha() / 255.0
    assert 0.15 <= a <= 0.40, a


def test_glass_surface_caches_its_painting(qapp):
    w = GlassSurface(palette=GLASS_PANEL)
    w.resize(200, 90)
    w.show()
    qapp.processEvents()
    w.grab()
    builds = w.cache_builds
    assert builds == 1
    w.grab()
    w.grab()
    assert w.cache_builds == builds            # repaint sans recalcul
    frost = QImage(200, 90, QImage.Format.Format_ARGB32_Premultiplied)
    frost.fill(QColor(10, 120, 200))
    w.set_frost_image(frost)
    w.grab()
    assert w.cache_builds == builds + 1        # nouvelle entrée -> 1 reconstruction
    w.grab()
    assert w.cache_builds == builds + 1
    w.set_palette(GLASS_CARD_ACTIVE)
    w.grab()
    assert w.cache_builds == builds + 2
    w.close()


def test_aurora_base_image_is_cached(qapp):
    win = QWidget()
    win.resize(320, 200)
    aur = AuroraBackdrop(win)
    assert aur.base_builds == 0
    a, b = aur.base_image(), aur.base_image()
    assert a is b and aur.base_builds == 1
    assert aur.frosted() is aur.frosted()
    win.close()


def test_glass_surface_grab_and_frost_assignment(qapp):
    w = GlassSurface(palette=GLASS_PANEL)
    w.resize(220, 100)
    w.show()
    qapp.processEvents()
    plain = w.grab().toImage()
    assert plain.width() > 0 and plain.height() > 0
    frost = QImage(220, 100, QImage.Format.Format_ARGB32_Premultiplied)
    frost.fill(QColor(0, 220, 60))
    w.set_frost_image(frost)
    assert w.frost_image() is frost
    qapp.processEvents()
    frosted = w.grab().toImage()
    mid = (w.width() // 2, w.height() // 2)
    assert frosted.pixelColor(*mid).green() > plain.pixelColor(*mid).green()
    w.close()


def test_glass_surface_disabled_is_opaque(qapp, monkeypatch):
    monkeypatch.setenv("MULTIAUDIO_GLASS", "0")
    w = GlassSurface(palette=GLASS_PANEL)
    w.resize(220, 100)
    w.show()
    qapp.processEvents()
    img = w.grab().toImage()
    c = img.pixelColor(w.width() // 2, w.height() // 2)
    assert c.alpha() == 255          # plus de translucidité
    assert c.lightness() < 60        # thème sombre opaque
    w.close()


def test_drop_card_uses_glass_palette(qapp):
    w = GlassSurface(palette=GLASS_DROP)
    assert w.palette().border_style == "dashed"
    assert w.palette().fill_alpha == pytest.approx(0.20)
    w.close()


# --------------------------------------------------------------------------- #
#  Fond aurore + flou
# --------------------------------------------------------------------------- #
def test_aurora_is_cached_and_sliced(qapp):
    win = QWidget()
    win.resize(400, 300)
    aur = AuroraBackdrop(win)
    a = aur.frosted()
    assert a is not None and (a.width(), a.height()) == (400, 300)
    builds = aur.builds
    assert aur.frosted() is a and aur.builds == builds     # cache
    part = aur.frost_for(QRect(50, 60, 120, 40))
    assert part is not None and (part.width(), part.height()) == (120, 40)
    assert aur.frost_for(QRect(9999, 9999, 10, 10)) is None
    win.close()


# --------------------------------------------------------------------------- #
#  VideoFrost : flou temps réel derrière la barre de contrôle
# --------------------------------------------------------------------------- #
def _host(qapp):
    class Host(QWidget):
        def __init__(self):
            super().__init__()
            self.resize(900, 600)
            self.anchor = QWidget(self)
            self.anchor.setGeometry(0, 0, 900, 600)
            self.panel = GlassSurface(self, palette=GLASS_OVERLAY)
            self.panel.setGeometry(100, 480, 700, 90)
            self.show()
            qapp.processEvents()

        def closeEvent(self, event):  # noqa: N802
            super().closeEvent(event)

    return Host()


def test_video_frost_geometry_and_lifecycle(qapp):
    host = _host(qapp)
    vf = VideoFrost(host.panel, host.anchor, fps=6)
    assert FROST_FPS == 6
    assert 1 <= vf.fps <= 10            # basse fréquence = coût négligeable
    band = vf.capture_band()
    assert band is not None
    # la bande échantillonnée est au-dessus du panneau (coords écran)
    assert band.width() >= 100 and band.height() >= 40

    vf.set_active(True)
    assert vf._timer.isActive()
    vf.set_active(False)
    assert not vf._timer.isActive()
    # à la pause : le timer s'arrête mais le verre reste dépoli
    img = QImage(8, 8, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(200, 100, 50))
    host.panel.set_frost_image(img)
    host.panel.set_frost_image(img)
    vf.set_active(False)
    assert host.panel.frost_image() is not None
    vf.stop()
    assert host.panel.frost_image() is None
    host.close()


def test_video_frost_refresh_costs_little_when_no_screen_capture(qapp):
    """refresh() hors capture réelle (offscreen) ne lève pas et reste rapide."""
    host = _host(qapp)
    vf = VideoFrost(host.panel, host.anchor, fps=6)
    timings = []
    for _ in range(20):
        t0 = time.perf_counter()
        vf.refresh()
        timings.append((time.perf_counter() - t0) * 1000.0)
    avg = sum(timings) / len(timings)
    print(f"VideoFrost.refresh (offscreen): avg {avg:.2f} ms")
    assert avg < 20.0
    host.close()


# --------------------------------------------------------------------------- #
#  Contrôleur
# --------------------------------------------------------------------------- #
def test_controller_installs_glass_and_degraded_mode(qapp, monkeypatch):
    monkeypatch.delenv("MULTIAUDIO_GLASS", raising=False)
    monkeypatch.delenv("MULTIAUDIO_BACKDROP", raising=False)

    host = _host(qapp)
    ctrl = GlassController(host, over_video=[host.panel], over_chrome=[host.panel],
                           video_anchor=host.anchor)
    res = ctrl.install()
    assert res.mode is BackdropMode.IN_APP_GLASS     # hors Windows -> repli verre
    assert ctrl.mode is BackdropMode.IN_APP_GLASS
    assert not ctrl.native_active()
    assert len(ctrl.video_frosts()) == 1
    assert host.panel.frost_image() is not None       # flou d'aurore branché

    ctrl.set_playing(True)
    assert all(vf._timer.isActive() for vf in ctrl.video_frosts())
    ctrl.set_playing(False)
    assert not any(vf._timer.isActive() for vf in ctrl.video_frosts())
    ctrl.shutdown()
    host.close()

    # Mode dégradé : MULTIAUDIO_GLASS=0 -> aucun timer, aucun flou
    monkeypatch.setenv("MULTIAUDIO_GLASS", "0")
    host2 = _host(qapp)
    ctrl2 = GlassController(host2, over_video=[host2.panel], over_chrome=[host2.panel],
                            video_anchor=host2.anchor)
    res2 = ctrl2.install()
    assert res2.mode is BackdropMode.DISABLED
    assert ctrl2.mode is BackdropMode.DISABLED
    assert ctrl2.video_frosts() == []
    ctrl2.set_playing(True)
    assert ctrl2.video_frosts() == []          # zéro timer créé
    ctrl2.shutdown()
    host2.close()


# --------------------------------------------------------------------------- #
#  Fenêtre complète
# --------------------------------------------------------------------------- #
def test_main_window_boots_with_glass(qapp, monkeypatch):
    monkeypatch.delenv("MULTIAUDIO_GLASS", raising=False)
    monkeypatch.delenv("MULTIAUDIO_BACKDROP", raising=False)
    from ui.main_window import MainWindow

    qapp.setStyleSheet(STYLESHEET)
    win = MainWindow()
    win.resize(1120, 680)
    win.show()
    qapp.processEvents()
    win.glass.install()
    qapp.processEvents()

    assert win.glass.mode is BackdropMode.IN_APP_GLASS
    img = win.grab().toImage()
    assert (img.width(), img.height()) == (1120, 680)
    # fond aurore peint : pas un aplat uniforme
    colors = {img.pixel(x, y) for y in range(10, 670, 40) for x in range(10, 1100, 40)}
    assert len(colors) > 50
    # la barre de contrôle et le panneau audio sont des surfaces de verre
    assert isinstance(win.controls, GlassSurface)
    assert isinstance(win.audio_panel, GlassSurface)
    assert win.audio_panel.frost_image() is not None
    win.close()
