"""Découpe réelle d'un clip ``[start, end]`` : ffmpeg CLI (rapide) ou PyAV (repli pur pip).

Stratégie :

* **ffmpeg CLI** quand un binaire est trouvé (``CROP_FFMPEG``, ``bin/ffmpeg.exe``
  à côté de l'application, ``PATH``, ou paquet ``imageio-ffmpeg``) ;
* sinon **PyAV** (paquet ``av``, roues Windows incluses) qui embarque FFmpeg
  sans binaire externe ;
* dans les deux cas la vidéo est **réencodée** (H.264 + AAC dans un MP4) :
  c'est le seul moyen d'obtenir un début/fin exacts à l'image près, un
  « stream copy » démarrerait sur l'image-clé précédente.

Garanties :

* écriture dans un fichier temporaire ``*.part.<ext>`` puis ``os.replace``
  atomique -> jamais de fichier de sortie tronqué ;
* annulation coopérative via :class:`CancelToken` (le sous-processus ffmpeg
  est tué, le temporaire supprimé) ;
* validation de la durée du clip produit avant de le publier ;
* aucune exception ne remonte pour un cas d'usage normal : tout passe par
  :class:`CutError` / :class:`CutCancelled` avec un message lisible.
"""
from __future__ import annotations

import json
import os
import queue as queue_mod
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass

from player.crop import (DEFAULT_FPS, format_file_stamp, sanitize_fps,
                         snap_to_frame)

SUPPORTED_OUTPUT_EXTS = (".mp4", ".mkv", ".mov", ".m4v")
DEFAULT_OUTPUT_EXT = ".mp4"
DEFAULT_TIMEOUT = 900.0        # 15 min : garde-fou anti-blocage
_FFMPEG_PROGRESS_PERIOD = 0.1  # s : fréquence des lignes « -progress »


class CutError(RuntimeError):
    """Échec de découpe (message destiné à l'utilisateur)."""


class CutCancelled(CutError):
    """Découpe annulée par l'utilisateur."""


class CutterUnavailable(CutError):
    """Ni ffmpeg ni PyAV ne sont disponibles sur la machine."""


# --------------------------------------------------------------------------- #
#  Annulation                                                                 #
# --------------------------------------------------------------------------- #
class CancelToken:
    """Drapeau d'annulation partagé entre l'UI et le moteur de découpe."""

    __slots__ = ("_event",)

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def wait(self, timeout: float) -> bool:
        return self._event.wait(timeout)


# --------------------------------------------------------------------------- #
#  Localisation des binaires                                                  #
# --------------------------------------------------------------------------- #
def _search_dirs() -> list[str]:
    """Dossiers où chercher un binaire ffmpeg/ffprobe embarqué."""
    dirs: list[str] = []
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    dirs.extend([exe_dir, os.path.join(exe_dir, "bin")])
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    dirs.extend([root, os.path.join(root, "bin"), os.path.join(root, "tools"),
                 os.path.join(root, "vendor")])
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.extend([meipass, os.path.join(meipass, "bin")])
    return dirs


def _find_tool(name: str, env_var: str) -> str | None:
    override = os.environ.get(env_var)
    if override and os.path.isfile(override):
        return override
    exe = f"{name}.exe" if os.name == "nt" else name
    for folder in _search_dirs():
        candidate = os.path.join(folder, exe)
        if os.path.isfile(candidate):
            return candidate
    found = shutil.which(name) or shutil.which(exe)
    if found:
        return found
    if name == "ffmpeg":
        try:
            import imageio_ffmpeg  # type: ignore

            candidate = imageio_ffmpeg.get_ffmpeg_exe()
            if candidate and os.path.isfile(candidate):
                return candidate
        except Exception:
            pass
    return None


def find_ffmpeg() -> str | None:
    """Chemin d'un binaire ffmpeg utilisable, sinon ``None``."""
    return _find_tool("ffmpeg", "CROP_FFMPEG")


def find_ffprobe() -> str | None:
    """Chemin d'un binaire ffprobe utilisable, sinon ``None``."""
    ffprobe = _find_tool("ffprobe", "CROP_FFPROBE")
    if ffprobe:
        return ffprobe
    ffmpeg = find_ffmpeg()
    if ffmpeg:
        # ffprobe est en général livré à côté de ffmpeg
        sibling = os.path.join(
            os.path.dirname(ffmpeg),
            "ffprobe.exe" if os.name == "nt" else "ffprobe",
        )
        if os.path.isfile(sibling):
            return sibling
    return None


