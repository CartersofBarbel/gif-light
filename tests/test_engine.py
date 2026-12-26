"""Regression tests for animation timing, disposal and batch-safe output.

Run from the repository root with:
    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import math
from pathlib import Path
import sys
import tempfile
import threading
import unittest

from PIL import Image

WORK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WORK))

from create_fixtures import create_fixtures
from app.engine import (CancelledError, CompressionError, CompressOptions,
                        compress_gif, inspect_gif)


def decoded_frames(path):
    frames, durations = [], []
    with Image.open(path) as animation:
        for index in range(animation.n_frames):
            animation.seek(index)
            frames.append(animation.convert("RGBA"))
            durations.append(animation.info.get("duration", 0))
    return frames, durations


def visible_bytes(image):
    """Discard undefined RGB values of fully transparent GIF pixels."""
    data = bytearray(image.tobytes())
    for offset in range(0, len(data), 4):
        if data[offset + 3] == 0:
            data[offset:offset + 3] = b"\0\0\0"
    return bytes(data)


class EngineRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixtures = create_fixtures(copy_demo=False)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="gif_engine_test_")
        self.destination = Path(self.temp.name) / "compressed.gif"

    def tearDown(self):
        self.temp.cleanup()

    def compress(self, name, **kwargs):
        source = self.fixtures / name
        result = compress_gif(source, self.destination, CompressOptions(**kwargs))
        self.assertTrue(self.destination.is_file())
        self.assertEqual(result.output_bytes, self.destination.stat().st_size)
        self.assertEqual(result.original_bytes, source.stat().st_size)
        self.assertEqual(result.duration_ms, inspect_gif(source).duration_ms)
        self.assertEqual(inspect_gif(self.destination).duration_ms, result.duration_ms)
        return result

    def assert_delay_allocation(self, delays, total_ms):
        """Check time allocation math, allowing GIF's integer-centisecond rounding.

        Ten milliseconds is the file format's timing precision, not a playback
        duration cap or an independent user-facing compression requirement.
        """
        self.assertTrue(delays)
        self.assertEqual(sum(delays), total_ms)
        ideal_delay = total_ms / len(delays)
        for delay in delays:
            self.assertLess(abs(delay - ideal_delay), 10,
                            "Output delay differs from total duration / frame count beyond GIF rounding")

    def test_fixed_sampling_preserves_exact_timing_and_all_disposal_types(self):
        for name in ("transparent_disposal2.gif", "restore_previous_disposal3.gif",
                     "incremental_disposal1.gif"):
            source_frames, source_delays = decoded_frames(self.fixtures / name)
            for stride in (2, 3, 4, 5, 6, 7):
                with self.subTest(name=name, stride=stride):
                    self.compress(name, colors=None, frame_mode="fixed", stride=stride)
                    frames, delays = decoded_frames(self.destination)
                    # "每 N 帧抽掉 1 帧": remove frames N, 2N, 3N, ...
                    # (1-based), and append their delays to the preceding hold.
                    indices = [index for index in range(len(source_frames))
                               if (index + 1) % stride]
                    expected_delays = []
                    for index, delay in enumerate(source_delays):
                        if (index + 1) % stride:
                            expected_delays.append(delay)
                        else:
                            expected_delays[-1] += delay
                    self.assertEqual(len(frames), len(indices))
                    self.assertEqual(delays, expected_delays)
                    for actual, index in zip(frames, indices):
                        self.assertEqual(visible_bytes(actual), visible_bytes(source_frames[index]),
                                         f"Display content differs from source frame {index}")

    def test_incomplete_final_group_keeps_remaining_frames(self):
        self.compress("transparent_disposal2.gif", colors=None, frame_mode="fixed", stride=3)
        frames, delays = decoded_frames(self.destination)
        source, _ = decoded_frames(self.fixtures / "transparent_disposal2.gif")
        self.assertEqual(len(frames), 5)
        self.assertEqual(delays, [30, 180, 50, 220, 170])
        self.assertEqual(visible_bytes(frames[-1]), visible_bytes(source[-1]))

    def test_fixed_stride_larger_than_frame_count_keeps_every_frame(self):
        result = self.compress("long_delays.gif", colors=None, frame_mode="fixed", stride=7)
        frames, delays = decoded_frames(self.destination)
        self.assertEqual(len(frames), 4)
        self.assertEqual(delays, [400000] * 4)
        self.assertEqual(result.output_frames, result.original_frames)

    def test_transparency_and_no_ghosting_after_resize_and_palette_reduction(self):
        self.compress("transparent_disposal2.gif", resize_300=True,
                      colors=16, frame_mode="fixed", stride=2)
        frames, _ = decoded_frames(self.destination)
        self.assertEqual(frames[0].size, (300, 300))
        for image in frames:
            self.assertEqual(image.getpixel((0, 0))[3], 0, "Transparent corner became opaque")
            self.assertEqual(image.getpixel((299, 299))[3], 0)
            color_count = len({pixel if pixel[3] else (0, 0, 0, 0)
                               for pixel in image.get_flattened_data()})
            self.assertLessEqual(color_count, 16)
        # Old first-frame object lies at x ~= 10..59 after stretch. It must vanish.
        self.assertGreater(frames[0].getpixel((35, 125))[3], 0)
        for image in frames[1:]:
            self.assertEqual(image.getpixel((35, 125))[3], 0,
                             "Previous object remained on the transparent canvas")

    def test_palette_reduction_on_rich_color_input(self):
        self.compress("noise_large.gif", colors=16, frame_mode="none")
        frames, _ = decoded_frames(self.destination)
        for image in frames:
            self.assertLessEqual(len(set(image.get_flattened_data())), 16)

    def test_all_offered_depths_include_transparency_within_color_budget(self):
        for colors in (2, 4, 8, 16, 32, 64, 128, 256):
            with self.subTest(colors=colors):
                self.compress("transparent_disposal2.gif", colors=colors,
                              frame_mode="fixed", stride=2)
                frames, _ = decoded_frames(self.destination)
                for image in frames:
                    colors_used = {pixel if pixel[3] else (0, 0, 0, 0)
                                   for pixel in image.get_flattened_data()}
                    self.assertLessEqual(len(colors_used), colors)
                    self.assertEqual(image.getpixel((0, 0))[3], 0)

    def test_target_size_runs_multiple_sampling_rounds(self):
        result = self.compress("noise_large.gif", colors=None, frame_mode="target",
                               target_kb=100, stride=2)
        self.assertTrue(result.target_met)
        self.assertLessEqual(result.output_bytes, 100 * 1024)
        self.assertGreaterEqual(result.rounds, 2)
        self.assertLess(result.output_frames, result.original_frames)
        self.assertEqual(inspect_gif(self.destination).loop, 3)

    def test_default_300kb_target_finishes_after_one_round(self):
        result = self.compress("noise_large.gif", colors=None, frame_mode="target",
                               target_kb=300, stride=2)
        self.assertTrue(result.target_met)
        self.assertEqual(result.rounds, 1)
        self.assertLessEqual(result.output_bytes, 300 * 1024)
        self.assertEqual(result.output_frames, 6)

    def test_disabled_palette_and_sampling_keep_all_display_pixels_exact(self):
        for name in ("transparent_disposal2.gif", "restore_previous_disposal3.gif",
                     "incremental_disposal1.gif", "noise_large.gif"):
            with self.subTest(name=name):
                self.compress(name, colors=None, frame_mode="none")
                original, delays = decoded_frames(self.fixtures / name)
                actual, actual_delays = decoded_frames(self.destination)
                self.assertEqual(actual_delays, delays)
                self.assertEqual(len(actual), len(original))
                for frame, expected in zip(actual, original):
                    self.assertEqual(visible_bytes(frame), visible_bytes(expected))

    def test_over256_composite_colors_use_reported_native_palette_fallback(self):
        source = self.fixtures / "local_palettes_over256.gif"
        original, _ = decoded_frames(source)
        self.assertGreater(len(set(original[1].get_flattened_data())), 256)
        result = self.compress(source.name, colors=None, frame_mode="none")
        self.assertIn("单帧色数上限", result.message)
        self.assertEqual(result.output_frames, 2)
        self.assertEqual(result.duration_ms, 460)
        frames, _ = decoded_frames(self.destination)
        for image in frames:
            self.assertLessEqual(len(set(image.get_flattened_data())), 256)
            self.assertEqual(image.getpixel((0, 0))[3], 0)

    def test_target_already_met_does_not_remove_frames(self):
        result = self.compress("noise_large.gif", colors=None, frame_mode="target",
                               target_kb=1024, stride=4)
        self.assertTrue(result.target_met)
        self.assertEqual(result.rounds, 0)
        self.assertEqual(result.output_frames, result.original_frames)

    def test_unreachable_target_stops_at_minimum_frame(self):
        result = self.compress("noise_large.gif", colors=None, frame_mode="target",
                               target_kb=1, stride=2)
        self.assertFalse(result.target_met)
        self.assertEqual(result.output_frames, 1)
        self.assertLessEqual(result.rounds, math.ceil(math.log2(result.original_frames)))
        self.assertTrue(result.message)

    def test_target_with_stride_seven_progresses_below_seven_frames(self):
        result = self.compress("noise_large.gif", colors=None, frame_mode="target",
                               target_kb=1, stride=7)
        self.assertFalse(result.target_met)
        self.assertEqual(result.output_frames, 1)
        self.assertLessEqual(result.rounds, result.original_frames - 1)

    def test_smart_already_under_target_keeps_every_frame(self):
        result = self.compress("noise_large.gif", colors=32, frame_mode="smart",
                               target_kb=300)
        self.assertTrue(result.target_met)
        self.assertEqual(result.output_frames, result.original_frames)
        self.assertLess(result.output_bytes, 300 * 1024)
        _, original_delays = decoded_frames(self.fixtures / "noise_large.gif")
        _, output_delays = decoded_frames(self.destination)
        self.assertEqual(output_delays, original_delays,
                         "Already-fitting animations should retain their intentional timing")
        self.assertFalse(result.timing_balanced)
        self.assertEqual(result.min_frame_delay_ms, min(output_delays))
        self.assertEqual(result.max_frame_delay_ms, max(output_delays))

    def test_smart_accepts_normal_twenty_fps_playback(self):
        # A 50ms displayed frame is ordinary 20fps playback. GIF's 10ms timing
        # precision must never be interpreted as a maximum frame duration.
        result = self.compress("twenty_fps_one_second.gif", colors=32,
                               frame_mode="smart", target_kb=300)
        self.assertTrue(result.target_met)
        self.assertEqual(result.retained_frames, 20)
        self.assertEqual(result.output_frames, 20)
        self.assertEqual(result.duration_ms, 1000)
        self.assertFalse(result.timing_balanced)
        _, delays = decoded_frames(self.destination)
        self.assertEqual(delays, [50] * 20)
        self.assertEqual(1000 * len(delays) / sum(delays), 20)

    def test_smart_long_animation_uses_bounded_search_and_reports_deletions(self):
        baseline = self.compress("many_frames_137.gif", colors=32, frame_mode="none")
        target_kb = baseline.output_bytes * 0.8 / 1024
        result = self.compress("many_frames_137.gif", colors=32, frame_mode="smart",
                               target_kb=target_kb)
        self.assertTrue(result.target_met)
        self.assertLess(result.output_bytes, target_kb * 1024)
        self.assertGreaterEqual(result.retained_frames, 100,
                                "Adaptive search removed substantially more than needed")
        self.assertLess(result.retained_frames, result.original_frames)
        self.assertEqual(result.output_frames, result.retained_frames)
        self.assertEqual(result.removed_frames,
                         result.original_frames - result.retained_frames)
        self.assertEqual(result.strategy, "smart")
        self.assertLess(result.search_attempts, result.original_frames // 2,
                        "Long-animation smart compression regressed to exhaustive search")
        self.assertEqual(result.duration_ms, 4110)
        self.assertEqual(inspect_gif(self.destination).loop, 2)

    def test_smart_uneven_frame_costs_preserve_smooth_cadence_and_source_images(self):
        wrong_removal = self.compress("uneven_remove_small.gif", colors=32,
                                      frame_mode="none")
        self.assertGreater(wrong_removal.output_bytes, 3 * 1024,
                           "Fixture must demonstrate that deleting a small frame is insufficient")
        result = self.compress("uneven_frame_costs.gif", colors=32,
                               frame_mode="smart", target_kb=3)
        self.assertTrue(result.target_met)
        self.assertLess(result.output_bytes, 3 * 1024)
        self.assertGreaterEqual(result.retained_frames, 2)
        self.assertGreater(result.removed_frames, 0)
        self.assertEqual(result.output_frames, result.retained_frames)
        self.assertEqual(result.duration_ms, 600)
        frames, delays = decoded_frames(self.destination)
        source, _ = decoded_frames(self.fixtures / "uneven_frame_costs.gif")
        original_pixels = [visible_bytes(image) for image in source]
        selected_indices = []
        for image in frames:
            self.assertIn(visible_bytes(image), original_pixels)
            selected_indices.append(original_pixels.index(visible_bytes(image)))
            self.assertEqual(len(set(image.get_flattened_data())), 32,
                             "Frame search changed the selected color depth")
        self.assert_delay_allocation(delays, 600)
        self.assertEqual(selected_indices, sorted(set(selected_indices)))
        self.assertEqual(selected_indices[0], 0)
        self.assertEqual(selected_indices[-1], len(source) - 1)

    def test_smart_retains_seven_noise_frames_where_eight_exceed_limit(self):
        # Every random 180x160 frame has roughly 39KB of irreducible data.
        # The 300KB budget can fit seven; eight consistently exceed the budget.
        result = self.compress("noise_large.gif", colors=256, frame_mode="smart",
                               target_kb=300)
        self.assertTrue(result.target_met)
        self.assertEqual(result.output_frames, 7)
        self.assertEqual(result.retained_frames, 7)
        self.assertEqual(result.removed_frames, 5)
        self.assertLess(result.output_bytes, 300 * 1024)
        frames, _ = decoded_frames(self.destination)
        source, _ = decoded_frames(self.fixtures / "noise_large.gif")
        self.assertEqual(visible_bytes(frames[0]), visible_bytes(source[0]))
        self.assertEqual(visible_bytes(frames[-1]), visible_bytes(source[-1]))

    def test_smart_deleted_frames_allocate_duration_across_output_count(self):
        result = self.compress("noise_large.gif", colors=256, frame_mode="smart",
                               target_kb=300)
        self.assertGreater(result.removed_frames, 0)
        frames, delays = decoded_frames(self.destination)
        self.assertEqual(len(frames), result.retained_frames)
        self.assert_delay_allocation(delays, 1200)
        self.assertTrue(result.timing_balanced)
        self.assertEqual(result.min_frame_delay_ms, min(delays))
        self.assertEqual(result.max_frame_delay_ms, max(delays))
        self.assertEqual(len({visible_bytes(frame) for frame in frames}), len(frames),
                         "Repeated copies of the same image do not make playback smoother")

    def test_smart_variable_input_allocates_duration_for_retained_count(self):
        result = self.compress("transparent_disposal2.gif", colors=32,
                               frame_mode="smart", target_kb=0.4)
        self.assertTrue(result.target_met)
        self.assertGreater(result.removed_frames, 0)
        frames, delays = decoded_frames(self.destination)
        self.assert_delay_allocation(delays, 650)
        self.assertEqual(len({visible_bytes(frame) for frame in frames}), len(frames))
        for image in frames:
            self.assertEqual(image.getpixel((0, 0))[3], 0)

    def test_smart_zero_total_duration_is_not_faked(self):
        result = self.compress("all_zero_delays.gif", colors=32,
                               frame_mode="smart", target_kb=0.01)
        self.assertFalse(result.target_met)
        self.assertEqual(result.duration_ms, 0)
        self.assertEqual(result.retained_frames, result.original_frames)
        self.assertFalse(result.timing_balanced)
        _, delays = decoded_frames(self.destination)
        self.assertEqual(sum(delays), 0)
        self.assertTrue(result.message)

    def test_smart_one_centisecond_total_does_not_create_zero_length_new_frames(self):
        result = self.compress("one_centisecond_total.gif", colors=32,
                               frame_mode="smart", target_kb=0.2)
        self.assertEqual(result.retained_frames, 1)
        self.assertEqual(result.output_frames, 1)
        _, delays = decoded_frames(self.destination)
        self.assertEqual(delays, [10])

    def test_smart_long_total_stops_before_splitting_identical_frames(self):
        result = self.compress("long_delays.gif", colors=32,
                               frame_mode="smart", target_kb=0.01)
        self.assertFalse(result.target_met)
        self.assertGreaterEqual(result.retained_frames, 3)
        self.assertEqual(result.output_frames, result.retained_frames)
        frames, delays = decoded_frames(self.destination)
        self.assert_delay_allocation(delays, 1600000)
        self.assertTrue(all(0 < delay <= 655350 for delay in delays))
        self.assertEqual(len({visible_bytes(image) for image in frames}), len(frames))

    def test_smart_no_legal_retiming_candidate_keeps_original(self):
        result = self.compress("long_two_frames_no_legal_reduction.gif", colors=32,
                               frame_mode="smart", target_kb=0.01)
        self.assertFalse(result.target_met)
        self.assertEqual(result.retained_frames, 2)
        self.assertEqual(result.output_frames, 2)
        self.assertEqual(result.duration_ms, 1310700)
        self.assertFalse(result.timing_balanced)

    def test_smart_true_single_long_hold_is_kept_without_fake_frames(self):
        result = self.compress("long_single_frame.gif", colors=32,
                               frame_mode="smart", target_kb=300)
        self.assertTrue(result.target_met)
        self.assertEqual(result.retained_frames, 1)
        self.assertEqual(result.output_frames, 1)
        self.assertEqual(result.duration_ms, 600000)

    def test_smart_strict_boundary_rejects_exact_size(self):
        baseline = self.compress("single_frame.gif", colors=32, frame_mode="none")
        exact_bytes = baseline.output_bytes
        result = self.compress("single_frame.gif", colors=32, frame_mode="smart",
                               target_kb=exact_bytes / 1024)
        self.assertEqual(result.output_bytes, exact_bytes)
        self.assertFalse(result.target_met, "Smart mode requires < target, not <= target")
        result = self.compress("single_frame.gif", colors=32, frame_mode="smart",
                               target_kb=(exact_bytes + 1) / 1024)
        self.assertTrue(result.target_met)

    def test_smart_unreachable_size_reports_failure_and_keeps_selected_palette(self):
        result = self.compress("noise_large.gif", colors=32, frame_mode="smart",
                               target_kb=1)
        self.assertFalse(result.target_met)
        self.assertEqual(result.output_frames, 1)
        frames, _ = decoded_frames(self.destination)
        self.assertEqual(len(set(frames[0].get_flattened_data())), 32,
                         "Smart search silently changed the chosen color depth")

    def test_smart_transparency_timing_and_dimensions_survive_actual_frame_deletion(self):
        result = self.compress("transparent_disposal2.gif", colors=32, frame_mode="smart",
                               target_kb=0.4)
        self.assertTrue(result.target_met)
        self.assertLess(result.output_frames, result.original_frames)
        self.assertGreaterEqual(result.output_frames, 2)
        frames, delays = decoded_frames(self.destination)
        source, _ = decoded_frames(self.fixtures / "transparent_disposal2.gif")
        self.assertEqual(sum(delays), 650)
        for image in frames:
            self.assertEqual(image.size, (96, 64))
            self.assertEqual(image.getpixel((0, 0))[3], 0)
            self.assertTrue(any(visible_bytes(image) == visible_bytes(original) for original in source))
        self.assertEqual(visible_bytes(frames[0]), visible_bytes(source[0]))
        self.assertEqual(visible_bytes(frames[-1]), visible_bytes(source[-1]))

    def test_smart_cancel_leaves_no_output(self):
        cancel = threading.Event()

        def cancel_on_search(percent, _message):
            if percent >= 60:
                cancel.set()

        with self.assertRaises(CancelledError):
            compress_gif(self.fixtures / "noise_large.gif", self.destination,
                         CompressOptions(colors=32, frame_mode="smart", target_kb=1),
                         progress=cancel_on_search, cancel_event=cancel)
        self.assertFalse(self.destination.exists())

    def test_duplicate_and_single_frames_keep_total_duration(self):
        for name in ("repeated_frames.gif", "single_frame.gif"):
            with self.subTest(name=name):
                self.compress(name, colors=None, frame_mode="fixed", stride=4)

    def test_zero_delays_and_no_loop_extension_are_preserved(self):
        self.compress("no_loop_zero_delays.gif", colors=None, frame_mode="fixed", stride=2)
        info = inspect_gif(self.destination)
        self.assertEqual(info.duration_ms, 30)
        self.assertIsNone(info.loop)

    def test_grouped_delay_larger_than_gif_limit_is_split_without_loss(self):
        result = self.compress("long_delays.gif", colors=None, frame_mode="fixed", stride=2)
        self.assertEqual(result.duration_ms, 1600000)
        _, delays = decoded_frames(self.destination)
        self.assertTrue(all(0 <= delay <= 655350 for delay in delays))

    def test_unicode_and_spaces_in_paths(self):
        self.compress("中文 空格测试/透明 动画.gif", colors=32,
                      frame_mode="fixed", stride=3)

    def test_precancelled_task_creates_no_output(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(CancelledError):
            compress_gif(self.fixtures / "noise_large.gif", self.destination,
                         CompressOptions(), cancel_event=cancel)
        self.assertFalse(self.destination.exists())

    def test_invalid_gif_is_rejected_without_output(self):
        with self.assertRaises(CompressionError):
            compress_gif(self.fixtures / "invalid.gif", self.destination, CompressOptions())
        self.assertFalse(self.destination.exists())

    def test_midflight_cancel_does_not_replace_existing_destination(self):
        original_destination = b"existing-output-must-remain"
        self.destination.write_bytes(original_destination)
        cancel = threading.Event()

        def cancel_after_progress(percent, _message):
            if percent > 0:
                cancel.set()

        with self.assertRaises(CancelledError):
            compress_gif(self.fixtures / "noise_large.gif", self.destination,
                         CompressOptions(), progress=cancel_after_progress,
                         cancel_event=cancel)
        self.assertEqual(self.destination.read_bytes(), original_destination)

    def test_source_cannot_be_overwritten_by_same_destination(self):
        source = self.fixtures / "transparent_disposal2.gif"
        original = source.read_bytes()
        with self.assertRaises(CompressionError):
            compress_gif(source, source, CompressOptions())
        self.assertEqual(source.read_bytes(), original)

    def test_source_is_preserved_and_progress_finishes(self):
        source = self.fixtures / "transparent_disposal2.gif"
        original = source.read_bytes()
        updates = []
        compress_gif(source, self.destination, CompressOptions(),
                     progress=lambda percent, message: updates.append((percent, message)))
        self.assertEqual(source.read_bytes(), original)
        self.assertTrue(updates)
        self.assertEqual(updates[-1][0], 100)
        self.assertTrue(all(0 <= progress <= 100 for progress, _ in updates))
        self.assertEqual([p for p, _ in updates], sorted(p for p, _ in updates))


if __name__ == "__main__":
    unittest.main(verbosity=2)
