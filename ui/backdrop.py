"""Arrière-plan translucide natif Windows 11 (DWM) + décision de repli.

L'API documentée ``DwmSetWindowAttribute(hwnd, DWMWA_SYSTEMBACKDROP_TYPE=38)``
(Windows 11 build 22621+) fait dessiner par le compositeur DWM un voile
Acrylic/Mica derrière la fenêtre : coût CPU nul côté application, effet actif
pendant la lecture vidéo.

Contrainte de cette stack (PySide6 + mpv ``--wid``)
---------------------------------------------------
Qt implémente ``WA_TranslucentBackground`` par ``UpdateLayeredWindow``
(``WS_EX_LAYERED``) — voir qtbase ``qwindowsbackingstore.cpp`` — et une
fenêtre ``UpdateLayeredWindow`` ne rend pas ses fenêtres enfants natives. Or
mpv dessine la vidéo dans un HWND enfant (``--wid``) : rendre la fenêtre
principale translucide masquerait la vidéo.

D'où la règle implémentée ici (:func:`choose_backdrop`) : le backdrop natif
n'est demandé que si la fenêtre n'héberge pas de surface native
(``has_native_child=False``). Sinon on reste en verre applicatif
(``ui.glass``) — dégradation propre, sans jamais casser la lecture vidéo.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from enum import Enum

# --- Constantes documentées (dwmapi.h) -------------------------------------
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_SYSTEMBACKDROP_TYPE = 38

DWMSBT_AUTO = 0
DWMSBT_NONE = 1
DWMSBT_MAINWINDOW = 2        # Mica
DWMSBT_TRANSIENTWINDOW = 3   # Desktop Acrylic (flou léger, temps réel)
DWMSBT_TABBEDWINDOW = 4      # variant Mica

DWMWCP_DEFAULT = 0
DWMWCP_DONOTROUND = 1
DWMWCP_ROUND = 2
DWMWCP_ROUNDSMALL = 3

WIN11_BUILD = 22000
WIN11_22H2_BUILD = 22621     # première build avec DWMWA_SYSTEMBACKDROP_TYPE

S_OK = 0


class BackdropMode(str, Enum):
    """Mode de flou d'arrière-plan retenu."""

    NATIVE_ACRYLIC = "native-acrylic"   # DWM Desktop Acrylic (0 % CPU app)
    NATIVE_MICA = "native-mica"         # DWM Mica
    IN_APP_GLASS = "in-app-glass"       # verre applicatif + flou Qt léger
    DISABLED = "disabled"               # verre coupé (MULTIAUDIO_GLASS=0) : thème opaque


#: Variables d'environnement de réglage (documentées dans GLASSMORPHISM.md).
ENV_GLASS = "MULTIAUDIO_GLASS"           # "0" -> thème opaque, aucun flou
ENV_BACKDROP = "MULTIAUDIO_BACKDROP"     # auto | acrylic | mica | off


def glass_enabled() -> bool:
    """Vrai sauf si ``MULTIAUDIO_GLASS=0`` (repli opaque, zéro flou)."""
    import os

    value = os.environ.get(ENV_GLASS, "1").strip().lower()
    return value not in ("0", "off", "false", "no")


def preferred_mode() -> BackdropMode:
    """Mode demandé via ``MULTIAUDIO_BACKDROP`` (défaut : acrylic)."""
    import os

    value = os.environ.get(ENV_BACKDROP, "auto").strip().lower()
    if value == "mica":
        return BackdropMode.NATIVE_MICA
    if value == "off":
        return BackdropMode.DISABLED
    return BackdropMode.NATIVE_ACRYLIC


@dataclass(frozen=True)
class BackdropResult:
    """Résultat d'une tentative d'application du backdrop."""

    mode: BackdropMode
    applied: bool
    detail: str = ""
    build: int | None = None


# --------------------------------------------------------------------------- #
#  Détection + décision (fonctions pures, testables hors Windows)
# --------------------------------------------------------------------------- #
def windows_build() -> int | None:
    """Numéro de build Windows, ou ``None`` hors Windows / si indisponible."""
    if sys.platform != "win32":
        return None
    try:
        return int(sys.getwindowsversion().build)  # type: ignore[attr-defined]
    except Exception:
        return None


