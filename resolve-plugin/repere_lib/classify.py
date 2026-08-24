"""Repérage d'extraits à partir d'une transcription française (stdlib uniquement)."""

from __future__ import annotations

import re
import unicodedata
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

# Catégories demandées : viral, intéressant, promotionnel, éducatif.
CATEGORY_ORDER: Tuple[str, ...] = ("viral", "interessant", "promotionnel", "educatif")

CATEGORY_LABELS: Dict[str, str] = {
    "viral": "Viral",
    "interessant": "Intéressant",
    "promotionnel": "Promotionnel",
    "educatif": "Éducatif",
}

# Couleurs de marqueurs Resolve (noms UI).
CATEGORY_MARKER: Dict[str, str] = {
    "viral": "Red",
    "interessant": "Yellow",
    "promotionnel": "Pink",
    "educatif": "Cyan",
}

# Durées cibles par type d'extrait (secondes).
CATEGORY_DURATION: Dict[str, Tuple[float, float, float]] = {
    # min, cible, max
    "viral": (12.0, 28.0, 45.0),
    "interessant": (18.0, 35.0, 55.0),
    "promotionnel": (12.0, 25.0, 40.0),
    "educatif": (25.0, 45.0, 75.0),
}

_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "viral": (
        "jamais",
        "secret",
        "incroyable",
        "attends",
        "attendez",
        "personne",
        "erreur",
        "choquant",
        "dingue",
        "ouf",
        "regarde",
        "tu vas",
        "honte",
        "scandale",
        "revelation",
        "en vrai",
        "le truc",
        "arrête",
        "arrete",
        "grave",
        "malade",
        "énorme",
        "enorme",
        "wtf",
        "spoiler",
        "choc",
        "fou",
        "folie",
        "personne ne",
    ),
    "interessant": (
        "anecdote",
        "histoire",
        "interessant",
        "saviez",
        "etonnant",
        "decouverte",
        "experience",
        "souvenir",
        "behind",
        "coulisse",
        "confiance",
        "franchement",
        "honnetement",
        "en fait",
        "ce qui est",
        "le plus",
    ),
    "promotionnel": (
        "offre",
        "promo",
        "prix",
        "acheter",
        "commande",
        "lien",
        "code promo",
        "gratuit",
        "reduction",
        "soldes",
        "abonnement",
        "boutique",
        "sponsor",
        "partenariat",
        "lancement",
        "disponible",
        "decouvrez",
        "inscrivez",
        "telecharge",
        "promo code",
        "en promo",
        "nouveau produit",
    ),
    "educatif": (
        "comment",
        "pourquoi",
        "etape",
        "exemple",
        "apprendre",
        "methode",
        "astuce",
        "tutoriel",
        "explication",
        "definition",
        "principe",
        "pour debuter",
        "en resume",
        "c est a dire",
        "autrement dit",
        "la difference",
        "voici comment",
        "premiere chose",
        "deuxieme",
        "regle",
        "conseil",
        "a retenir",
        "en pratique",
    ),
}


def fold_fr(text: str) -> str:
    """Casse + accents : forme comparable pour la recherche FR."""
    decomposed = unicodedata.normalize("NFD", text or "")
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    lowered = stripped.lower()
    cleaned = re.sub(r"[^a-z0-9\s]+", " ", lowered)
    return re.sub(r"\s+", " ", cleaned).strip()


def known_category(cat: str) -> str:
    """Valide une catégorie ; lève si inconnue."""
    if cat not in CATEGORY_LABELS:
        connues = ", ".join(CATEGORY_ORDER)
        raise KeyError("Catégorie inconnue: {0}. Connues: {1}".format(cat, connues))
    return cat


