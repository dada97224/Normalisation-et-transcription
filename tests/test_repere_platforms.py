"""Tests des profils d'export et des styles de sous-titres."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "resolve-plugin"))

from repere_lib.captions import cues_for_clip, get_style, list_styles  # noqa: E402
from repere_lib.extract import (  # noqa: E402
    clamp_source_range,
    parse_fps,
    safe_timeline_name,
    seconds_to_frame,
)
from repere_lib.platforms import get_platform, render_settings  # noqa: E402


class PlatformTests(unittest.TestCase):
    def test_unknown(self) -> None:
        with self.assertRaises(KeyError):
            get_platform("snapchat")

    def test_vertical(self) -> None:
        for pid in ("instagram", "tiktok", "facebook", "linkedin"):
            p = get_platform(pid)
            self.assertEqual(p["width"], 1080)
            self.assertEqual(p["height"], 1920)

    def test_render_dict(self) -> None:
        settings = render_settings("tiktok", "/tmp/out", "clip_01", 25.0)
        self.assertTrue(settings["SelectAllFrames"])
        self.assertEqual(settings["FormatWidth"], 1080)
        self.assertEqual(settings["FormatHeight"], 1920)
        self.assertEqual(settings["SubtitleFormat"], "BurnIn")
        self.assertEqual(settings["FrameRate"], 25.0)


class CaptionTests(unittest.TestCase):
    def test_styles(self) -> None:
        ids = {s["id"] for s in list_styles()}
        self.assertEqual(ids, {"clean", "box", "cinematic", "viral"})

    def test_unknown_style_fallback(self) -> None:
        self.assertEqual(get_style("inconnu")["id"], "clean")

    def test_cues_clipped(self) -> None:
        segs = [
            {"start": 8.0, "end": 12.0, "text": "bonjour tout le monde ici"},
            {"start": 40.0, "end": 42.0, "text": "hors plage"},
        ]
        cues = cues_for_clip(segs, 10.0, 20.0, "clean")
        self.assertEqual(len(cues), 1)
        self.assertAlmostEqual(cues[0]["start"], 0.0)
        self.assertAlmostEqual(cues[0]["end"], 2.0)

    def test_viral_chunks(self) -> None:
        segs = [{"start": 0.0, "end": 6.0, "text": "un deux trois quatre cinq six sept"}]
        cues = cues_for_clip(segs, 0.0, 6.0, "viral")
        self.assertGreater(len(cues), 1)
        self.assertTrue(any(c["text"].isupper() or c["text"] != c["text"].lower() for c in cues))


class ExtractMathTests(unittest.TestCase):
    def test_fps_drop_frame(self) -> None:
        self.assertAlmostEqual(parse_fps("29.97 DF"), 29.97)

    def test_source_range(self) -> None:
        # Clip timeline : frames 100–200 à 25 fps = 4–8 s, source à partir de 1000
        rng = clamp_source_range(100, 100, 1000, 5.0, 7.0, 25.0)
        self.assertIsNotNone(rng)
        start, end = rng
        self.assertEqual(start, 1025)
        self.assertEqual(end, 1075)

    def test_no_overlap(self) -> None:
        self.assertIsNone(clamp_source_range(0, 25, 0, 10.0, 12.0, 25.0))

    def test_name_sanitized(self) -> None:
        name = safe_timeline_name("viral", 1, "Attends / le secret*?")
        self.assertTrue(name.startswith("Repere_viral_01_"))
        self.assertNotIn("/", name)
        self.assertNotIn("*", name)

    def test_seconds_to_frame(self) -> None:
        self.assertEqual(seconds_to_frame(2.0, 25.0), 50)


if __name__ == "__main__":
    unittest.main()
