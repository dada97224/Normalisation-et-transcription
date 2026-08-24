"""Sonde FFmpeg, extraction audio, muxage, encapsulage, vignettes."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

import numpy as np
import soundfile as sf

from app.services.accel import (
    hwaccel_input_args,
    nvdec_supported,
    proxy_encoder_args,
    software_proxy_encoder_args,
    video_encoder_args,
)


class FFmpegError(RuntimeError):
    """Échec d'un binaire FFmpeg/FFprobe."""


def _which(name: str) -> str:
    """Trouve ffmpeg/ffprobe même si le PATH du shell n'est pas à jour."""
    found = shutil.which(name)
    if found:
        return found
    home = Path.home()
    extra = [
        home / r"AppData\Local\Microsoft\WinGet\Links" / f"{name}.exe",
        Path(r"C:\ffmpeg\bin") / f"{name}.exe",
    ]
    winget = home / r"AppData\Local\Microsoft\WinGet\Packages"
    if winget.exists():
        extra.extend(winget.glob(f"**/bin/{name}.exe"))
    for candidate in extra:
        if candidate.exists():
            return str(candidate)
    return name


def ffmpeg_bin() -> str:
    from app.config import settings as cfg

    configured = cfg.ffmpeg_bin
    if configured and Path(configured).exists():
        return configured
    return _which("ffmpeg")


def ffprobe_bin() -> str:
    from app.config import settings as cfg

    configured = cfg.ffprobe_bin
    if configured and Path(configured).exists():
        return configured
    return _which("ffprobe")


def run_progress(
    args: list[str],
    duration: float,
    on_tick=None,
    timeout: int = 14400,
) -> None:
    """Lance FFmpeg en publiant l'avancement (out_time) au lieu de tout bufferiser."""
    cmd = list(args)
    if "-progress" not in cmd:
        cmd += ["-progress", "pipe:1", "-nostats"]
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise FFmpegError(
            "FFmpeg est introuvable. Installez-le (winget install Gyan.FFmpeg) "
            "puis relancez le terminal."
        ) from exc
    err_buf: list[str] = []

    def _drain_err() -> None:
        if proc.stderr:
            err_buf.append(proc.stderr.read() or "")

    reader = threading.Thread(target=_drain_err, daemon=True)
    reader.start()
    last_ratio = -1.0
    assert proc.stdout is not None
    try:
        for raw in proc.stdout:
            line = raw.strip()
            if not line.startswith("out_time"):
                continue
            seconds = _parse_out_time(line)
            if seconds is None or duration <= 0:
                continue
            ratio = max(0.0, min(0.99, seconds / duration))
            if on_tick and ratio - last_ratio >= 0.01:
                last_ratio = ratio
                on_tick(ratio)
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise FFmpegError("FFmpeg a dépassé le délai du proxy.") from None
    reader.join(timeout=8)
    if proc.returncode:
        err = (err_buf[0] if err_buf else "").strip()
        raise FFmpegError(err[-4000:] or f"Code de sortie {proc.returncode}")


def _parse_out_time(line: str) -> float | None:
    if line.startswith("out_time_ms="):
        raw = line.split("=", 1)[1].strip()
        if raw in {"", "N/A"}:
            return None
        try:
            return int(raw) / 1_000_000.0
        except ValueError:
            return None
    if line.startswith("out_time="):
        raw = line.split("=", 1)[1].strip()
        if raw in {"", "N/A"}:
            return None
        parts = raw.split(":")
        try:
            if len(parts) == 3:
                return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        except ValueError:
            return None
    return None


def run(args: list[str], timeout: int = 3600, cwd: str | Path | None = None) -> subprocess.CompletedProcess:
    """Lance une commande et lève une erreur lisible en cas d'échec."""
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
            cwd=str(cwd) if cwd else None,
        )
    except FileNotFoundError as exc:
        raise FFmpegError(
            "FFmpeg est introuvable. Installez-le (winget install Gyan.FFmpeg) "
            "puis relancez le terminal."
        ) from exc
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise FFmpegError(err[-4000:] or f"Code de sortie {proc.returncode}")
    return proc


def _probe_flags() -> list[str]:
    """Sonde plus large : rushs ProRes / MXF dont le header est loin."""
    return ["-probesize", "200M", "-analyzeduration", "200M"]


