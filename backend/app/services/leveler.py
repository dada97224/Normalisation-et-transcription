"""Nivellement par zones : écoute en fenêtres, courbe de gain, puis trim plateforme."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf

from app.domain.profiles import DeliveryProfile
from app.services import ffmpeg as ff

WINDOW_SEC = 3.0
HOP_SEC = 1.0
SILENCE_LUFS = -42.0
SILENCE_RMS_DB = -50.0


def analyze_wav(wav_path: Path) -> dict:
    """Carte loudness (fenêtres 3 s) + silhouette + mesures intégrées."""
    data, rate = sf.read(str(wav_path), always_2d=True)
    mono = np.mean(data.astype(np.float64), axis=1)
    duration = len(mono) / rate if rate else 0.0
    windows = _window_stats(mono, rate)
    spoken = [w["lufs"] for w in windows if not w["silence"] and w["lufs"] is not None]
    ebu = ff.measure_ebur128(wav_path)
    waveform = ff.waveform_peaks(wav_path)
    return {
        "duration": duration,
        "windows": windows,
        "waveform": waveform,
        "integrated_lufs": ebu.get("integrated_lufs"),
        "true_peak": ebu.get("true_peak"),
        "lra": ebu.get("lra"),
        "short_term_min": min(spoken) if spoken else ebu.get("integrated_lufs"),
        "short_term_max": max(spoken) if spoken else ebu.get("integrated_lufs"),
    }


def level_wav(wav_path: Path, dest: Path, profile: DeliveryProfile) -> dict:
    """
    Applique un gain local par fenêtre parlée, puis un trim intégré.
    Les silences ne sont pas poussés vers la cible.
    """
    data, rate = sf.read(str(wav_path), always_2d=True)
    samples = data.astype(np.float64)
    mono = np.mean(samples, axis=1)
    windows = _window_stats(mono, rate)
    gains_db = _gains_for_windows(windows, profile)
    smoothed = _smooth_gains(gains_db, rate, hop_sec=HOP_SEC)
    envelope = _interpolate_envelope(smoothed, len(mono), rate, hop_sec=HOP_SEC)
    linear = np.power(10.0, envelope / 20.0)
    leveled = samples * linear[:, None]

    # Plafond d'échantillon avant le limiteur FFmpeg (évite le wrap)
    peak = np.max(np.abs(leveled)) or 1.0
    ceiling = 10.0 ** (profile.true_peak / 20.0)
    if peak > ceiling:
        leveled *= ceiling / peak

    dest.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(dest), np.clip(leveled, -1.0, 1.0), rate, subtype="PCM_16")

    report = {
        "windows": windows,
        "gains_db": [round(float(g), 2) for g in smoothed],
        "hop_sec": HOP_SEC,
        "profile_id": profile.id,
        "target_lufs": profile.target_lufs,
    }
    return report


def apply_platform_trim(leveled_wav: Path, dest: Path, profile: DeliveryProfile) -> dict:
    """Étage 3 : loudnorm pour coller à la cible, puis limiteur true-peak."""
    tmp = dest.with_suffix(".loudnorm.wav")
    ff.loudnorm_trim(leveled_wav, tmp, profile.target_lufs, profile.true_peak)
    # Limiteur true-peak (alimiter)
    limit_db = profile.true_peak
    ff.run(
        [
            ff.ffmpeg_bin(),
            "-y",
            "-i",
            str(tmp),
            "-af",
            f"alimiter=limit={10 ** (limit_db / 20.0)}:attack=5:release=50",
            str(dest),
        ]
    )
    tmp.unlink(missing_ok=True)
    measured = ff.measure_ebur128(dest)
    return measured


def _window_stats(mono: np.ndarray, rate: int) -> list[dict]:
    """LUFS / RMS par fenêtre glissante."""
    meter = pyln.Meter(rate)
    win = int(WINDOW_SEC * rate)
    hop = int(HOP_SEC * rate)
    if win < 1 or hop < 1:
        return []
    windows = []
    start = 0
    idx = 0
    while start < len(mono):
        end = min(len(mono), start + win)
        chunk = mono[start:end]
        t0 = start / rate
        t1 = end / rate
        rms = float(np.sqrt(np.mean(chunk**2))) if chunk.size else 0.0
        rms_db = 20.0 * np.log10(rms + 1e-12)
        lufs = None
        silence = rms_db < SILENCE_RMS_DB
        # pyloudnorm exige une durée minimale (~400 ms)
        if chunk.size >= int(0.4 * rate) and not silence:
            try:
                lufs = float(meter.integrated_loudness(chunk.astype(np.float64)))
            except Exception:
                lufs = None
            if lufs is not None and (not np.isfinite(lufs) or lufs < SILENCE_LUFS):
                silence = True
                lufs = None
        windows.append(
            {
                "index": idx,
                "start": round(t0, 3),
                "end": round(t1, 3),
                "lufs": None if lufs is None or (isinstance(lufs, float) and np.isnan(lufs)) else round(float(lufs), 2),
                "rms_db": round(float(rms_db), 2),
                "silence": bool(silence),
            }
        )
        idx += 1
        start += hop
        if start >= len(mono):
            break
    return windows


def _gains_for_windows(windows: list[dict], profile: DeliveryProfile) -> list[float]:
    """Gain en dB par fenêtre : correction locale bornée, zéro sur le silence."""
    gains = []
    for w in windows:
        if w["silence"] or w["lufs"] is None:
            gains.append(0.0)
            continue
        raw = (profile.target_lufs - float(w["lufs"])) * profile.leveling_amount
        raw = float(np.clip(raw, -profile.max_cut_db, profile.max_boost_db))
        gains.append(raw)
    return gains


def _smooth_gains(gains: list[float], rate: int, hop_sec: float) -> list[float]:
    """Lissage attack/release pour éviter le pompage."""
    if not gains:
        return []
    # Constante de temps ~150 ms (attack) / 400 ms (release) exprimée en hops
    atk = max(1, int(0.15 / hop_sec))
    rel = max(1, int(0.40 / hop_sec))
    out = [gains[0]]
    for g in gains[1:]:
        prev = out[-1]
        alpha = 1.0 / atk if g > prev else 1.0 / rel
        out.append(prev + (g - prev) * min(1.0, alpha * 1.4))
    return out


def _interpolate_envelope(gains: list[float], n_samples: int, rate: int, hop_sec: float) -> np.ndarray:
    """Interpole la courbe de gain (dB) à l'échantillon."""
    if not gains:
        return np.zeros(n_samples)
    hop = int(hop_sec * rate)
    xs = np.arange(len(gains)) * hop
    xp = np.clip(xs, 0, max(n_samples - 1, 1))
    sample_idx = np.arange(n_samples)
    return np.interp(sample_idx, xp, np.array(gains, dtype=np.float64))


def serialize_map(analysis: dict) -> str:
    return json.dumps(
        {
            "windows": analysis.get("windows"),
            "short_term_min": analysis.get("short_term_min"),
            "short_term_max": analysis.get("short_term_max"),
        }
    )