def _has_pyav() -> bool:
    try:
        import av  # noqa: F401
    except Exception:
        return False
    return True


def available_engines() -> list[str]:
    """Moteurs utilisables, par ordre de préférence."""
    engines: list[str] = []
    if find_ffmpeg():
        engines.append("ffmpeg")
    if _has_pyav():
        engines.append("pyav")
    return engines


def resolve_engine(engine: str = "auto") -> str:
    """Traduit ``auto`` en moteur concret ; lève :class:`CutterUnavailable`."""
    if engine == "auto":
        engines = available_engines()
        if not engines:
            raise CutterUnavailable(
                "Aucun moteur de découpe : installez ffmpeg ou le paquet Python « av ».")
        return engines[0]
    if engine == "ffmpeg" and not find_ffmpeg():
        raise CutterUnavailable("ffmpeg est introuvable (CROP_FFMPEG, bin/ ou PATH).")
    if engine == "pyav" and not _has_pyav():
        raise CutterUnavailable("Le paquet Python « av » (PyAV) n'est pas installé.")
    if engine not in ("ffmpeg", "pyav"):
        raise CutError(f"Moteur de découpe inconnu : {engine!r}")
    return engine


# --------------------------------------------------------------------------- #
#  Sonde média (durée, fps, pistes)                                            #
# --------------------------------------------------------------------------- #
@dataclass
class MediaInfo:
    duration: float = 0.0
    fps: float = DEFAULT_FPS
    width: int = 0
    height: int = 0
    video_codec: str = ""
    audio_codec: str = ""
    has_video: bool = False
    has_audio: bool = False


def _fraction_to_float(text: str | None) -> float | None:
    """Convertit ``"25/1"`` ou ``"30000/1001"`` en float."""
    if not text:
        return None
    try:
        if "/" in text:
            num, den = text.split("/", 1)
            den_f = float(den)
            if den_f == 0:
                return None
            value = float(num) / den_f
        else:
            value = float(text)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _probe_with_ffprobe(path: str, timeout: float = 20.0) -> MediaInfo:
    ffprobe = find_ffprobe()
    if not ffprobe:
        raise CutterUnavailable("ffprobe introuvable")
    cmd = [
        ffprobe, "-v", "error", "-print_format", "json",
        "-show_entries",
        "format=duration:stream=codec_type,codec_name,avg_frame_rate,r_frame_rate,width,height,duration",
        path,
    ]
    kwargs: dict = {"capture_output": True, "timeout": timeout, "stdin": subprocess.DEVNULL}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(cmd, **kwargs)
    if proc.returncode != 0:
        raise CutError(f"ffprobe a échoué sur {os.path.basename(path)}")
    try:
        payload = json.loads(proc.stdout.decode("utf-8", "replace") or "{}")
    except json.JSONDecodeError as exc:
        raise CutError("Sortie ffprobe illisible") from exc

    info = MediaInfo()
    fmt = payload.get("format") or {}
    try:
        info.duration = max(0.0, float(fmt.get("duration") or 0.0))
    except (TypeError, ValueError):
        info.duration = 0.0
    stream_duration = 0.0
    for stream in payload.get("streams") or []:
        kind = stream.get("codec_type")
        if kind == "video" and not info.has_video:
            info.has_video = True
            info.video_codec = str(stream.get("codec_name") or "")
            info.width = int(stream.get("width") or 0)
            info.height = int(stream.get("height") or 0)
            fps = (_fraction_to_float(stream.get("avg_frame_rate"))
                   or _fraction_to_float(stream.get("r_frame_rate")))
            if fps:
                info.fps = sanitize_fps(fps)
            try:
                stream_duration = max(stream_duration, float(stream.get("duration") or 0.0))
            except (TypeError, ValueError):
                pass
        elif kind == "audio" and not info.has_audio:
            info.has_audio = True
            info.audio_codec = str(stream.get("codec_name") or "")
    if info.duration <= 0.0:
        info.duration = stream_duration
    return info


