"""English engine messages must preserve the Chinese mode's compression output."""
from __future__ import annotations

import ast
from dataclasses import asdict
from pathlib import Path
import re
import struct
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

WORK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WORK))

from app import engine
from app.engine import CancelledError, CompressionError, CompressOptions, compress_gif
from app.i18n import is_english, set_language
from create_fixtures import create_fixtures


CJK = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")
HAN = re.compile(r"[\u4e00-\u9fff]")


class EnglishEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixtures = create_fixtures(copy_demo=False)

    def setUp(self):
        self.addCleanup(set_language, "zh")
        set_language("en")
        self.temp = tempfile.TemporaryDirectory(prefix="gif_english_test_")
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.source = self.fixtures / "transparent_disposal2.gif"
        self.destination = self.directory / "compressed.gif"

    def assert_english(self, message):
        self.assertTrue(message.strip())
        self.assertIsNone(CJK.search(message), message)

    def test_each_compression_mode_has_english_stages_and_identical_output(self):
        cases = [
            ("transparent_disposal2.gif", CompressOptions(resize_300=True, colors=16,
                                                         frame_mode="fixed", stride=3),
             ("300 × 300", "16 colors", "1 in every 3 frames", "Reconstructing")),
            ("noise_large.gif", CompressOptions(colors=None, frame_mode="target",
                                               target_kb=100, stride=4),
             ("Automatic frame removal", "round 1", "Target 100 KB")),
            ("noise_large.gif", CompressOptions(colors=32, frame_mode="smart", target_kb=50),
             ("Smooth smart trial", "32 colors", "Target < 50 KB", "Frame delays are")),
            ("local_palettes_over256.gif", CompressOptions(colors=None, frame_mode="none"),
             ("Unifying multiple local color tables", "per-frame color limit")),
        ]
        for number, (filename, options, expected_phrases) in enumerate(cases):
            with self.subTest(filename=filename, mode=options.frame_mode):
                source = self.fixtures / filename
                set_language("zh")
                chinese_updates = []
                chinese_output = self.directory / f"chinese_{number}.gif"
                chinese = compress_gif(source, chinese_output, options,
                                       progress=lambda p, m: chinese_updates.append((p, m)))
                set_language("en")
                english_updates = []
                english_output = self.directory / f"english_{number}.gif"
                english = compress_gif(source, english_output, options,
                                       progress=lambda p, m: english_updates.append((p, m)))
                self.assertEqual(chinese_output.read_bytes(), english_output.read_bytes())
                chinese_data, english_data = asdict(chinese), asdict(english)
                for key in ("output", "message"):
                    chinese_data.pop(key)
                    english_data.pop(key)
                self.assertEqual(chinese_data, english_data)
                self.assertEqual([p for p, _ in chinese_updates], [p for p, _ in english_updates])
                self.assertTrue(HAN.search(chinese.message))
                for _, message in english_updates:
                    self.assert_english(message)
                    self.assertNotIn(";", message)
                    self.assertNotIn(":", message)
                self.assert_english(english.message)
                combined = "\n".join(message for _, message in english_updates)
                for phrase in expected_phrases:
                    self.assertIn(phrase, combined)
                self.assertEqual(english_updates[-1][0], 100)

    def test_unreachable_and_no_resampling_reasons_are_english(self):
        cases = [
            ("single_frame.gif", "smart", "Only one frame remains"),
            ("all_zero_delays.gif", "smart", "zero total duration"),
            ("long_two_frames_no_legal_reduction.gif", "smart", "per-frame delay limits"),
            ("noise_large.gif", "target", "tried reducing the animation to one frame"),
        ]
        for filename, mode, expected_reason in cases:
            with self.subTest(filename=filename, mode=mode):
                updates = []
                result = compress_gif(self.fixtures / filename, self.destination,
                                      CompressOptions(colors=32, frame_mode=mode, target_kb=0.01),
                                      progress=lambda p, m: updates.append((p, m)))
                self.assertFalse(result.target_met)
                self.assert_english(result.message)
                self.assertIn("Target not reached.", result.message)
                self.assertNotIn(";", result.message)
                self.assertNotIn(":", result.message)
                self.assertIn(expected_reason, result.message)
                if mode == "smart":
                    self.assertIn("not strictly below 0.01 KB", result.message)
                else:
                    self.assertIn("still above 0.01 KB", result.message)
                for _, message in updates:
                    self.assert_english(message)

    def test_invalid_options_and_source_protection_errors_are_english(self):
        cases = [
            (CompressOptions(frame_mode="invalid"), "mode"),
            (CompressOptions(stride=8), "2, 3, 4, 5, 6, or 7"),
            (CompressOptions(colors=7), "color count"),
            (CompressOptions(target_kb=0), "greater than 0 KB"),
            (CompressOptions(target_kb=float("inf")), "greater than 0 KB"),
            (CompressOptions(colors=None, frame_mode="smart"), "selected color depth"),
        ]
        for options, phrase in cases:
            with self.subTest(options=options):
                with self.assertRaises(CompressionError) as caught:
                    compress_gif(self.source, self.destination, options)
                self.assert_english(str(caught.exception))
                self.assertIn(phrase, str(caught.exception))
        with self.assertRaises(CompressionError) as caught:
            compress_gif(self.source, self.source, CompressOptions())
        self.assert_english(str(caught.exception))
        self.assertIn("output path", str(caught.exception))

    def test_malformed_gif_errors_and_dynamic_offset_are_english(self):
        header = b"GIF89a" + struct.pack("<HHBBB", 1, 1, 0, 0, 0)
        zero_size = b"GIF89a" + struct.pack("<HHBBB", 0, 1, 0, 0, 0) + b";"
        global_table = b"GIF89a" + struct.pack("<HHBBB", 1, 1, 0x80, 0, 0) + b"\x00"
        local_table = b"," + struct.pack("<HHHHB", 0, 0, 1, 1, 0x80) + b"\x00"
        cases = [
            (b"not a GIF", "not a valid GIF"),
            (zero_size, "dimensions"),
            (global_table, "global color table"),
            (header + b"\x21\xf9", "extension block"),
            (header + b"\x21\xf9\x03\x00\x00\x00\x00;", "frame control"),
            (header + b",", "image descriptor"),
            (header + local_table, "local color table"),
            (header + b"\x7f;", "offset 13"),
            (header + b";", "no complete"),
        ]
        for data, phrase in cases:
            with self.subTest(phrase=phrase):
                with self.assertRaises(CompressionError) as caught:
                    engine._parse(data)
                self.assert_english(str(caught.exception))
                self.assertIn(phrase, str(caught.exception))
        for data in (b"", b"\x05abc"):
            with self.assertRaises(CompressionError) as caught:
                engine._subblocks_end(data, 0)
            self.assert_english(str(caught.exception))

    def test_decoding_and_frame_selection_errors_are_english(self):
        document = engine._parse(self.source.read_bytes())
        for operation in (
            lambda: engine._select_frames(document, ()),
            lambda: engine._select_frames(document, (0, 999)),
            lambda: engine._smooth_document(document, 0),
        ):
            with self.assertRaises(CompressionError) as caught:
                operation()
            self.assert_english(str(caught.exception))
        fake_decoder = MagicMock()
        fake_decoder.__enter__.return_value.n_frames = 999
        with patch.object(engine.Image, "open", return_value=fake_decoder):
            with self.assertRaises(CompressionError) as caught:
                engine._canonicalize(self.source, document, lambda *_: None, None)
        self.assert_english(str(caught.exception))
        self.assertIn("decoded frame count", str(caught.exception))

    def test_native_engine_errors_and_dynamic_exit_code_are_english(self):
        with patch.object(engine.Path, "is_file", return_value=False):
            with self.assertRaises(CompressionError) as caught:
                engine._native(self.source, self.destination, [], None)
        self.assert_english(str(caught.exception))
        self.assertIn("gifsicle.exe is missing", str(caught.exception))
        fake_process = MagicMock()
        fake_process.wait.return_value = 17
        fake_process.poll.return_value = 17
        with patch.object(engine.subprocess, "Popen", return_value=fake_process):
            with self.assertRaises(CompressionError) as caught:
                engine._native(self.source, self.destination, [], None)
        self.assert_english(str(caught.exception))
        self.assertIn("exit code 17", str(caught.exception))
        invalid = self.directory / "invalid.gif"
        invalid.write_bytes(b"invalid GIF data")
        with self.assertRaises(CompressionError) as caught:
            engine._native(invalid, self.destination, [], None)
        self.assert_english(str(caught.exception))
        self.assertIn("compression engine could not process", str(caught.exception))

    def test_cancellation_is_localized_at_runtime_and_can_switch_back(self):
        event = threading.Event()
        event.set()
        with self.assertRaises(CancelledError) as caught:
            compress_gif(self.source, self.destination, CompressOptions(), cancel_event=event)
        self.assert_english(str(caught.exception))
        self.assertIn("Cancelled", str(caught.exception))
        self.assertFalse(self.destination.exists())
        set_language("zh")
        with self.assertRaises(CancelledError) as caught:
            compress_gif(self.source, self.destination, CompressOptions(), cancel_event=event)
        self.assertTrue(HAN.search(str(caught.exception)))
        self.assertFalse(is_english())

    def test_all_chinese_engine_strings_have_runtime_english_translations(self):
        tree = ast.parse(Path(engine.__file__).read_text(encoding="utf-8"))
        translated_nodes = set()
        for call in ast.walk(tree):
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "tr":
                self.assertEqual(len(call.args), 2)
                translated_nodes.update(ast.walk(call.args[0]))
                for node in ast.walk(call.args[1]):
                    if isinstance(node, ast.Constant) and isinstance(node.value, str):
                        self.assertIsNone(HAN.search(node.value), f"Chinese text in English translation at line {node.lineno}")
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and HAN.search(node.value):
                self.assertIn(node, translated_nodes, f"Untranslated Chinese engine message at line {node.lineno}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
