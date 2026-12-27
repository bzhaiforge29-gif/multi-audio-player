"""Filmstrip de vignettes pour la barre de crop (sans Qt).

Deux moteurs, comme pour la découpe :

* **ffmpeg CLI** : un seul passage, filtre ``fps`` + ``scale`` et sortie
  ``rawvideo rgb24`` sur stdout -> pas de fichier temporaire ;
* **PyAV** : une image par vignette, décodée après un seek sur l'image-clé
  précédente.

Le résultat est une liste de :class:`ThumbFrame` (largeur, hauteur, pixels
RGB bruts) que l'UI convertit en ``QImage``.
"""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass

from player.cutter import (CancelToken, CutCancelled, CutError,
                           CutterUnavailable, MediaInfo, _has_pyav,
                           find_ffmpeg, probe_media)

DEFAULT_THUMB_COUNT = 12
DEFAULT_THUMB_HEIGHT = 64
_MAX_THUMB_WAIT = 45.0


@dataclass
class ThumbFrame:
    width: int
    height: int
    rgb: bytes

    @property
    def stride(self) -> int:
        return self.width * 3


def _target_width(info: MediaInfo, height: int) -> int:
    if info.width > 0 and info.height > 0:
        ratio = info.width / info.height
    else:
        ratio = 16 / 9
    width = int(round(height * ratio))
    width = max(2, width - (width % 2))  # largeur paire (sous-échantillonnage 4:2:0)
    return width


def _check_cancel(cancel: CancelToken | None) -> None:
    if cancel is not None and cancel.is_cancelled():
        raise CutCancelled("Extraction des vignettes annulée")


def _extract_ffmpeg(path: str, info: MediaInfo, count: int, height: int,
                    cancel: CancelToken | None) -> list[ThumbFrame]:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise CutterUnavailable("ffmpeg introuvable")
    width = _target_width(info, height)
    duration = info.duration if info.duration > 0 else float(count)
    rate = max(0.01, count / duration)
    vf = f"fps={rate:.6f},scale={width}:{height}:flags=bilinear"
    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
        "-i", path, "-an", "-sn",
        "-vf", vf, "-frames:v", str(count),
        "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
    ]
    kwargs: dict = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE,
                    "stdin": subprocess.DEVNULL, "timeout": _MAX_THUMB_WAIT}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    _check_cancel(cancel)
    try:
        proc = subprocess.run(cmd, **kwargs)
    except subprocess.TimeoutExpired as exc:
        raise CutError("Extraction des vignettes : délai dépassé") from exc
    except OSError as exc:
        raise CutError(f"Impossible de lancer ffmpeg : {exc}") from exc
    _check_cancel(cancel)
    if proc.returncode != 0:
        tail = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()
        raise CutError("Vignettes impossibles : " + (tail[-1][:200] if tail else "échec ffmpeg"))
    frame_size = width * height * 3
    data = proc.stdout or b""
    frames: list[ThumbFrame] = []
    for offset in range(0, len(data) - frame_size + 1, frame_size):
        frames.append(ThumbFrame(width, height, data[offset:offset + frame_size]))
    return frames[:count]


def _extract_pyav(path: str, info: MediaInfo, count: int, height: int,
                  cancel: CancelToken | None) -> list[ThumbFrame]:
    try:
        import av  # type: ignore
    except Exception as exc:  # pragma: no cover
        raise CutterUnavailable("Le paquet Python « av » (PyAV) n'est pas installé.") from exc
    width = _target_width(info, height)
    frames: list[ThumbFrame] = []
    duration = info.duration if info.duration > 0 else 0.0
    try:
        with av.open(path) as container:
            if not container.streams.video:
                raise CutError("Aucune piste vidéo pour les vignettes")
            stream = container.streams.video[0]
            if duration <= 0 and stream.frames and stream.average_rate:
                duration = float(stream.frames) / float(stream.average_rate)
            if duration <= 0:
                duration = float(count)
            for index in range(count):
                _check_cancel(cancel)
                target = (index + 0.5) * duration / count
                try:
                    container.seek(int(max(0.0, target) * av.time_base), backward=True, any_frame=False)
                except Exception:
                    pass
                chosen = None
                for frame in container.decode(stream):
                    t = frame.time
                    if t is None:
                        continue
                    if t >= target - 1e-3:
                        chosen = frame
                        break
                if chosen is None:
                    break
                reformatted = chosen.reformat(width=width, height=height, format="rgb24")
                plane = reformatted.planes[0]
                row_size = plane.line_size
                raw = bytes(plane)
                needed = width * 3
                if row_size == needed:
                    pixels = raw[:needed * height]
                else:
                    pixels = b"".join(raw[i * row_size:i * row_size + needed] for i in range(height))
                frames.append(ThumbFrame(width, height, pixels))
    except CutCancelled:
        raise
    except CutError:
        raise
    except Exception as exc:
        raise CutError(f"Vignettes impossibles (PyAV) : {exc}") from exc
    return frames


def extract_thumbnails(path: str, count: int = DEFAULT_THUMB_COUNT,
                       height: int = DEFAULT_THUMB_HEIGHT, *,
                       engine: str = "auto", cancel: CancelToken | None = None,
                       info: MediaInfo | None = None) -> list[ThumbFrame]:
    """Extrait ``count`` vignettes réparties sur la durée de ``path``.

    Ne lève jamais d'exception pour un fichier sans piste vidéo : renvoie une
    liste vide (la barre de crop se rabat alors sur un fond uni).
    """
    if not path or not os.path.isfile(path):
        return []
    count = max(1, min(int(count), 60))
    height = max(16, min(int(height), 240))
    try:
        media = info or probe_media(path)
    except Exception:
        return []
    if media.duration <= 0 and not media.has_video:
        return []
    engines = ([engine] if engine != "auto"
               else (["ffmpeg"] if find_ffmpeg() else []) + (["pyav"] if _has_pyav() else []))
    for name in engines:
        try:
            if name == "ffmpeg":
                frames = _extract_ffmpeg(path, media, count, height, cancel)
            elif name == "pyav":
                frames = _extract_pyav(path, media, count, height, cancel)
            else:
                continue
            if frames:
                return frames
        except CutCancelled:
            raise
        except Exception:
            if engine != "auto":
                raise
            continue
    return []