def _probe_with_pyav(path: str) -> MediaInfo:
    try:
        import av  # type: ignore
    except Exception as exc:  # pragma: no cover - dépend de l'environnement
        raise CutterUnavailable("PyAV indisponible") from exc
    try:
        with av.open(path) as container:
            info = MediaInfo()
            if container.duration is not None:
                info.duration = max(0.0, float(container.duration) / av.time_base)
            if container.streams.video:
                vs = container.streams.video[0]
                info.has_video = True
                info.video_codec = vs.codec_context.name or ""
                info.width = int(vs.codec_context.width or 0)
                info.height = int(vs.codec_context.height or 0)
                rate = vs.average_rate or vs.guessed_rate
                if rate:
                    info.fps = sanitize_fps(float(rate))
                if info.duration <= 0.0 and vs.frames and rate:
                    info.duration = float(vs.frames) / float(rate)
            if container.streams.audio:
                info.has_audio = True
                info.audio_codec = container.streams.audio[0].codec_context.name or ""
            return info
    except CutError:
        raise
    except Exception as exc:
        raise CutError(f"Média illisible : {os.path.basename(path)} ({exc})") from exc


def probe_media(path: str, *, prefer: str = "auto") -> MediaInfo:
    """Durée / cadence / pistes d'un fichier. Ne lève jamais pour un fichier
    lisible mais exotique : au pire renvoie des valeurs par défaut."""
    if not path or not os.path.isfile(path):
        raise CutError(f"Fichier introuvable : {path!r}")
    order = ["ffprobe", "pyav"] if prefer == "auto" else [prefer]
    last_error: Exception | None = None
    for backend in order:
        try:
            if backend == "ffprobe":
                return _probe_with_ffprobe(path)
            return _probe_with_pyav(path)
        except Exception as exc:  # on tente le suivant
            last_error = exc
    if last_error is not None:
        raise last_error if isinstance(last_error, CutError) else CutError(str(last_error))
    raise CutError("Aucun outil de sonde disponible (ffprobe ou av).")


# --------------------------------------------------------------------------- #
#  Nommage de sortie                                                           #
# --------------------------------------------------------------------------- #
def _normalize_dst(dst: str) -> str:
    base, ext = os.path.splitext(dst)
    if ext.lower() not in SUPPORTED_OUTPUT_EXTS:
        return base + ext + DEFAULT_OUTPUT_EXT
    return dst


def unique_path(path: str) -> str:
    """``clip.mp4`` -> ``clip_2.mp4``, ``clip_3.mp4``… jusqu'à un nom libre."""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    index = 2
    while True:
        candidate = f"{base}_{index}{ext}"
        if not os.path.exists(candidate):
            return candidate
        index += 1


def default_output_path(src: str, start: float, end: float, out_dir: str | None = None) -> str:
    """``film_cut_00m01s000-00m03s520.mp4`` dans le dossier source (ou ``out_dir``)."""
    stem = os.path.splitext(os.path.basename(src))[0] or "clip"
    folder = out_dir or os.path.dirname(os.path.abspath(src)) or os.getcwd()
    name = f"{stem}_cut_{format_file_stamp(start)}-{format_file_stamp(end)}{DEFAULT_OUTPUT_EXT}"
    return unique_path(os.path.join(folder, name))


def _part_path(dst: str) -> str:
    base, ext = os.path.splitext(dst)
    return f"{base}.part{ext}"


# --------------------------------------------------------------------------- #
#  Résultat                                                                    #
# --------------------------------------------------------------------------- #
@dataclass
class CutResult:
    path: str
    start: float
    end: float
    duration: float
    size_bytes: int
    engine: str
    elapsed: float
    requested_duration: float = 0.0
    source: str = ""

    def to_dict(self) -> dict:
        return {
            "path": self.path, "start": self.start, "end": self.end,
            "duration": self.duration, "size_bytes": self.size_bytes,
            "engine": self.engine, "elapsed": self.elapsed,
            "requested_duration": self.requested_duration, "source": self.source,
        }


# --------------------------------------------------------------------------- #
#  Moteur ffmpeg CLI                                                           #
# --------------------------------------------------------------------------- #
def _subprocess_kwargs() -> dict:
    kwargs: dict = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return kwargs


def _kill_process(proc: subprocess.Popen) -> None:
    """Termine un sous-processus proprement, puis de force s'il résiste."""
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
    except Exception:
        pass
    try:
        proc.wait(timeout=2.0)
        return
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass
    try:
        proc.wait(timeout=2.0)
    except Exception:
        pass


def _pump_lines(stream, sink: "queue_mod.Queue[str | None]") -> None:
    """Thread lecteur : pousse chaque ligne de stdout dans la file, puis ``None``."""
    try:
        for raw in iter(stream.readline, b""):
            sink.put(raw.decode("utf-8", "replace").strip())
    except Exception:
        pass
    finally:
        sink.put(None)


