"""Tests du scoring d'extraits (sans DaVinci Resolve)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "resolve-plugin"))

from repere_lib.classify import (  # noqa: E402
    CATEGORY_ORDER,
    fold_fr,
    known_category,
    suggest_moments,
)


def _seg(start: float, end: float, text: str) -> dict:
    return {"start": start, "end": end, "text": text}


class FoldTests(unittest.TestCase):
    def test_accents(self) -> None:
        self.assertEqual(fold_fr("Éducatif : voilà !"), "educatif voila")

    def test_empty(self) -> None:
        self.assertEqual(fold_fr(""), "")


class CategoryTests(unittest.TestCase):
    def test_rejects_unknown(self) -> None:
        with self.assertRaises(KeyError):
            known_category("humour")

    def test_viral_over_promo(self) -> None:
        segments = [
            _seg(10, 18, "Attends, personne ne parle de ça."),
            _seg(18, 28, "C'est incroyable, le secret est là, c'est dingue."),
            _seg(28, 36, "Regarde ça, tu vas halluciner, c'est grave."),
        ]
        moments = suggest_moments(segments, 80.0, enabled=["viral", "promotionnel"], per_category=2)
        cats = {m["category"] for m in moments}
        self.assertIn("viral", cats)

    def test_educatif(self) -> None:
        segments = []
        t = 0.0
        phrases = [
            "Voici comment faire la première étape.",
            "Pourquoi cette méthode marche en pratique.",
            "Exemple concret : la définition du principe.",
            "À retenir : voilà l'astuce pour débuter.",
            "En résumé, apprenez la règle, c'est-à-dire le tutoriel.",
        ]
        for i, p in enumerate(phrases * 8):
            segments.append(_seg(t, t + 8, p))
            t += 8
        moments = suggest_moments(segments, t, enabled=["educatif"], per_category=2)
        self.assertTrue(moments)
        self.assertTrue(all(m["category"] == "educatif" for m in moments))

    def test_promotionnel(self) -> None:
        segments = []
        t = 20.0
        for _ in range(12):
            segments.append(_seg(t, t + 6, "L'offre promo est gratuite, code promo en lien boutique."))
            t += 6
        moments = suggest_moments(segments, 200.0, enabled=["promotionnel", "viral"], per_category=2)
        promo = [m for m in moments if m["category"] == "promotionnel"]
        self.assertTrue(promo)

    def test_disabled_categories_ignored(self) -> None:
        segments = [_seg(0, 30, "Comment apprendre la méthode, étape par étape, exemple.")]
        moments = suggest_moments(segments, 40.0, enabled=["viral"], per_category=1)
        self.assertTrue(all(m["category"] == "viral" for m in moments))

    def test_requires_one_category(self) -> None:
        with self.assertRaises(ValueError):
            suggest_moments([_seg(0, 10, "bonjour")], 20.0, enabled=[])

    def test_short_media(self) -> None:
        moments = suggest_moments([_seg(0, 5, "hello")], 5.0, enabled=CATEGORY_ORDER, per_category=1)
        self.assertEqual(len(moments), 1)
        self.assertEqual(moments[0]["end"], 5.0)

    def test_no_overlap_same_category(self) -> None:
        segments = []
        t = 0.0
        while t < 400:
            segments.append(_seg(t, t + 5, "C'est incroyable, attends, personne, secret dingue."))
            t += 5
        moments = suggest_moments(segments, 400.0, enabled=["viral"], per_category=3)
        for i, a in enumerate(moments):
            for b in moments[i + 1 :]:
                inter = min(a["end"], b["end"]) - max(a["start"], b["start"])
                self.assertLess(inter, (a["end"] - a["start"]) * 0.5)


if __name__ == "__main__":
    unittest.main()