def suggest_moments(
    segments: Sequence[dict],
    duration: float,
    enabled: Optional[Iterable[str]] = None,
    per_category: int = 3,
) -> List[dict]:
    """
    Fenêtres scorées, une catégorie dominante, sans trop de chevauchement.

    Chaque dict : start, end, score, category, hook, excerpt.
    """
    cats = _enabled_list(enabled)
    per_category = max(1, min(12, int(per_category)))
    if duration <= 0:
        return []
    if duration < 8:
        text = " ".join(str(s.get("text") or "") for s in segments).strip()
        cat = _best_category(text, cats) or cats[0]
        return [
            {
                "start": 0.0,
                "end": round(duration, 2),
                "score": 1.0,
                "category": cat,
                "hook": (text[:140] if text else "Extrait"),
                "excerpt": text[:320],
            }
        ]

    by_cat: Dict[str, List[dict]] = {c: [] for c in cats}
    for cat in cats:
        min_len, target, max_len = CATEGORY_DURATION[cat]
        step = 4.0 if duration > 180 else 3.0
        margin = 6.0 if duration > 90 else 0.0
        t = 0.0
        while t + min_len <= duration - margin * 0.25:
            start = max(margin * 0.4, t)
            end = min(duration - margin * 0.2, start + target)
            if end - start < min_len:
                break
            if end - start > max_len:
                end = start + max_len
            window_segs = [
                s
                for s in segments
                if float(s.get("end", 0)) > start and float(s.get("start", 0)) < end
            ]
            score, hook, excerpt, winner = _score_window(window_segs, start, end, cats)
            if winner == cat and score > 0.35:
                by_cat[cat].append(
                    {
                        "start": round(start, 2),
                        "end": round(end, 2),
                        "score": round(score, 3),
                        "category": cat,
                        "hook": hook,
                        "excerpt": excerpt,
                    }
                )
            t += step

    picked: List[dict] = []
    for cat in cats:
        candidates = sorted(by_cat[cat], key=lambda c: c["score"], reverse=True)
        overlap_lim = 0.32
        local: List[dict] = []
        for cand in candidates:
            if len(local) >= per_category:
                break
            if any(_overlap(cand, p) > overlap_lim for p in local + picked):
                continue
            local.append(cand)
        picked.extend(local)

    picked.sort(key=lambda c: (c["start"], -c["score"]))
    return picked


def _enabled_list(enabled: Optional[Iterable[str]]) -> List[str]:
    if enabled is None:
        return list(CATEGORY_ORDER)
    out: List[str] = []
    for cat in enabled:
        known_category(cat)
        if cat not in out:
            out.append(cat)
    if not out:
        raise ValueError("Au moins une catégorie doit être activée.")
    return out


def _best_category(text: str, cats: Sequence[str]) -> Optional[str]:
    folded = fold_fr(text)
    best = None
    best_score = 0.0
    for cat in cats:
        n = _keyword_hits(folded, cat)
        if n > best_score:
            best_score = n
            best = cat
    return best if best_score > 0 else None


def _keyword_hits(folded: str, cat: str) -> float:
    hits = 0.0
    for kw in _KEYWORDS[cat]:
        if kw in folded:
            hits += 1.0 if " " in kw else 0.85
    return hits


def _score_window(
    segs: Sequence[dict],
    start: float,
    end: float,
    cats: Sequence[str],
) -> Tuple[float, str, str, str]:
    dur = max(0.1, end - start)
    speech = 0.0
    texts: List[str] = []
    for s in segs:
        a = max(float(s.get("start", 0.0)), start)
        b = min(float(s.get("end", 0.0)), end)
        if b > a:
            speech += b - a
        raw = str(s.get("text") or "").strip()
        if raw:
            texts.append(raw)
    density = speech / dur
    joined = " ".join(texts)
    hook = (texts[0] if texts else "Passage parlé")[:140]
    excerpt = joined[:320]
    folded = fold_fr(joined)

    scores: Dict[str, float] = {}
    for cat in cats:
        score = density * 2.2 + min(2.0, len(folded.split()) / 45.0)
        score += _keyword_hits(folded, cat) * 1.35
        if cat == "viral" and any("?" in t for t in texts[:2]):
            score += 1.4
        if cat == "educatif" and texts and fold_fr(texts[0]).startswith(("comment", "pourquoi", "voici")):
            score += 1.1
        if density < 0.22:
            score *= 0.25
        scores[cat] = score

    winner = max(cats, key=lambda c: scores[c])
    return scores[winner], hook, excerpt, winner


def _overlap(a: dict, b: dict) -> float:
    inter = min(a["end"], b["end"]) - max(a["start"], b["start"])
    if inter <= 0:
        return 0.0
    union = max(a["end"], b["end"]) - min(a["start"], b["start"])
    return inter / union if union else 0.0