def _build_ffmpeg_cmd(ffmpeg: str, src: str, start: float, duration: float,
                      part: str, info: MediaInfo) -> list[str]:
    ext = os.path.splitext(part)[1].lower()
    cmd = [
        ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
        "-nostats", "-progress", "pipe:1", "-stats_period", str(_FFMPEG_PROGRESS_PERIOD),
        # -ss AVANT -i + réencodage = seek exact (ffmpeg décode et jette
        # l'intervalle entre l'image-clé et la position demandée).
        "-ss", f"{start:.6f}", "-i", src,
        "-t", f"{duration:.6f}",
        "-map", "0:v:0?", "-map", "0:a:0?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p",
        # Cadence constante calée sur la source : normalise les conteneurs
        # exotiques (AVI mpeg4 -> 24 i/s exacts) et fige le nombre d'images.
        "-fps_mode", "cfr", "-r", f"{sanitize_fps(info.fps):.6g}",
        "-c:a", "aac", "-b:a", "160k", "-ac", "2",
        "-avoid_negative_ts", "make_zero",
    ]
    if ext in (".mp4", ".m4v", ".mov"):
        cmd += ["-movflags", "+faststart"]
    cmd += ["-f", "mp4" if ext in (".mp4", ".m4v", ".mov") else "matroska", part]
    return cmd


def _cut_with_ffmpeg(src: str, start: float, end: float, part: str, info: MediaInfo,
                     progress, cancel: CancelToken, timeout: float) -> None:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise CutterUnavailable("ffmpeg introuvable")
    duration = end - start
    cmd = _build_ffmpeg_cmd(ffmpeg, src, start, duration, part, info)
    err_file = None
    try:
        import tempfile

        err_file = tempfile.TemporaryFile()
        proc = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err_file,
            **_subprocess_kwargs(),
        )
    except OSError as exc:
        raise CutError(f"Impossible de lancer ffmpeg : {exc}") from exc

    lines: "queue_mod.Queue[str | None]" = queue_mod.Queue()
    reader = threading.Thread(target=_pump_lines, args=(proc.stdout, lines), daemon=True)
    reader.start()
    deadline = time.monotonic() + max(5.0, timeout)
    finished = False
    last_frac = 0.0
    try:
        while True:
            if cancel.is_cancelled():
                _kill_process(proc)
                raise CutCancelled("Découpe annulée")
            try:
                line = lines.get(timeout=0.1)
            except queue_mod.Empty:
                if proc.poll() is not None:
                    # le thread lecteur peut encore pousser une dernière ligne
                    try:
                        line = lines.get(timeout=0.2)
                    except queue_mod.Empty:
                        break
                else:
                    if time.monotonic() > deadline:
                        _kill_process(proc)
                        raise CutError("ffmpeg ne répond plus (délai dépassé)")
                    continue
            if line is None:
                break
            if line.startswith("out_time_us="):
                raw = line.split("=", 1)[1].strip()
                try:
                    micro = int(raw)
                except ValueError:
                    continue
                if duration > 0:
                    frac = max(0.0, min(0.985, (micro / 1_000_000.0) / duration))
                    if frac > last_frac:
                        last_frac = frac
                        if progress:
                            progress(frac)
            elif line.startswith("progress=end"):
                finished = True
        try:
            returncode = proc.wait(timeout=10.0)
        except subprocess.TimeoutExpired:
            _kill_process(proc)
            raise CutError("ffmpeg n'a pas rendu la main")
    finally:
        try:
            proc.stdout.close()
        except Exception:
            pass
        reader.join(timeout=1.0)

    if cancel.is_cancelled():
        raise CutCancelled("Découpe annulée")

    if returncode != 0:
        message = "échec ffmpeg"
        if err_file is not None:
            try:
                err_file.seek(0)
                tail = err_file.read().decode("utf-8", "replace").strip().splitlines()
                if tail:
                    message = tail[-1][:300]
            except Exception:
                pass
        raise CutError(f"Découpe impossible : {message}")
    if progress:
        progress(0.99)


