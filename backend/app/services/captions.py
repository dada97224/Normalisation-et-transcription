"""Styles de sous-titres incrustés (ASS) pour les extraits réseaux."""

from __future__ import annotations

import re
from pathlib import Path

STYLES: list[dict] = [
    {"id": "none", "label": "Sans sous-titres"},
    {"id": "clean", "label": "Classique (blanc, contour)"},
    {"id": "box", "label": "Bandeau (lire facilement)"},
    {"id": "cinematic", "label": "Cinéma (sobre, bas de cadre)"},
    {"id": "viral", "label": "Tendance (gros titres + emojis)"},
]

# Emojis collés sur des mots-clés fréquents (style « viral »)
_EMOJI = [
    (re.compile(r"\b(argent|euro|million|payé|gratuit|prix)\b", re.I), "💰"),
    (re.compile(r"\b(feu|chaud|énorme|dingue|ouf)\b", re.I), "🔥"),
    (re.compile(r"\b(idée|astuce|secret|méthode)\b", re.I), "💡"),
    (re.compile(r"\b(amour|cœur|coeur)\b", re.I), "❤️"),
    (re.compile(r"\b(rire|mdr|lol|haha)\b", re.I), "😂"),
    (re.compile(r"\b(gagné|gagne|victoire|win)\b", re.I), "🏆"),
    (re.compile(r"\b(attention|stop|danger)\b", re.I), "⚠️"),
    (re.compile(r"\b(nouveau|jamais|enfin)\b", re.I), "✨"),
]


def list_styles() -> list[dict]:
    return STYLES


def write_ass(
    dest: Path,
    segments: list[dict],
    clip_start: float,
    clip_end: float,
    style_id: str,
    width: int,
    height: int,
) -> Path | None:
    """Écrit un fichier ASS calé sur [clip_start, clip_end]."""
    if style_id in {"", "none"}:
        return None
    cues = _cues_for_clip(segments, clip_start, clip_end, style_id)
    if not cues:
        return None
    header = _header(style_id, width, height)
    events = "\n".join(
        f"Dialogue: 0,{_ass_time(a)},{_ass_time(b)},Default,,0,0,0,,{text}"
        for a, b, text in cues
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(header + events + "\n", encoding="utf-8")
    return dest


def _cues_for_clip(
    segments: list[dict],
    clip_start: float,
    clip_end: float,
    style_id: str,
) -> list[tuple[float, float, str]]:
    overlapping = [
        s
        for s in segments
        if s.get("end", 0) > clip_start and s.get("start", 0) < clip_end and str(s.get("text") or "").strip()
    ]
    cues: list[tuple[float, float, str]] = []
    for seg in overlapping:
        local_a = max(0.0, float(seg["start"]) - clip_start)
        local_b = min(clip_end - clip_start, float(seg["end"]) - clip_start)
        if local_b - local_a < 0.12:
            continue
        text = str(seg["text"]).strip()
        if style_id == "viral":
            cues.extend(_viral_chunks(text, local_a, local_b))
        else:
            cues.append((local_a, local_b, _ass_escape(text)))
    return cues


def _viral_chunks(text: str, start: float, end: float) -> list[tuple[float, float, str]]:
    """Découpe en groupes de 3–4 mots, mot actif en jaune + emoji."""
    words = [w for w in text.split() if w]
    if not words:
        return []
    group = 3 if len(words) > 6 else max(1, min(4, len(words)))
    n = max(1, (len(words) + group - 1) // group)
    dur = max(0.18, (end - start) / n)
    out: list[tuple[float, float, str]] = []
    for i in range(n):
        chunk = words[i * group : (i + 1) * group]
        a = start + i * dur
        b = min(end, a + dur)
        accent = min(len(chunk) - 1, 1 if len(chunk) > 1 else 0)
        parts = []
        for j, w in enumerate(chunk):
            esc = _ass_escape(w)
            if j == accent:
                parts.append(r"{\c&H0000FFFF&\b1}" + esc + r"{\r}")
            else:
                parts.append(esc)
        line = " ".join(parts)
        emoji = _emoji_for(" ".join(chunk))
        if emoji:
            line = f"{emoji} {line}"
        out.append((a, b, line))
    return out


def _emoji_for(text: str) -> str:
    for pattern, emoji in _EMOJI:
        if pattern.search(text):
            return emoji
    return ""


def _header(style_id: str, width: int, height: int) -> str:
    w = width or 1080
    h = height or 1920
    # Taille de police relative à la hauteur (9:16 vs 16:9)
    if style_id == "viral":
        font, size, bold, outline, border, margin_v, name = "Segoe UI", max(52, h // 22), -1, 5, 1, int(h * 0.14), "Segoe UI"
    elif style_id == "box":
        font, size, bold, outline, border, margin_v, name = "Arial", max(36, h // 28), -1, 8, 3, int(h * 0.10), "Arial"
    elif style_id == "cinematic":
        font, size, bold, outline, border, margin_v, name = "Georgia", max(28, h // 36), 0, 2, 1, int(h * 0.08), "Georgia"
    else:
        font, size, bold, outline, border, margin_v, name = "Arial", max(38, h // 26), -1, 3, 1, int(h * 0.09), "Arial"
    # Primary blanc, outline noir, box semi-opaque si BorderStyle=3
    return (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {w}\n"
        f"PlayResY: {h}\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n"
        "YCbCr Matrix: TV.709\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{name},{size},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,"
        f"{bold},0,0,0,100,100,0,0,{border},{outline},0,2,70,70,{margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        f"; font hint {font}\n"
    )


def _ass_time(seconds: float) -> str:
    t = max(0.0, seconds)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _ass_escape(text: str) -> str:
    return (
        text.replace("\\", r"\\")
        .replace("{", r"\{")
        .replace("}", r"\}")
        .replace("\n", r"\N")
    )
