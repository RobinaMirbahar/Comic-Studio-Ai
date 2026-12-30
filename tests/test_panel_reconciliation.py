import json
import os
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

# Ensure main.py can be imported without a live API key or optional runtime deps
os.environ.setdefault("GEMINI_API_KEY", "test-dummy-key")

for _mod in (
    "jinja2",
    "uvicorn",
    "google",
    "google.generativeai",
    "reportlab",
    "reportlab.pdfgen",
    "reportlab.pdfgen.canvas",
    "reportlab.lib",
    "reportlab.lib.pagesizes",
    "reportlab.lib.utils",
):
    if _mod not in sys.modules:
        try:
            __import__(_mod)
        except ImportError:
            _stub = types.ModuleType(_mod)
            if _mod == "jinja2":
                _stub.Environment = MagicMock()
                _stub.FileSystemLoader = MagicMock()
                _stub.select_autoescape = MagicMock()
                _stub.pass_context = lambda fn: fn
            elif _mod == "google.generativeai":
                _stub.configure = MagicMock()
                _stub.GenerativeModel = MagicMock()
            elif _mod == "reportlab.lib.pagesizes":
                _stub.letter = (612, 792)
                _stub.A4 = (595, 842)
                _stub.landscape = lambda size: (size[1], size[0])
            elif _mod == "reportlab.lib.utils":
                _stub.ImageReader = MagicMock()
            sys.modules[_mod] = _stub

import main  # noqa: E402


class TestPanelReconciliation(unittest.TestCase):
    def test_duplicate_and_missing_dialogue_1_2_2_4(self):
        raw_dialogues = [
            {"panel_number": 1, "dialogues": [{"character": "A", "text": "Hi", "bubble_type": "speech"}]},
            {"panel_number": 2, "dialogues": [{"character": "A", "text": "First 2", "bubble_type": "speech"}]},
            {"panel_number": 2, "dialogues": [{"character": "B", "text": "Second 2", "bubble_type": "speech"}]},
            {"panel_number": 4, "dialogues": [{"character": "B", "text": "Bye", "bubble_type": "speech"}]},
        ]

        normalized, warnings = main.reconcile_panel_entries(
            raw_dialogues,
            expected_count=4,
            fallback_builder=lambda pnum: {
                "panel_number": pnum,
                "dialogues": [{"character": "A", "text": f"Fallback {pnum}", "bubble_type": "speech"}],
            },
            label="dialogues",
        )

        self.assertEqual([d["panel_number"] for d in normalized], [1, 2, 3, 4])
        # Good entries (1 and 4) and first 2 are preserved
        self.assertEqual(normalized[0]["dialogues"][0]["text"], "Hi")
        self.assertEqual(normalized[1]["dialogues"][0]["text"], "First 2")
        self.assertEqual(normalized[3]["dialogues"][0]["text"], "Bye")
        # Missing panel 3 is filled with fallback
        self.assertEqual(normalized[2]["dialogues"][0]["text"], "Fallback 3")
        # Both duplicate 2 and missing 3 are flagged in warnings
        self.assertTrue(any("Duplicate panel_number 2" in w for w in warnings), warnings)
        self.assertTrue(any("Missing panel_number 3" in w for w in warnings), warnings)

    def test_valid_1_2_3_4_has_no_warnings(self):
        raw_dialogues = [
            {"panel_number": i, "dialogues": [{"character": "A", "text": f"Line {i}", "bubble_type": "speech"}]}
            for i in range(1, 5)
        ]
        normalized, warnings = main.reconcile_panel_entries(
            raw_dialogues,
            expected_count=4,
            fallback_builder=lambda pnum: {"panel_number": pnum, "dialogues": []},
            label="dialogues",
        )
        self.assertEqual([d["panel_number"] for d in normalized], [1, 2, 3, 4])
        self.assertEqual(warnings, [])

    def test_generate_panels_flags_1_2_2_4_dialogue(self):
        import asyncio

        panels_json = json.dumps([
            {"panel_number": i, "description": f"Scene {i}", "characters_present": ["Hero"], "suggested_art_style": "cartoon"}
            for i in range(1, 5)
        ])
        dialogues_json = json.dumps([
            {"panel_number": 1, "dialogues": [{"character": "Hero", "text": "Start", "bubble_type": "speech"}]},
            {"panel_number": 2, "dialogues": [{"character": "Hero", "text": "Mid A", "bubble_type": "speech"}]},
            {"panel_number": 2, "dialogues": [{"character": "Hero", "text": "Mid B", "bubble_type": "speech"}]},
            {"panel_number": 4, "dialogues": [{"character": "Hero", "text": "End", "bubble_type": "speech"}]},
        ])
        style_json = json.dumps({"overall_style": "cartoon", "language_tone": "fun", "color_palette": "bright"})

        with patch.object(main, "call_gemini", side_effect=[panels_json, dialogues_json, style_json]):
            resp = asyncio.run(
                main.generate_panels({
                    "story": {
                        "title": "Test",
                        "characters": ["Hero - Brave"],
                        "plot": ["P1", "P2", "P3", "P4"],
                    },
                    "style": {},
                    "language": "English",
                })
            )

        body = json.loads(resp.body.decode("utf-8"))
        self.assertEqual([d["panel_number"] for d in body["dialogues"]], [1, 2, 3, 4])
        self.assertEqual(body["dialogues"][0]["dialogues"][0]["text"], "Start")
        self.assertEqual(body["dialogues"][3]["dialogues"][0]["text"], "End")
        self.assertIn("panel 3", body["dialogues"][2]["dialogues"][0]["text"].lower())
        self.assertTrue(any("Duplicate panel_number 2" in w for w in body["warnings"]))
        self.assertTrue(any("Missing panel_number 3" in w for w in body["warnings"]))


if __name__ == "__main__":
    unittest.main()