def supports_native_backdrop(build: int | None, is_windows: bool | None = None) -> bool:
    """Vrai si ``DWMWA_SYSTEMBACKDROP_TYPE`` (Win11 22H2+) est disponible."""
    if is_windows is None:
        is_windows = sys.platform == "win32"
    if not is_windows or build is None:
        return False
    return build >= WIN11_22H2_BUILD


def choose_backdrop(
    build: int | None,
    *,
    is_windows: bool | None = None,
    has_native_child: bool = False,
    prefer: BackdropMode = BackdropMode.NATIVE_ACRYLIC,
) -> BackdropMode:
    """Choisit le mode de flou sans rien appeler côté OS.

    * Hors Windows, ou build < 22621 → verre applicatif.
    * Fenêtre hébergeant une surface native (HWND vidéo mpv) → verre
      applicatif : rendre la fenêtre translucide masquerait la vidéo.
    * Sinon → backdrop DWM demandé (``prefer``).
    """
    if not supports_native_backdrop(build, is_windows):
        return BackdropMode.IN_APP_GLASS
    if has_native_child:
        return BackdropMode.IN_APP_GLASS
    if prefer in (BackdropMode.NATIVE_ACRYLIC, BackdropMode.NATIVE_MICA):
        return prefer
    return BackdropMode.NATIVE_ACRYLIC


def backdrop_material(mode: BackdropMode) -> int:
    """Constante ``DWM_SYSTEMBACKDROP_TYPE`` associée au mode."""
    return DWMSBT_MAINWINDOW if mode is BackdropMode.NATIVE_MICA else DWMSBT_TRANSIENTWINDOW


# --------------------------------------------------------------------------- #
#  Accès ctypes à dwmapi.dll (instancié seulement sous Windows)
# --------------------------------------------------------------------------- #
class WindowsDwmApi:
    """Enveloppe ctypes minimale de ``dwmapi.dll``."""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self._ct = ctypes
        self._wintypes = wintypes
        try:
            self._dwm = ctypes.WinDLL("dwmapi", use_last_error=True)
        except OSError:                      # pragma: no cover - Windows requis
            self._dwm = ctypes.WinDLL("dwmapi.dll")
        self._dwm.DwmSetWindowAttribute.argtypes = [
            wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
        ]
        self._dwm.DwmSetWindowAttribute.restype = ctypes.c_long
        self._dwm.DwmExtendFrameIntoClientArea.argtypes = [wintypes.HWND, ctypes.c_void_p]
        self._dwm.DwmExtendFrameIntoClientArea.restype = ctypes.c_long

    def set_attribute(self, hwnd: int, attribute: int, value: int) -> int:
        ct = self._ct
        buf = ct.c_int(value)
        hr = self._dwm.DwmSetWindowAttribute(
            self._wintypes.HWND(hwnd), attribute, ct.byref(buf), ct.sizeof(buf)
        )
        return int(hr)

    def extend_frame(self, hwnd: int) -> int:
        """Étend le cadre DWM à toute la zone cliente (marges -1)."""
        ct = self._ct

        class MARGINS(ct.Structure):          # pragma: no cover - Windows requis
            _fields_ = [
                ("left", ct.c_int), ("right", ct.c_int),
                ("top", ct.c_int), ("bottom", ct.c_int),
            ]

        margins = MARGINS(-1, -1, -1, -1)
        hr = self._dwm.DwmExtendFrameIntoClientArea(
            self._wintypes.HWND(hwnd), ct.byref(margins)
        )
        return int(hr)