def probe(path: Path) -> dict:
    """Métadonnées durée, pistes vidéo/audio, résolution."""
    proc = run(
        [
            ffprobe_bin(),
            "-v",
            "error",
            *_probe_flags(),
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        timeout=180,
    )
    data = json.loads(proc.stdout or "{}")
    fmt = data.get("format") or {}
    duration = float(fmt.get("duration") or 0)
    width = height = sample_rate = None
    has_video = False
    has_audio = False
    video_codec = pix_fmt = None
    for stream in data.get("streams") or []:
        codec_type = stream.get("codec_type")
        if codec_type == "video" and stream.get("codec_name") != "mjpeg":
            has_video = True
            width = int(stream.get("width") or 0) or width
            height = int(stream.get("height") or 0) or height
            if video_codec is None:
                video_codec = stream.get("codec_name")
                pix_fmt = stream.get("pix_fmt")
        if codec_type == "audio":
            has_audio = True
            sample_rate = int(stream.get("sample_rate") or 0) or sample_rate
    kind = "video" if has_video else "audio"
    if not has_audio:
        raise FFmpegError("Aucune piste audio détectée.")
    return {
        "duration": duration,
        "width": width,
        "height": height,
        "sample_rate": sample_rate,
        "kind": kind,
        "video_codec": video_codec,
        "pix_fmt": pix_fmt,
        "title": Path(fmt.get("filename") or path.name).stem,
    }


# Le <video> HTML ne lit que H.264/VP9/AV1 8-bit 4:2:0, pas ProRes / MXF / 10-bit.
_SAFE_CODEC = {"h264", "vp8", "vp9", "av1", "theora"}
_SAFE_PIX = {"yuv420p", "yuvj420p"}
_SAFE_EXT = {".mp4", ".webm", ".m4v"}
_MAX_DIRECT_PLAY = 800 * 1024 * 1024


def is_browser_playable(meta: dict, path: Path, size: int | None = None) -> bool:
    """True si le fichier source peut aller tel quel dans le lecteur web."""
    if meta.get("kind") != "video":
        return True
    try:
        nbytes = size if size is not None else path.stat().st_size
    except OSError:
        return False
    if nbytes > _MAX_DIRECT_PLAY:
        return False
    if path.suffix.lower() not in _SAFE_EXT:
        return False
    codec = (meta.get("video_codec") or "").lower()
    if codec not in _SAFE_CODEC:
        return False
    pix = (meta.get("pix_fmt") or "yuv420p").lower()
    if pix not in _SAFE_PIX:
        return False
    return True


def make_proxy(
    video: Path,
    dest: Path,
    wav: Path | None = None,
    height: int = 720,
    width: int | None = None,
    src_height: int | None = None,
    duration: float = 0.0,
    codec: str | None = None,
    pix_fmt: str | None = None,
    on_progress=None,
) -> Path:
    """
    Proxy H.264 720p + AAC pour le lecteur.

    HEVC 4:2:0 → NVDEC + scale_cuda + NVENC (RTX à fond).
    HEVC 4:2:2 10-bit (Rext High 10) → décode CPU (NVDEC incompatible) puis
    scale/encode GPU. Barre de progression via -progress.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    out_w, out_h = _proxy_dims(width, src_height or height, height)
    gpu = nvdec_supported(codec, pix_fmt)

    attempts: list[tuple[str, list[str]]] = []
    if gpu:
        attempts.append(("nvdec", _proxy_cmd_nvdec(video, dest, wav, out_w, out_h)))
        attempts.append(("nvenc", _proxy_cmd_nvenc_cpu(video, dest, wav, out_w, out_h)))
    else:
        # 4:2:2 10-bit : NVDEC refuse. Scale 720p puis NVENC — plus rapide
        # qu’uploader le 4K p010 sur le GPU.
        attempts.append(("nvenc", _proxy_cmd_nvenc_cpu(video, dest, wav, out_w, out_h)))
        attempts.append(("cuda-scale", _proxy_cmd_cuda_scale(video, dest, wav, out_w, out_h)))
    attempts.append(("cpu", _proxy_cmd_software(video, dest, wav, out_h)))

    last_err: Exception | None = None
    for label, cmd in attempts:
        dest.unlink(missing_ok=True)
        try:
            def tick(ratio: float, _label=label) -> None:
                if on_progress:
                    on_progress(ratio, _label)

            run_progress(cmd, duration or 0.0, on_tick=tick, timeout=14400)
            if dest.exists() and dest.stat().st_size > 10_000:
                return dest
        except FFmpegError as exc:
            last_err = exc
            dest.unlink(missing_ok=True)
    raise FFmpegError(f"Impossible de créer le proxy de lecture ({last_err}).")


def _proxy_dims(src_w: int | None, src_h: int | None, target_h: int) -> tuple[int, int]:
    h = max(360, int(target_h or 720))
    if src_h and src_h < h:
        h = max(360, int(src_h) // 2 * 2)
    h = h // 2 * 2
    if src_w and src_h:
        w = int(round(src_w / src_h * h / 2.0) * 2)
        return max(2, w), h
    return 1280, h


def _proxy_audio_maps(video: Path, wav: Path | None) -> list[str]:
    args = ["-i", str(video)]
    if wav and wav.exists():
        args += ["-i", str(wav), "-map", "0:v:0", "-map", "1:a:0"]
    else:
        args += ["-map", "0:v:0", "-map", "0:a:0?", "-sn"]
    return args


def _proxy_tail(dest: Path) -> list[str]:
    return [
        *proxy_encoder_args(),
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        str(dest),
    ]


def _proxy_cmd_nvdec(video: Path, dest: Path, wav: Path | None, w: int, h: int) -> list[str]:
    """4:2:0 : décode + scale + encode 100 % GPU."""
    return [
        ffmpeg_bin(),
        "-y",
        "-threads",
        "0",
        *_probe_flags(),
        "-hwaccel",
        "cuda",
        "-hwaccel_output_format",
        "cuda",
        *_proxy_audio_maps(video, wav),
        "-vf",
        f"scale_cuda={w}:{h}:format=nv12",
        *_proxy_tail(dest),
    ]


def _proxy_cmd_cuda_scale(video: Path, dest: Path, wav: Path | None, w: int, h: int) -> list[str]:
    """4:2:2 10-bit : décode CPU, upload, scale_cuda, NVENC."""
    return [
        ffmpeg_bin(),
        "-y",
        "-threads",
        "0",
        *_probe_flags(),
        "-init_hw_device",
        "cuda=cuda:0",
        "-filter_hw_device",
        "cuda",
        *_proxy_audio_maps(video, wav),
        "-vf",
        f"format=p010le,hwupload_cuda,scale_cuda={w}:{h}:format=nv12",
        *_proxy_tail(dest),
    ]


def _proxy_cmd_nvenc_cpu(video: Path, dest: Path, wav: Path | None, w: int, h: int) -> list[str]:
    """Scale CPU → nv12 → NVENC (si l'upload CUDA refuse le 4:2:2)."""
    return [
        ffmpeg_bin(),
        "-y",
        "-threads",
        "0",
        *_probe_flags(),
        *_proxy_audio_maps(video, wav),
        "-vf",
        f"scale={w}:{h}:flags=fast_bilinear,format=nv12",
        *_proxy_tail(dest),
    ]


def _proxy_cmd_software(video: Path, dest: Path, wav: Path | None, h: int) -> list[str]:
    return [
        ffmpeg_bin(),
        "-y",
        "-threads",
        "0",
        *_probe_flags(),
        *_proxy_audio_maps(video, wav),
        "-vf",
        f"scale=-2:{h}:flags=fast_bilinear,format=yuv420p",
        *software_proxy_encoder_args(),
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        str(dest),
    ]


def extract_wav(src: Path, dest: Path, sample_rate: int = 48000) -> Path:
    """Extrait une piste PCM 48 kHz stéréo pour l'analyse et le nivellement."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    run(
        [
            ffmpeg_bin(),
            "-y",
            *_probe_flags(),
            "-i",
            str(src),
            "-vn",
            "-map",
            "0:a:0",
            "-ac",
            "2",
            "-ar",
            str(sample_rate),
            "-c:a",
            "pcm_s16le",
            str(dest),
        ],
        timeout=7200,
    )
    return dest


def waveform_peaks(wav_path: Path, bars: int = 720) -> list[float]:
    """Réduit l'audio à une silhouette pour le lecteur."""
    data, _rate = sf.read(str(wav_path), always_2d=True)
    mono = np.mean(data, axis=1)
    if mono.size == 0:
        return [0.0] * bars
    chunk = max(1, mono.size // bars)
    peaks = []
    for i in range(bars):
        sl = mono[i * chunk : (i + 1) * chunk]
        peaks.append(float(np.max(np.abs(sl))) if sl.size else 0.0)
    peak = max(peaks) or 1.0
    return [round(p / peak, 4) for p in peaks]


def thumbnail(src: Path, dest: Path, at_seconds: float) -> Path | None:
    """Capture une image à un timecode (aucune pour l'audio pur)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        run(
            [
                ffmpeg_bin(),
                "-y",
                *hwaccel_input_args(),
                "-ss",
                f"{max(0.0, at_seconds):.3f}",
                "-i",
                str(src),
                "-frames:v",
                "1",
                "-q:v",
                "3",
                str(dest),
            ]
        )
    except FFmpegError:
        return None
    return dest if dest.exists() else None


def measure_ebur128(path: Path) -> dict:
    """Mesure intégrée EBU R128 (I, LRA, true peak) via FFmpeg."""
    proc = subprocess.run(
        [
            ffmpeg_bin(),
            "-nostats",
            "-i",
            str(path),
            "-filter:a",
            "ebur128=peak=true",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=3600,
    )
    log = (proc.stderr or "") + (proc.stdout or "")
    integrated = _search_float(r"I:\s+(-?[\d.]+)", log)
    lra = _search_float(r"LRA:\s+(-?[\d.]+)", log)
    tp = _search_float(r"Peak:\s+(-?[\d.]+)", log)
    # Le résumé final est souvent en fin de log
    summary = log.split("Summary:")[-1] if "Summary:" in log else log
    integrated = _search_float(r"I:\s+(-?[\d.]+)", summary) or integrated
    lra = _search_float(r"LRA:\s+(-?[\d.]+)", summary) or lra
    tp = _search_float(r"True peak:\s+Target:.*?\n\s+Peak:\s+(-?[\d.]+)", summary) or tp
    if tp is None:
        tp = _search_float(r"Peak:\s+(-?[\d.]+)\s+dBFS", summary)
    return {"integrated_lufs": integrated, "lra": lra, "true_peak": tp}


def _search_float(pattern: str, text: str) -> float | None:
    matches = re.findall(pattern, text)
    if not matches:
        return None
    try:
        return float(matches[-1])
    except ValueError:
        return None


def loudnorm_trim(src: Path, dest: Path, target_i: float, true_peak: float) -> None:
    """Passe loudnorm deux passes pour verrouiller le LUFS intégré (étage 3)."""
    probe_proc = subprocess.run(
        [
            ffmpeg_bin(),
            "-i",
            str(src),
            "-af",
            f"loudnorm=I={target_i}:TP={true_peak}:LRA=11:print_format=json",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=3600,
    )
    log = (probe_proc.stderr or "") + (probe_proc.stdout or "")
    measured = _extract_loudnorm_json(log)
    filt = (
        f"loudnorm=I={target_i}:TP={true_peak}:LRA=11:"
        f"measured_I={measured.get('input_i', target_i)}:"
        f"measured_TP={measured.get('input_tp', true_peak)}:"
        f"measured_LRA={measured.get('input_lra', 11)}:"
        f"measured_thresh={measured.get('input_thresh', -24)}:"
        f"offset={measured.get('target_offset', 0)}:linear=true"
    )
    run(
        [
            ffmpeg_bin(),
            "-y",
            "-i",
            str(src),
            "-af",
            filt,
            str(dest),
        ]
    )


def _extract_loudnorm_json(log: str) -> dict:
    start = log.rfind("{")
    end = log.rfind("}")
    if start < 0 or end < 0:
        return {}
    try:
        return json.loads(log[start : end + 1])
    except json.JSONDecodeError:
        return {}


def mux_replace_audio(
    media: Path,
    audio: Path,
    dest: Path,
    *,
    has_video: bool,
    audio_codec: str,
    audio_bitrate: str,
    sample_rate: int,
    aspect: str,
    width: int | None,
    height: int | None,
) -> None:
    """Remplace l'audio, optionnellement recadre, réencode si besoin."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    vf = _aspect_filter(aspect, width, height)
    args = [ffmpeg_bin(), "-y", *hwaccel_input_args(), "-i", str(media), "-i", str(audio)]
    if has_video:
        args += ["-map", "0:v:0", "-map", "1:a:0", "-shortest"]
        if vf:
            args += ["-vf", vf, *video_encoder_args()]
        else:
            args += ["-c:v", "copy"]
    else:
        args += ["-map", "1:a:0"]
    args += [
        "-c:a",
        audio_codec,
        "-b:a",
        audio_bitrate,
        "-ar",
        str(sample_rate),
        "-movflags",
        "+faststart",
        str(dest),
    ]
    run(args)


def cut_clip(
    src: Path,
    dest: Path,
    start: float,
    end: float,
    *,
    has_video: bool,
    audio_codec: str,
    audio_bitrate: str,
    aspect: str,
    width: int | None,
    height: int | None,
) -> None:
    """Coupe un extraits [start, end] avec recadrage optionnel."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    duration = max(0.2, end - start)
    vf = _aspect_filter(aspect, width, height)
    args = [
        ffmpeg_bin(),
        "-y",
        *hwaccel_input_args(),
        "-ss",
        f"{start:.3f}",
        "-i",
        str(src),
        "-t",
        f"{duration:.3f}",
    ]
    if has_video and vf:
        args += ["-vf", vf, *video_encoder_args()]
    elif has_video:
        args += video_encoder_args()
    args += [
        "-c:a",
        audio_codec,
        "-b:a",
        audio_bitrate,
        "-movflags",
        "+faststart",
        str(dest),
    ]
    run(args)


def extract_clip_keep_frame(
    video: Path,
    audio: Path,
    dest: Path,
    start: float,
    end: float,
    *,
    audio_codec: str,
    audio_bitrate: str,
    sample_rate: int,
) -> None:
    """Coupe la plage en gardant le cadrage original + audio nivelé."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    duration = max(0.2, end - start)
    pre = min(2.0, max(0.0, start))
    in_ss = start - pre
    run(
        [
            ffmpeg_bin(),
            "-y",
            *hwaccel_input_args(),
            "-ss",
            f"{in_ss:.3f}",
            "-i",
            str(video),
            "-ss",
            f"{start:.3f}",
            "-i",
            str(audio),
            "-filter_complex",
            f"[0:v]trim=start={pre:.3f}:duration={duration:.3f},setpts=PTS-STARTPTS[v]",
            "-map",
            "[v]",
            "-map",
            "1:a:0",
            "-t",
            f"{duration:.3f}",
            *video_encoder_args(),
            "-c:a",
            audio_codec,
            "-b:a",
            audio_bitrate,
            "-ar",
            str(sample_rate),
            "-shortest",
            "-movflags",
            "+faststart",
            str(dest),
        ]
    )


def scale_916(src: Path, dest: Path) -> None:
    """Crop centré 9:16 (repli si aucun visage)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    run(
        [
            ffmpeg_bin(),
            "-y",
            *hwaccel_input_args(),
            "-i",
            str(src),
            "-vf",
            "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
            *video_encoder_args(),
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(dest),
        ]
    )


def render_speaker_shots(src: Path, shots: list[dict], dest: Path) -> None:
    """Crop 9:16 : suivi fluide dans un plan, cut franc au changement de locuteur."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not shots:
        scale_916(src, dest)
        return
    if shots and "t" in shots[0]:
        _render_crop_keys(src, shots, dest)
        return
    if len(shots) == 1:
        s = shots[0]
        vf = f"crop={s['w']}:{s['h']}:{s['x']}:{s['y']},scale=1080:1920"
        run(
            [
                ffmpeg_bin(),
                "-y",
                *hwaccel_input_args(),
                "-i",
                str(src),
                "-vf",
                vf,
                *video_encoder_args(),
                "-c:a",
                "copy",
                "-movflags",
                "+faststart",
                str(dest),
            ]
        )
        return
    filters = []
    labels = []
    for i, s in enumerate(shots):
        filters.append(
            f"[0:v]trim=start={s['start']:.3f}:end={s['end']:.3f},setpts=PTS-STARTPTS,"
            f"crop={s['w']}:{s['h']}:{s['x']}:{s['y']},scale=1080:1920[v{i}]"
        )
        labels.append(f"[v{i}]")
    filters.append(f"{''.join(labels)}concat=n={len(shots)}:v=1:a=0[vout]")
    run(
        [
            ffmpeg_bin(),
            "-y",
            *hwaccel_input_args(),
            "-i",
            str(src),
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[vout]",
            "-map",
            "0:a:0",
            *video_encoder_args(),
            "-c:a",
            "copy",
            "-shortest",
            "-movflags",
            "+faststart",
            str(dest),
        ]
    )


def _render_crop_keys(src: Path, keys: list[dict], dest: Path) -> None:
    """Crop interpolé entre clés (fluide) ; cut franc seulement sur jump."""
    cleaned = _dedupe_keys(keys)
    if not cleaned:
        scale_916(src, dest)
        return
    segs = _keys_to_lerp_segs(cleaned)
    if not segs:
        scale_916(src, dest)
        return
    if len(segs) == 1 and abs(segs[0]["x0"] - segs[0]["x1"]) < 2 and abs(segs[0]["y0"] - segs[0]["y1"]) < 2:
        s = segs[0]
        vf = f"crop={s['w']}:{s['h']}:{int(s['x0'])}:{int(s['y0'])},scale=1080:1920"
        run(
            [
                ffmpeg_bin(),
                "-y",
                *hwaccel_input_args(),
                "-i",
                str(src),
                "-vf",
                vf,
                *video_encoder_args(),
                "-c:a",
                "copy",
                "-movflags",
                "+faststart",
                str(dest),
            ]
        )
        return
    script = dest.parent / f"{dest.stem}_fc.txt"
    filters: list[str] = []
    labels: list[str] = []
    for i, s in enumerate(segs):
        dur = max(0.02, float(s["end"]) - float(s["start"]))
        x_expr = f"trunc(({s['x0']:.2f}+({s['x1']:.2f}-({s['x0']:.2f}))*t/{dur:.4f})/2)*2"
        y_expr = f"trunc(({s['y0']:.2f}+({s['y1']:.2f}-({s['y0']:.2f}))*t/{dur:.4f})/2)*2"
        filters.append(
            f"[0:v]trim=start={s['start']:.3f}:end={s['end']:.3f},setpts=PTS-STARTPTS,"
            f"crop={int(s['w'])}:{int(s['h'])}:{x_expr}:{y_expr},scale=1080:1920[v{i}]"
        )
        labels.append(f"[v{i}]")
    filters.append(f"{''.join(labels)}concat=n={len(segs)}:v=1:a=0[vout]")
    script.write_text(";\n".join(filters) + "\n", encoding="utf-8")
    try:
        run(
            [
                ffmpeg_bin(),
                "-y",
                *hwaccel_input_args(),
                "-i",
                str(src.resolve()),
                "-filter_complex_script",
                script.name,
                "-map",
                "[vout]",
                "-map",
                "0:a:0",
                *video_encoder_args(),
                "-c:a",
                "copy",
                "-shortest",
                "-movflags",
                "+faststart",
                str(dest.name),
            ],
            cwd=dest.parent,
        )
    except FFmpegError:
        static = _keys_to_jump_shots(cleaned)
        if static:
            render_speaker_shots(src, static, dest)
        else:
            scale_916(src, dest)
    finally:
        script.unlink(missing_ok=True)


def _keys_to_lerp_segs(keys: list[dict]) -> list[dict]:
    """Découpe le chemin en morceaux interpolés ; un jump = nouveau plan, sans lerp."""
    if not keys:
        return []
    runs: list[list[dict]] = [[keys[0]]]
    for k in keys[1:]:
        prev = runs[-1][-1]
        if k.get("jump") or k["w"] != prev["w"] or k["h"] != prev["h"]:
            runs.append([k])
        else:
            runs[-1].append(k)
    segs: list[dict] = []
    for r_i, run in enumerate(runs):
        end_limit = float(runs[r_i + 1][0]["t"]) if r_i + 1 < len(runs) else float(run[-1]["t"])
        if len(run) == 1:
            segs.append(
                {
                    "start": float(run[0]["t"]),
                    "end": max(end_limit, float(run[0]["t"]) + 0.04),
                    "x0": float(run[0]["x"]),
                    "y0": float(run[0]["y"]),
                    "x1": float(run[0]["x"]),
                    "y1": float(run[0]["y"]),
                    "w": int(run[0]["w"]),
                    "h": int(run[0]["h"]),
                }
            )
            continue
        for i in range(len(run) - 1):
            a, b = run[i], run[i + 1]
            segs.append(
                {
                    "start": float(a["t"]),
                    "end": float(b["t"]),
                    "x0": float(a["x"]),
                    "y0": float(a["y"]),
                    "x1": float(b["x"]),
                    "y1": float(b["y"]),
                    "w": int(a["w"]),
                    "h": int(a["h"]),
                }
            )
        if end_limit > float(run[-1]["t"]) + 0.02:
            last = run[-1]
            segs.append(
                {
                    "start": float(last["t"]),
                    "end": end_limit,
                    "x0": float(last["x"]),
                    "y0": float(last["y"]),
                    "x1": float(last["x"]),
                    "y1": float(last["y"]),
                    "w": int(last["w"]),
                    "h": int(last["h"]),
                }
            )
    return [s for s in segs if s["end"] - s["start"] >= 0.02]


def _keys_to_jump_shots(keys: list[dict]) -> list[dict]:
    """Repli : un crop fixe par plan / locuteur si sendcmd n'est pas dispo."""
    if not keys:
        return []
    shots: list[dict] = []
    start = keys[0]
    for k in keys[1:]:
        if k.get("jump"):
            shots.append(
                {
                    "start": float(start["t"]),
                    "end": float(k["t"]),
                    "x": int(start["x"]),
                    "y": int(start["y"]),
                    "w": int(start["w"]),
                    "h": int(start["h"]),
                }
            )
            start = k
    end_t = float(keys[-1]["t"])
    if end_t > float(start["t"]) + 0.05:
        shots.append(
            {
                "start": float(start["t"]),
                "end": end_t,
                "x": int(start["x"]),
                "y": int(start["y"]),
                "w": int(start["w"]),
                "h": int(start["h"]),
            }
        )
    return [s for s in shots if s["end"] - s["start"] >= 0.08]


def _dedupe_keys(keys: list[dict]) -> list[dict]:
    out: list[dict] = []
    for k in keys:
        cur = {
            "t": round(float(k["t"]), 3),
            "x": int(k["x"]),
            "y": int(k["y"]),
            "w": int(k["w"]),
            "h": int(k["h"]),
            "jump": bool(k.get("jump")),
        }
        if out and not cur["jump"]:
            prev = out[-1]
            if (cur["x"], cur["y"], cur["w"], cur["h"]) == (prev["x"], prev["y"], prev["w"], prev["h"]):
                prev["t"] = cur["t"]
                continue
        out.append(cur)
    return out


def export_wav_mp3(audio_or_media: Path, wav_dest: Path, mp3_dest: Path) -> None:
    """Fichiers audio supplémentaires (Spotify / podcasts)."""
    run([ffmpeg_bin(), "-y", "-i", str(audio_or_media), "-vn", "-c:a", "pcm_s16le", str(wav_dest)])
    run([ffmpeg_bin(), "-y", "-i", str(audio_or_media), "-vn", "-c:a", "libmp3lame", "-q:a", "2", str(mp3_dest)])


def render_waveform_video(wav: Path, dest: Path, duration: float) -> None:
    """Vidéo 9:16 à partir d'une forme d'onde (export social d'un podcast)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    run(
        [
            ffmpeg_bin(),
            "-y",
            "-i",
            str(wav),
            "-filter_complex",
            "[0:a]showwaves=s=1080x1920:mode=cline:colors=0xD4A054[v]",
            "-map",
            "[v]",
            "-map",
            "0:a",
            *video_encoder_args(),
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-t",
            f"{duration:.3f}",
            str(dest),
        ]
    )


def burn_subtitles(src: Path, ass: Path, dest: Path) -> None:
    """Incruste un fichier ASS (libass) dans la vidéo."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    ass_esc = _filter_path(ass)
    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    vf = f"subtitles='{ass_esc}'"
    if fonts.is_dir():
        vf += f":fontsdir='{_filter_path(fonts)}'"
    run(
        [
            ffmpeg_bin(),
            "-y",
            *hwaccel_input_args(),
            "-i",
            str(src),
            "-vf",
            vf,
            *video_encoder_args(),
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(dest),
        ]
    )


def _filter_path(path: Path) -> str:
    """Échappe un chemin Windows pour un filtre FFmpeg."""
    return path.resolve().as_posix().replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


def _aspect_filter(aspect: str, width: int | None, height: int | None) -> str | None:
    if aspect == "keep" or not width or not height:
        return None
    if aspect == "9:16":
        # Crop centré vers 9:16
        return "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"
    if aspect == "1:1":
        return "scale=1080:1080:force_original_aspect_ratio=increase,crop=1080:1080"
    return None


def ffmpeg_available() -> bool:
    try:
        run([ffmpeg_bin(), "-version"], timeout=20)
        return True
    except FFmpegError:
        return False


# Évite un warning « unused » si os est utile pour PATH plus tard
os.environ.setdefault("AV_LOG_FORCE_NOCOLOR", "1")