# --------------------------------------------------------------------------- #
#  Moteur PyAV                                                                 #
# --------------------------------------------------------------------------- #
def _cut_with_pyav(src: str, start: float, end: float, part: str, info: MediaInfo,
                   progress, cancel: CancelToken) -> None:
    try:
        import av  # type: ignore
        from fractions import Fraction
    except Exception as exc:  # pragma: no cover
        raise CutterUnavailable("Le paquet Python « av » (PyAV) n'est pas installé.") from exc

    container = None
    output = None
    try:
        container = av.open(src)
        output = av.open(part, "w", format="mp4")
        v_in = container.streams.video[0] if container.streams.video else None
        a_in = container.streams.audio[0] if container.streams.audio else None
        if v_in is None and a_in is None:
            raise CutError("Le fichier ne contient aucune piste exploitable")

        v_out = None
        if v_in is not None:
            rate = v_in.average_rate or v_in.guessed_rate or Fraction(int(round(info.fps)), 1)
            v_out = output.add_stream("libx264", rate=rate)
            v_out.width = int(v_in.codec_context.width)
            v_out.height = int(v_in.codec_context.height)
            v_out.pix_fmt = "yuv420p"
            v_out.options = {"preset": "veryfast", "crf": "20"}
            if v_out.time_base is None:
                v_out.time_base = v_in.time_base
        a_out = None
        if a_in is not None:
            a_out = output.add_stream("aac", rate=48000)
            a_out.bit_rate = 160_000
            a_out.layout = "stereo"
            if a_out.time_base is None:
                a_out.time_base = Fraction(1, 48000)

        v_tb = v_out.time_base if v_out is not None else v_in.time_base
        a_tb = a_out.time_base if a_out is not None else Fraction(1, 48000)
        v_tb_den = float(v_tb.denominator) / float(v_tb.numerator) if v_tb is not None else 12800.0
        a_tb_den = float(a_tb.denominator) / float(a_tb.numerator) if a_tb is not None else 48000.0

        container.seek(int(max(0.0, start) * av.time_base), backward=True)
        total = max(1e-6, end - start)
        # Tolérances d'entrée : un quart d'image vidéo (pour ne jamais reprendre
        # l'image précédant start) et 1 ms pour l'audio (les trames AAC sont
        # espacées de ~21 ms : au plus une trame est prise avant start, et son
        # pts est ramené à 0 sans doublon possible).
        video_tol = 0.25 / max(1.0, info.fps)
        audio_tol = 0.001
        n_video = 0
        n_audio = 0
        stopped = False
        demux_streams = [s for s in (v_in, a_in) if s is not None]
        last_report = 0.0
        last_video_pts = -1
        last_audio_pts = -1

        for packet in container.demux(*demux_streams):
            if cancel.is_cancelled():
                raise CutCancelled("Découpe annulée")
            is_video = v_in is not None and packet.stream.index == v_in.index
            is_audio = a_in is not None and packet.stream.index == a_in.index
            for frame in packet.decode():
                if cancel.is_cancelled():
                    raise CutCancelled("Découpe annulée")
                t = frame.time
                if t is None:
                    continue
                if is_video:
                    if t < start - video_tol:
                        continue
                    if t >= end - 1e-6:
                        stopped = True
                        break
                    pts = max(0, int(round((t - start) * v_tb_den)))
                    if pts <= last_video_pts:      # jamais deux pts identiques
                        pts = last_video_pts + 1
                    last_video_pts = pts
                    frame.pts = pts
                    frame.time_base = v_tb
                    for out_packet in v_out.encode(frame):
                        output.mux(out_packet)
                    n_video += 1
                elif is_audio:
                    if t < start - audio_tol:
                        continue
                    if t >= end:
                        continue
                    pts = max(0, int(round((t - start) * a_tb_den)))
                    if pts <= last_audio_pts:
                        pts = last_audio_pts + 1
                    last_audio_pts = pts
                    frame.pts = pts
                    frame.time_base = a_tb
                    for out_packet in a_out.encode(frame):
                        output.mux(out_packet)
                    n_audio += 1
                if progress is not None and t >= last_report + 0.2:
                    last_report = t
                    progress(max(0.0, min(0.985, (t - start) / total)))
            if stopped:
                break

        for stream in (v_out, a_out):
            if stream is not None:
                for out_packet in stream.encode():
                    output.mux(out_packet)
        if n_video == 0 and n_audio == 0:
            raise CutError("Aucune image décodée dans la plage demandée")
        output.close()
        output = None
        if progress is not None:
            progress(0.99)
    except CutCancelled:
        raise
    except CutError:
        raise
    except Exception as exc:
        raise CutError(f"Découpe impossible (PyAV) : {exc}") from exc
    finally:
        if output is not None:
            try:
                output.close()
            except Exception:
                pass
        if container is not None:
            try:
                container.close()
            except Exception:
                pass


