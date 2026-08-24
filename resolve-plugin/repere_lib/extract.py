"""Calculs d'extraction timeline (indépendants de Resolve)."""

from __future__ import annotations

from typing import List, Optional, Sequence, Tuple


def parse_fps(raw) -> float:
    """Interprète un framerate Resolve ('25', '29.97 DF', '23.976')."""
    if raw is None:
        return 25.0
    text = str(raw).replace("DF", "").replace("df", "").strip()
    try:
        value = float(text.split()[0])
    except (TypeError, ValueError, IndexError):
        return 25.0
    if value <= 1.0:
        return 25.0
    return value


def frames_to_seconds(frame: float, fps: float) -> float:
    """Convertit un index de frame timeline en secondes."""
    rate = fps if fps > 1 else 25.0
    return float(frame) / rate


def seconds_to_frame(seconds: float, fps: float) -> int:
    """Arrondit une position temporelle vers la frame timeline."""
    rate = fps if fps > 1 else 25.0
    return int(round(max(0.0, seconds) * rate))


def clamp_source_range(
    item_start_frame: float,
    item_duration_frames: float,
    source_start_frame: float,
    range_start_sec: float,
    range_end_sec: float,
    fps: float,
) -> Optional[Tuple[int, int]]:
    """
    Recale [range_start, range_end] sur les frames source d'un clip.

    Retourne (startFrame, endFrame) 0-based côté média, ou None si pas de chevauchement.
    """
    rate = fps if fps > 1 else 25.0
    item_start_sec = item_start_frame / rate
    item_end_sec = (item_start_frame + item_duration_frames) / rate
    overlap_a = max(item_start_sec, range_start_sec)
    overlap_b = min(item_end_sec, range_end_sec)
    if overlap_b - overlap_a < 0.08:
        return None
    src_a = source_start_frame + (overlap_a - item_start_sec) * rate
    src_b = source_start_frame + (overlap_b - item_start_sec) * rate
    start_i = int(round(src_a))
    end_i = int(round(src_b))
    if end_i <= start_i:
        end_i = start_i + 1
    return start_i, end_i


def overlapping_segments(
    segments: Sequence[dict],
    start: float,
    end: float,
) -> List[dict]:
    """Sous-ensemble de la transcription qui recouvre l'extrait."""
    out: List[dict] = []
    for seg in segments:
        a = float(seg.get("start", 0.0))
        b = float(seg.get("end", 0.0))
        if b <= start or a >= end:
            continue
        out.append(seg)
    return out


def safe_timeline_name(category: str, index: int, hook: str) -> str:
    """Nom de timeline compatible Resolve (sans caractères interdits)."""
    cleaned = "".join(ch if ch.isalnum() or ch in " -_" else " " for ch in (hook or ""))
    cleaned = " ".join(cleaned.split())[:36].strip() or "extrait"
    return "Repere_{0}_{1:02d}_{2}".format(category, index, cleaned)
