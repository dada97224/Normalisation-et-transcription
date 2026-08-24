"""Styles de sous-titres Fusion Text+ (polices, couleurs, effets)."""

from __future__ import annotations

from typing import Dict, List, Sequence, Tuple

STYLE_ORDER: Tuple[str, ...] = ("clean", "box", "cinematic", "viral")

STYLES: Dict[str, dict] = {
    "clean": {
        "id": "clean",
        "label": "Classique — blanc, contour noir",
        "font": "Arial",
        "size": 0.072,
        "bold": True,
        "fill": (1.0, 1.0, 1.0),
        "outline": (0.0, 0.0, 0.0),
        "outline_w": 0.06,
        "y": 0.18,
        "box": False,
        "viral_chunks": False,
    },
    "box": {
        "id": "box",
        "label": "Bandeau — fond sombre, lisible",
        "font": "Arial",
        "size": 0.064,
        "bold": True,
        "fill": (1.0, 1.0, 1.0),
        "outline": (0.0, 0.0, 0.0),
        "outline_w": 0.02,
        "y": 0.16,
        "box": True,
        "viral_chunks": False,
    },
    "cinematic": {
        "id": "cinematic",
        "label": "Cinéma — sobre, bas de cadre",
        "font": "Georgia",
        "size": 0.048,
        "bold": False,
        "fill": (0.96, 0.96, 0.94),
        "outline": (0.05, 0.05, 0.05),
        "outline_w": 0.03,
        "y": 0.12,
        "box": False,
        "viral_chunks": False,
    },
    "viral": {
        "id": "viral",
        "label": "Tendance — gros titres, mot accentué",
        "font": "Arial",
        "size": 0.088,
        "bold": True,
        "fill": (1.0, 1.0, 1.0),
        "outline": (0.0, 0.0, 0.0),
        "outline_w": 0.08,
        "y": 0.22,
        "box": False,
        "viral_chunks": True,
    },
}


def list_styles() -> List[dict]:
    """Liste des styles pour l'UI."""
    return [{"id": s["id"], "label": s["label"]} for s in (STYLES[k] for k in STYLE_ORDER)]


def get_style(style_id: str) -> dict:
    """Retourne un style ; fallback classique si id inconnu."""
    if style_id in STYLES:
        return STYLES[style_id]
    return STYLES["clean"]


def cues_for_clip(
    segments: Sequence[dict],
    clip_start: float,
    clip_end: float,
    style_id: str,
) -> List[dict]:
    """Recale les segments sur [0, durée clip] et découpe le style viral."""
    style = get_style(style_id)
    out: List[dict] = []
    for seg in segments:
        text = str(seg.get("text") or "").strip()
        if not text:
            continue
        a = float(seg.get("start", 0.0))
        b = float(seg.get("end", 0.0))
        if b <= clip_start or a >= clip_end:
            continue
        local_a = max(0.0, a - clip_start)
        local_b = min(clip_end - clip_start, b - clip_start)
        if local_b - local_a < 0.12:
            continue
        if style["viral_chunks"]:
            out.extend(_viral_chunks(text, local_a, local_b))
        else:
            out.append({"start": local_a, "end": local_b, "text": text})
    return out


def _viral_chunks(text: str, start: float, end: float) -> List[dict]:
    """Groupes de 3–4 mots, mot central en majuscules pour l'effet."""
    words = [w for w in text.split() if w]
    if not words:
        return []
    group = 3 if len(words) > 6 else max(1, min(4, len(words)))
    n = max(1, (len(words) + group - 1) // group)
    dur = max(0.18, (end - start) / n)
    out: List[dict] = []
    for i in range(n):
        chunk = words[i * group : (i + 1) * group]
        a = start + i * dur
        b = min(end, a + dur)
        accent = min(len(chunk) - 1, 1 if len(chunk) > 1 else 0)
        parts = []
        for j, w in enumerate(chunk):
            parts.append(w.upper() if j == accent else w)
        out.append({"start": a, "end": b, "text": " ".join(parts)})
    return out