# --------------------------------------------------------------------------- #
#  API principale                                                              #
# --------------------------------------------------------------------------- #
def _duration_tolerance(fps: float) -> float:
    """Écart toléré entre durée demandée et durée produite (1,5 image + marge audio)."""
    return max(0.08, 1.5 / sanitize_fps(fps) + 0.05)


def cut_clip(src: str, start: float, end: float, out_path: str | None = None, *,
             engine: str = "auto", progress=None, cancel: CancelToken | None = None,
             timeout: float = DEFAULT_TIMEOUT, overwrite: bool = False,
             out_dir: str | None = None) -> CutResult:
    """Découpe ``src`` sur ``[start, end]`` (secondes) et écrit un MP4 H.264/AAC.

    :param out_path: destination ; ``None`` -> à côté de la source, nom horodaté.
    :param engine: ``"auto"`` (ffmpeg puis PyAV), ``"ffmpeg"`` ou ``"pyav"``.
    :param progress: callback appelé avec une fraction 0..1.
    :param cancel: jeton d'annulation coopérative.
    :param overwrite: si faux, un nom libre est choisi plutôt que d'écraser.
    :raises CutCancelled: annulation demandée (aucun fichier laissé).
    :raises CutError: erreur explicite (source, destination, encodage).
    """
    t0 = time.monotonic()
    token = cancel or CancelToken()
    if token.is_cancelled():
        raise CutCancelled("Découpe annulée")

    if not src:
        raise CutError("Aucune vidéo source")
    src = os.path.abspath(src)
    if not os.path.isfile(src):
        raise CutError(f"Fichier source introuvable : {src}")

    info = probe_media(src)
    fps = sanitize_fps(info.fps)
    frame = 1.0 / fps
    total = info.duration if info.duration > 0 else 0.0

    start = max(0.0, float(start))
    end = float(end) if end is not None else total
    if total > 0:
        start = min(start, total)
        end = min(end, total)
    start = snap_to_frame(start, fps)
    end = snap_to_frame(end, fps)
    if total > 0:
        start = min(start, total)
        end = min(end, total)
    if end - start < frame - 1e-6:
        raise CutError("Sélection vide : la fin doit être au moins une image après le début.")

    if out_path and os.path.isdir(out_path):
        raise CutError(f"La destination est un dossier : {out_path}")
    dst = _normalize_dst(os.path.abspath(out_path)) if out_path else default_output_path(src, start, end, out_dir)
    parent = os.path.dirname(dst)
    if not os.path.isdir(parent):
        raise CutError(f"Dossier de destination introuvable : {parent}")
    if os.path.isdir(dst):
        raise CutError(f"La destination est un dossier : {dst}")
    if os.path.exists(dst) and not overwrite:
        dst = unique_path(dst)
    if not os.access(parent, os.W_OK):
        raise CutError(f"Dossier non inscriptible : {parent}")

    chosen = resolve_engine(engine)
    part = _part_path(dst)
    _remove_if_exists(part)

    if progress is not None:
        progress(0.0)

    moved = False
    try:
        if chosen == "ffmpeg":
            _cut_with_ffmpeg(src, start, end, part, info, progress, token, timeout)
        else:
            _cut_with_pyav(src, start, end, part, info, progress, token)

        if token.is_cancelled():
            raise CutCancelled("Découpe annulée")
        if not os.path.isfile(part) or os.path.getsize(part) == 0:
            raise CutError("Le clip produit est vide")

        produced = probe_media(part)
        expected = end - start
        tolerance = _duration_tolerance(fps)
        if produced.duration > 0 and abs(produced.duration - expected) > tolerance:
            raise CutError(
                f"Durée du clip incohérente : {produced.duration:.3f} s au lieu de "
                f"{expected:.3f} s (±{tolerance:.3f} s)")
        if info.has_video and not produced.has_video:
            raise CutError("Le clip produit ne contient aucune piste vidéo")

        try:
            os.replace(part, dst)
            moved = True
        except OSError as exc:
            raise CutError(f"Écriture impossible vers {dst} : {exc}") from exc
    finally:
        if not moved:
            _remove_if_exists(part)

    final = probe_media(dst)
    return CutResult(
        path=dst, start=start, end=end,
        duration=final.duration if final.duration > 0 else end - start,
        size_bytes=os.path.getsize(dst), engine=chosen,
        elapsed=time.monotonic() - t0, requested_duration=end - start, source=src,
    )


def _remove_if_exists(path: str) -> None:
    try:
        if os.path.isfile(path):
            os.remove(path)
    except OSError:
        pass
