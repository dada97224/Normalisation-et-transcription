"""Détection GPU (CUDA / NVENC) pour Whisper et FFmpeg."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

from app.config import settings

# cuBLAS doit être trouvable avant le premier appel CTranslate2
_DLL_READY = False


def ensure_cuda_dlls() -> list[str]:
    """Ajoute les dossiers nvidia-*-cu12 au PATH Windows (cublas64_12.dll, etc.)."""
    global _DLL_READY
    added: list[str] = []
    roots = [Path(p) / "nvidia" for p in sys.path if p]
    roots.append(Path(sys.prefix) / "Lib" / "site-packages" / "nvidia")
    seen: set[str] = set()
    for root in roots:
        if not root.is_dir():
            continue
        for bin_dir in root.glob("*/bin"):
            path = str(bin_dir.resolve())
            if path in seen:
                continue
            seen.add(path)
            os.environ["PATH"] = path + os.pathsep + os.environ.get("PATH", "")
            if hasattr(os, "add_dll_directory"):
                try:
                    os.add_dll_directory(path)
                except OSError:
                    pass
            added.append(path)
    _DLL_READY = True
    return added


def _cublas_loadable() -> bool:
    """Vérifie que la DLL demandée par CTranslate2 se charge vraiment."""
    ensure_cuda_dlls()
    names = ("cublas64_12.dll", "cublas64_11.dll")
    for name in names:
        try:
            ctypes.WinDLL(name)
            return True
        except OSError:
            continue
    return False


@lru_cache(maxsize=1)
def whisper_runtime() -> dict:
    """Choisit CUDA seulement si cuBLAS est chargeable, sinon CPU."""
    wanted = (settings.whisper_device or "auto").lower()
    compute_types: list[str] = []
    cuda_ok = False
    try:
        ensure_cuda_dlls()
        import ctranslate2

        compute_types = sorted(ctranslate2.get_supported_compute_types("cuda"))
        cuda_ok = bool(compute_types) and _cublas_loadable()
    except Exception:
        cuda_ok = False

    use_cuda = wanted in {"auto", "cuda"} and cuda_ok
    if wanted == "cpu":
        use_cuda = False

    if use_cuda:
        compute = settings.whisper_compute or (
            "float16" if "float16" in compute_types else "int8_float16"
        )
        return {
            "device": "cuda",
            "compute_type": compute,
            "label": "CUDA (RTX)",
            "batch_size": max(1, settings.whisper_batch),
        }
    return {
        "device": "cpu",
        "compute_type": "int8",
        "label": "CPU",
        "batch_size": 1,
    }


def force_cpu_runtime() -> None:
    """Après un échec CUDA en cours de route, bascule définitivement sur CPU."""
    whisper_runtime.cache_clear()
    # Empêche un nouvel essai GPU dans ce process
    os.environ["WHISPER_DEVICE"] = "cpu"
    settings.whisper_device = "cpu"
    whisper_runtime.cache_clear()


@lru_cache(maxsize=1)
def nvenc_available() -> bool:
    """True si FFmpeg peut encoder en H.264 NVENC (carte NVIDIA)."""
    binary = settings.ffmpeg_bin
    if not binary or not Path(binary).exists():
        import shutil

        binary = shutil.which("ffmpeg") or "ffmpeg"
    try:
        proc = subprocess.run(
            [binary, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=20,
            encoding="utf-8",
            errors="replace",
        )
    except Exception:
        return False
    blob = (proc.stdout or "") + (proc.stderr or "")
    return "h264_nvenc" in blob


def nvdec_supported(codec: str | None, pix_fmt: str | None) -> bool:
    """
    NVDEC GeForce décode HEVC/H264 4:2:0 8/10-bit.
    Pas le 4:2:2 10-bit (HEVC Rext High 10) — c'est le cas des rushs caméra.
    """
    c = (codec or "").lower()
    pix = (pix_fmt or "").lower()
    if c not in {"hevc", "h264", "av1", "vp9", "vp8", "mpeg2video", "mpeg1video"}:
        return False
    ok_pix = {
        "yuv420p",
        "yuvj420p",
        "nv12",
        "p010le",
        "yuv420p10le",
        "yuv420p10",
    }
    return pix in ok_pix or pix == ""


def video_encoder_args() -> list[str]:
    """Arguments d'encodage H.264 : NVENC si possible, sinon libx264."""
    if nvenc_available():
        return [
            "-c:v",
            "h264_nvenc",
            "-preset",
            "p4",
            "-rc",
            "vbr",
            "-cq",
            "23",
            "-b:v",
            "0",
            "-pix_fmt",
            "yuv420p",
        ]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]


def proxy_encoder_args() -> list[str]:
    """H.264 NVENC, preset le plus rapide (proxy de lecture)."""
    if nvenc_available():
        return [
            "-c:v",
            "h264_nvenc",
            "-preset",
            "p1",
            "-tune",
            "ull",
            "-rc",
            "vbr",
            "-cq",
            "28",
            "-b:v",
            "0",
            "-profile:v",
            "high",
        ]
    return ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p"]


def software_proxy_encoder_args() -> list[str]:
    """Repli CPU si NVENC / CUDA refuse le codec caméra (ProRes, MXF…)."""
    return ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p"]


def hwaccel_input_args() -> list[str]:
    """Décodage CUDA en amont, sans forcer le format GPU (compatible filtres CPU)."""
    if nvenc_available():
        return ["-hwaccel", "cuda"]
    return []
