"""Recherche de mots-clés et scoring d'extraits non chevauchants."""

from __future__ import annotations

import json
import re
import unicodedata

from unidecode import unidecode


def normalize_text(text: str) -> str:
    """Casse, accents, ponctuation : une forme comparable pour la recherche."""
    folded = unidecode(text or "").lower()
    return re.sub(r"[^a-z0-9\s]+", " ", folded)


def search_segments(segments: list[dict], query: str) -> list[dict]:
    """Hits avec extrait de contexte."""
    q = normalize_text(query).strip()
    if not q:
        return []
    terms = [t for t in q.split() if t]
    hits = []
    for seg in segments:
        hay = normalize_text(seg["text"])
        if all(t in hay for t in terms):
            hits.append(
                {
                    "start": seg["start"],
                    "end": seg["end"],
                    "excerpt": seg["text"],
                }
            )
    return hits


def suggest_clips(
    segments: list[dict],
    duration: float,
    loudness_map: dict | None,
    keyword_hits: list[dict] | None = None,
    count: int = 4,
    min_len: float = 20.0,
    max_len: float = 40.0,
) -> list[dict]:
    """
    Fenêtres 20–40 s scorées (parole, questions, mots-clés, énergie).
    Suppression des chevauchements (type NMS).
    """
    count = max(1, min(30, int(count)))
    if duration <= 0:
        return []
    target = 30.0
    if duration < min_len:
        excerpt = " ".join(s["text"] for s in segments)[:280]
        return [
            {
                "start": 0.0,
                "end": duration,
                "score": 1.0,
                "hook": (segments[0]["text"] if segments else "Extrait")[:120],
                "excerpt": excerpt,
            }
        ]

    energy = _energy_lookup(loudness_map)
    # Plus d'extraits demandés → pas plus fin pour avoir assez de candidats
    step = 5.0 if count <= 6 else 3.0 if count <= 15 else 2.0
    overlap_lim = 0.35 if count <= 8 else 0.22 if count <= 15 else 0.12
    candidates = []
    t = 0.0
    # Évite générique de début/fin (5 % si le média est assez long)
    margin = 8.0 if duration > 90 else 0.0
    while t + min_len <= duration - margin * 0.3:
        start = max(margin * 0.5, t)
        end = min(duration - margin * 0.3, start + target)
        if end - start < min_len:
            break
        if end - start > max_len:
            end = start + max_len
        window_segs = [s for s in segments if s["end"] > start and s["start"] < end]
        score, hook, excerpt = _score_window(window_segs, start, end, energy, keyword_hits)
        candidates.append(
            {
                "start": round(start, 2),
                "end": round(end, 2),
                "score": score,
                "hook": hook,
                "excerpt": excerpt,
            }
        )
        t += step

    candidates.sort(key=lambda c: c["score"], reverse=True)
    picked: list[dict] = []
    for cand in candidates:
        if len(picked) >= count:
            break
        if any(_overlap(cand, p) > overlap_lim for p in picked):
            continue
        picked.append(cand)
    if len(picked) < count:
        seen = {(p["start"], p["end"]) for p in picked}
        for cand in candidates:
            if len(picked) >= count:
                break
            key = (cand["start"], cand["end"])
            if key in seen:
                continue
            if any(_overlap(cand, p) > overlap_lim * 0.55 for p in picked):
                continue
            picked.append(cand)
            seen.add(key)
    picked.sort(key=lambda c: c["start"])
    return picked


def _score_window(
    segs: list[dict],
    start: float,
    end: float,
    energy: dict,
    keyword_hits: list[dict] | None,
) -> tuple[float, str, str]:
    dur = max(0.1, end - start)
    speech = sum(max(0.0, min(s["end"], end) - max(s["start"], start)) for s in segs)
    density = speech / dur
    texts = [s["text"].strip() for s in segs if s["text"].strip()]
    joined = " ".join(texts)
    hook = (texts[0] if texts else "Passage parlé")[:140]
    excerpt = joined[:320]
    score = density * 3.0
    # Accroche : question ou impératif en ouverture
    if texts and ("?" in texts[0] or texts[0][:1].isupper()):
        score += 0.8
    if any("?" in t for t in texts[:2]):
        score += 1.2
    words = normalize_text(joined).split()
    score += min(2.0, len(words) / 40.0)
    # Énergie (moins de silence)
    mid = (start + end) / 2
    if energy:
        nearest = min(energy.keys(), key=lambda k: abs(k - mid), default=None)
        if nearest is not None:
            score += energy[nearest]
    if keyword_hits:
        for hit in keyword_hits:
            overlap = min(hit["end"], end) - max(hit["start"], start)
            if overlap > 0:
                score += 2.5
    # Pénalise les fenêtres trop vides
    if density < 0.25:
        score *= 0.3
    return score, hook, excerpt


def _energy_lookup(loudness_map: dict | None) -> dict:
    if not loudness_map:
        return {}
    windows = loudness_map.get("windows") or []
    out = {}
    for w in windows:
        if w.get("silence"):
            out[float(w["start"])] = 0.0
        elif w.get("lufs") is not None:
            # Plus proche de -14 = un peu plus « punchy » pour le social
            out[float(w["start"])] = max(0.0, (w["lufs"] + 30) / 20.0)
    return out


def _overlap(a: dict, b: dict) -> float:
    inter = min(a["end"], b["end"]) - max(a["start"], b["start"])
    if inter <= 0:
        return 0.0
    union = max(a["end"], b["end"]) - min(a["start"], b["start"])
    return inter / union if union else 0.0


def parse_loudness_map(raw: str | None) -> dict | None:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None