def apply_dwm_backdrop(
    hwnd: int,
    api,
    mode: BackdropMode = BackdropMode.NATIVE_ACRYLIC,
) -> BackdropResult:
    """Pose le backdrop DWM sur ``hwnd``. N'élève jamais.

    Retourne ``BackdropResult(IN_APP_GLASS, False, <raison>)`` si l'appel
    échoue (HRESULT non nul, exception ctypes) — l'appelant bascule sur le
    verre applicatif.
    """
    if mode not in (BackdropMode.NATIVE_ACRYLIC, BackdropMode.NATIVE_MICA):
        return BackdropResult(BackdropMode.IN_APP_GLASS, False, "mode non natif demandé")
    try:
        hr = api.set_attribute(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, backdrop_material(mode))
    except Exception as exc:                                  # noqa: BLE001
        return BackdropResult(BackdropMode.IN_APP_GLASS, False, f"DwmSetWindowAttribute: {exc!r}")
    if hr != S_OK:
        return BackdropResult(
            BackdropMode.IN_APP_GLASS, False,
            f"DwmSetWindowAttribute(SYSTEMBACKDROP_TYPE) -> HRESULT 0x{hr & 0xFFFFFFFF:08X}",
        )

    notes: list[str] = []
    # Réglages cosmétiques Win11 : barre de titre sombre + coins arrondis.
    for attr, value, label in (
        (DWMWA_USE_IMMERSIVE_DARK_MODE, 1, "dark-mode"),
        (DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND, "coins-arrondis"),
    ):
        try:
            if api.set_attribute(hwnd, attr, value) != S_OK:
                notes.append(label)
        except Exception:                                     # noqa: BLE001
            notes.append(label)
    try:
        if api.extend_frame(hwnd) != S_OK:
            notes.append("extend-frame")
    except Exception:                                         # noqa: BLE001
        notes.append("extend-frame")

    detail = "acrylic DWM (DWMSBT_TRANSIENTWINDOW)" if mode is BackdropMode.NATIVE_ACRYLIC \
        else "mica DWM (DWMSBT_MAINWINDOW)"
    if notes:
        detail += " ; réglages ignorés : " + ", ".join(notes)
    return BackdropResult(mode, True, detail)


def clear_dwm_backdrop(hwnd: int, api) -> bool:
    """Retire le backdrop (retour au fond applicatif)."""
    try:
        return api.set_attribute(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_NONE) == S_OK
    except Exception:                                         # noqa: BLE001
        return False


# --------------------------------------------------------------------------- #
#  Point d'entrée utilisé par l'UI
# --------------------------------------------------------------------------- #
def install_window_backdrop(
    window,
    *,
    has_native_child: bool = False,
    prefer: BackdropMode | None = None,
    enabled: bool | None = None,
    api=None,
) -> BackdropResult:
    """Décide puis applique le backdrop pour ``window`` (QWidget de premier niveau).

    Sur une fenêtre qui héberge la vidéo mpv (``has_native_child=True``) le
    mode est toujours ``IN_APP_GLASS`` : seuls les réglages DWM sûrs (coins
    arrondis, barre sombre) sont posés, la translucidité n'est jamais activée.

    ``MULTIAUDIO_GLASS=0`` ou ``MULTIAUDIO_BACKDROP=off`` → mode ``DISABLED`` :
    aucun appel DWM, thème opaque (repli propre).
    """
    build = windows_build()
    if enabled is None:
        enabled = glass_enabled()
    if prefer is None:
        prefer = preferred_mode()
    if not enabled or prefer is BackdropMode.DISABLED:
        return BackdropResult(BackdropMode.DISABLED, False,
                              "verre désactivé (MULTIAUDIO_GLASS=0)", build)
    # ``windows_build()`` ne renvoie un numéro que sous Windows : sa présence
    # sert aussi de détection (permet de simuler Windows dans les tests).
    mode = choose_backdrop(build, is_windows=build is not None,
                           has_native_child=has_native_child, prefer=prefer)
    if mode is BackdropMode.IN_APP_GLASS:
        detail = ("backdrop natif indisponible (build %s < %d ou hors Windows)"
                  % (build, WIN11_22H2_BUILD)) if build is None or build < WIN11_22H2_BUILD else \
                 "fenêtre hôte d'une surface vidéo native : verre applicatif"
        # Réglages DWM sans translucidité, purement cosmétiques et sûrs.
        if build is not None and build >= WIN11_BUILD:
            try:
                native_api = api or WindowsDwmApi()
                hwnd = int(window.winId())
                native_api.set_attribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND)
                native_api.set_attribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, 1)
            except Exception:                                 # noqa: BLE001
                pass
        return BackdropResult(BackdropMode.IN_APP_GLASS, False, detail, build)

    try:
        native_api = api or WindowsDwmApi()
        hwnd = int(window.winId())
    except Exception as exc:                                  # noqa: BLE001
        return BackdropResult(BackdropMode.IN_APP_GLASS, False, f"dwmapi indisponible : {exc!r}", build)

    result = apply_dwm_backdrop(hwnd, native_api, mode)
    return BackdropResult(result.mode, result.applied, result.detail, build)
