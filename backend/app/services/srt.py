"""Parseur SRT (DaVinci Resolve, YouTube, export SubRip)."""

from __future__ import annotations

import re

_TS = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.:](\d{1,3})"
)
_ARROW = re.compile(r"\s+-->\s+")
_TAGS = re.compile(r"<[^>]+>|\{[^}]+\}")


def parse_srt(raw: str) -> list[dict]:
    """Retourne des segments {start, end, text} depuis un fichier .srt."""
    text = (raw or "").replace("\r\n", "\n").replace("\r", "\n")
    if text.startswith("\ufeff"):
        text = text[1:]
    blocks = re.split(r"\n\s*\n", text.strip())
    segments: list[dict] = []
    for block in blocks:
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        # Ligne d'index optionnelle
        if lines[0].isdigit() and len(lines) >= 2:
            lines = lines[1:]
        if not lines:
            continue
        if "-->" not in lines[0]:
            continue
        left, right = _ARROW.split(lines[0], 1)
        start = _timestamp(left)
        end = _timestamp(right.split()[0])
        body = _TAGS.sub("", " ".join(lines[1:])).strip()
        body = re.sub(r"\s+", " ", body)
        if end <= start or not body:
            continue
        segments.append({"start": start, "end": end, "text": body})
    segments.sort(key=lambda s: s["start"])
    return segments


def _timestamp(value: str) -> float:
    m = _TS.search(value.strip())
    if not m:
        raise ValueError(f"Timecode SRT illisible : {value!r}")
    hh, mm, ss, frac = m.groups()
    ms = int(frac.ljust(3, "0")[:3])
    return int(hh) * 3600 + int(mm) * 60 + int(ss) + ms / 1000.0
