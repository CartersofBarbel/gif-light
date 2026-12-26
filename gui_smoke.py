"""Run desktop GUI smoke checks explicitly (not during engine unittest discovery).

Usage from the source directory:
    python gui_smoke.py
    python gui_smoke.py --lang en --screenshot docs/images/en.png
    python gui_smoke.py --lang zh --screenshot docs/images/zh.png

This uses the real Qt Windows platform and compression engine. It needs a
desktop session and the GIF fixtures in tests/fixtures. Output GIFs are temporary.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from pathlib import Path
import tempfile
import time
import re

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QCheckBox, QComboBox, QLineEdit
from PIL import Image

from app.engine import inspect_gif
from app.gui import MainWindow
from app.i18n import set_language, tr, is_english


def pump(app: QApplication, seconds: float = .04) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.001)


def wait_for(app, predicate, timeout=120, description="GUI operation"):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError(f"Timed out: {description}")
        pump(app, .01)
    pump(app)


def run_batch(app, window):
    window.start_btn.click()
    wait_for(app, lambda: not window.is_running() and window.start_btn.isEnabled(),
             description="compression batch")
    assert not window._job_errors, window._job_errors
    assert window.progress_bar.value() == 100


def frame_delays(path):
    with Image.open(path) as image:
        delays = []
        for frame in range(image.n_frames):
            image.seek(frame)
            delays.append(int(image.info.get("duration", 0)))
    return delays


def check_english_widgets(window):
    """Catch untranslated labels, dynamic states, tooltips and result text."""
    if not is_english():
        return
    texts = [window.windowTitle()]
    widgets = [widget for kind in (QLabel, QPushButton, QCheckBox, QComboBox, QLineEdit)
               for widget in window.findChildren(kind)]
    for widget in widgets:
        texts.append(widget.toolTip())
        if isinstance(widget, QComboBox):
            texts.extend(widget.itemText(index) for index in range(widget.count()))
        elif isinstance(widget, QLineEdit):
            texts.append(widget.placeholderText())
        else:
            texts.append(widget.text())
    texts.extend(window.table.horizontalHeaderItem(column).text() for column in range(window.table.columnCount()))
    texts.extend(window.table.item(row, column).text() for row in range(window.table.rowCount())
                 for column in range(window.table.columnCount()))
    remaining = [text for text in texts if re.search(r"[\u4e00-\u9fff]", text)]
    assert not remaining, f"Untranslated English UI: {remaining}"
    assert not any(re.search(r"\b1 (?:files|GIFs|frames)\b", text) for text in texts), texts


def run(screenshot: Path | None = None, lang: str = "zh"):
    set_language(lang)
    app = QApplication.instance() or QApplication([])
    fixtures = Path(__file__).resolve().parent / "tests" / "fixtures"
    transparency = fixtures / "transparent_disposal2.gif"
    restore_previous = fixtures / "restore_previous_disposal3.gif"
    noise = fixtures / "noise_large.gif"
    for fixture in (transparency, restore_previous, noise):
        assert fixture.is_file(), f"Missing fixture: {fixture}"

    window = MainWindow([str(transparency)])
    window.show()
    pump(app)
    try:
        assert "1.3.0" in window.windowTitle()
        assert tr("GIF 轻压", "GIF Light") in window.windowTitle()
        assert tr("GIF压缩结果", "GIF Results") in window.output_edit.placeholderText()
        assert window.preview.metadata.wordWrap()
        assert f"{inspect_gif(transparency).size_bytes / 1024:.2f} KB" in window.preview.metadata.text()
        first_info = inspect_gif(transparency)
        assert f"{first_info.frame_count * 1000 / first_info.duration_ms:.1f} fps" in window.preview.metadata.text()
        assert tr("原始 GIF", "Original GIF") in window.preview.metadata.toolTip()
        assert window.mode_combo.currentData() == "smart"
        assert window.colors_combo.currentData() == 32
        assert window.colors_check.isChecked() and not window.colors_check.isEnabled()
        assert window.colors_combo.isEnabled()
        assert window.stride_combo.isHidden() and not window.target_spin.isHidden()
        assert window.target_spin.value() == 300
        assert [window.stride_combo.itemData(i) for i in range(window.stride_combo.count())] == list(range(2, 8))
        assert all(tr("抽掉", "Drop 1 of every") in window.stride_combo.itemText(i) for i in range(6))
        check_english_widgets(window)
        print("PASS: smart defaults, required color reduction, 2..7 drop options, source preview size")

        # Entering smart must restore required reduction after it was unchecked
        # in a different mode. Fixed/target/none each expose the right controls.
        for mode in ("fixed", "target", "none", "smart"):
            window.mode_combo.setCurrentIndex(window.mode_combo.findData(mode))
            pump(app)
            if mode == "fixed":
                assert not window.stride_combo.isHidden() and window.target_spin.isHidden()
                window.colors_check.setChecked(False)
                assert not window.colors_combo.isEnabled()
            elif mode == "target":
                assert not window.stride_combo.isHidden() and not window.target_spin.isHidden()
            elif mode == "none":
                assert window.frame_options.isHidden()
            else:
                assert window.colors_check.isChecked() and not window.colors_check.isEnabled()
                assert window.colors_combo.isEnabled()
        print("PASS: mode transitions and mandatory smart color handling")

        with ExitStack() as stack:
            directory = stack.enter_context(tempfile.TemporaryDirectory(prefix="gif-gui-smoke-"))
            def release_preview():
                if window.is_running():
                    window.cancel_compression()
                    wait_for(app, lambda: not window.is_running(), description="temporary output cleanup")
                window.preview.clear_movie()
                pump(app)
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            # Release file handles even if an assertion fails inside the batch.
            stack.callback(release_preview)
            window.output_edit.setText(directory)
            zero_duration = Path(directory) / "zero_duration.gif"
            Image.new("P", (2, 2), 0).save(zero_duration, format="GIF", duration=0)
            assert inspect_gif(zero_duration).duration_ms == 0
            window.preview.set_paths(zero_duration)
            pump(app)
            assert tr("平均帧率 —", "Average FPS —") in window.preview.metadata.text()
            assert tr("1 帧", "1 frame") in window.preview.metadata.text()
            check_english_widgets(window)
            window.selection_changed()
            pump(app)
            print("PASS: zero-duration GIF average fps shown as an em dash")

            # Check the actual language-specific default folder and collision
            # naming on a copied public fixture, leaving the originals intact.
            sample = Path(directory) / "sample.gif"
            sample.write_bytes(transparency.read_bytes())
            window.clear_files()
            window.add_paths([str(sample)])
            assert tr("1 个", "1 file") in window.count_label.text()
            assert tr("已添加 1 个 GIF", "Added 1 GIF.") in window.progress_detail.text()
            window.output_edit.clear()
            run_batch(app, window)
            first_output = window.results[str(sample.resolve())].output
            assert first_output.parent.name == tr("GIF压缩结果", "GIF Results")
            assert first_output.name == "sample_compressed.gif"
            run_batch(app, window)
            assert window.results[str(sample.resolve())].output.name == "sample_compressed_2.gif"
            check_english_widgets(window)
            print("PASS: localized default folder, singular labels and unique output names")

            window.clear_files()
            window.add_paths([str(transparency)])
            window.output_edit.setText(directory)
            window.mode_combo.setCurrentIndex(window.mode_combo.findData("fixed"))
            original = inspect_gif(transparency)
            # Exercise every UI preset. In particular, N=3 and N=4 must drop
            # one frame per full group, rather than retain only one per group.
            for stride in range(2, 8):
                window.stride_combo.setCurrentIndex(window.stride_combo.findData(stride))
                run_batch(app, window)
                result = window.results[str(transparency.resolve())]
                expected_dropped = original.frame_count // stride
                assert result.removed_frames == expected_dropped, (stride, result)
                assert result.retained_frames == original.frame_count - expected_dropped, (stride, result)
                assert result.duration_ms == original.duration_ms
                assert tr(f"抽掉 {expected_dropped} 帧", f"Removed {expected_dropped}") in window.result_detail.text()
                check_english_widgets(window)
                print(f"PASS: every {stride} drop 1 -> keep {result.retained_frames}/{original.frame_count}, duration unchanged")

            invalid = fixtures / "invalid.gif"
            window.preview.set_paths(invalid)
            pump(app)
            assert tr("无法预览该文件", "Unable to preview this file") in window.preview.canvas.empty.text()
            check_english_widgets(window)
            window.clear_files()
            window.add_paths([str(invalid)])
            window.start_btn.click()
            wait_for(app, lambda: not window.is_running() and window.start_btn.isEnabled(),
                     description="invalid GIF error reporting")
            assert len(window._job_errors) == 1
            assert window.table.item(0, 4).text() == tr("失败 · 双击详情", "Failed · details")
            check_english_widgets(window)
            print("PASS: localized invalid preview, failure status and error details")

            window.clear_files()
            window.add_paths([str(noise)])
            window.mode_combo.setCurrentIndex(window.mode_combo.findData("smart"))
            window.target_spin.setValue(1)
            window.start_btn.click()
            window.cancel_btn.click()
            wait_for(app, lambda: not window.is_running() and window.start_btn.isEnabled(),
                     description="cancelled batch")
            assert window.worker.cancel_event.is_set()
            assert window.progress_title.text() == tr("已取消后续处理", "Remaining jobs cancelled")
            check_english_widgets(window)
            run_batch(app, window)
            assert window._job_warnings
            assert window.table.item(0, 4).text() == tr("未达目标", "Target missed")
            assert tr("请查看详情", "Check the details") in window.stage_label.text()
            check_english_widgets(window)
            print("PASS: localized cancellation and unreachable-target advice")

            window.clear_files()
            window.add_paths([str(transparency), str(restore_previous), str(noise)])
            window.mode_combo.setCurrentIndex(window.mode_combo.findData("smart"))
            window.resize_check.setChecked(True)
            window.target_spin.setValue(300)
            messages = []
            window.start_btn.click()
            window.worker.progress_file.connect(lambda row, percent, message: messages.append(message))
            assert not window.colors_combo.isEnabled()
            wait_for(app, lambda: not window.is_running() and window.start_btn.isEnabled(),
                     description="real smart batch")
            assert not window._job_errors, window._job_errors
            assert len(window.results) == 3
            assert window.progress_bar.value() == 100
            assert window.colors_combo.isEnabled() and not window.colors_check.isEnabled()
            assert any(tr("智能试压", "Smart") in message for message in messages), messages
            for result in window.results.values():
                assert result.target_met and result.output_bytes < 300 * 1024, result
                assert result.strategy == "smart" and result.search_attempts >= 0
                assert result.retained_frames + result.removed_frames == result.original_frames
                assert result.duration_ms == inspect_gif(result.source).duration_ms
                assert inspect_gif(result.output).width == inspect_gif(result.output).height == 300
                delays = frame_delays(result.output)
                assert sum(delays) == result.duration_ms
                if result.timing_balanced:
                    # Relative regression check for an unusually long pause in
                    # this sample, not an independent product timing limit.
                    average_delay = result.duration_ms / len(delays)
                    assert max(delays) <= 2 * average_delay, (result.source.name, delays)
                    assert result.min_frame_delay_ms == min(delays)
                    assert result.max_frame_delay_ms == max(delays)
                print(f"PASS: smart {result.source.name}: keep {result.retained_frames}/{result.original_frames}, "
                      f"drop {result.removed_frames}, output {result.output_frames}, "
                      f"{result.output_bytes / 1024:.2f} KB, attempts {result.search_attempts}, delays {delays}")

            # Verify the new result details on the selected result and exercise
            # real movie decoding with forward/backward slider seeks.
            window.table.selectRow(2)
            pump(app)
            source_bytes = inspect_gif(noise).size_bytes
            assert f"{source_bytes / 1024:.2f} KB" in window.preview.metadata.text()
            source_info = inspect_gif(noise)
            assert f"{source_info.frame_count * 1000 / source_info.duration_ms:.1f} fps" in window.preview.metadata.text()
            assert tr("原始 GIF", "Original GIF") in window.preview.metadata.toolTip()
            window.preview.result_btn.click()
            pump(app)
            result = window.results[str(noise.resolve())]
            assert result.timing_balanced
            assert f"{result.output_bytes / 1024:.2f} KB" in window.preview.metadata.text()
            assert f"{result.output_frames * 1000 / result.duration_ms:.1f} fps" in window.preview.metadata.text()
            assert tr("压缩结果", "Compressed GIF") in window.preview.metadata.toolTip()
            assert tr(f"{result.output_bytes:,} 字节", f"{result.output_bytes:,} bytes") in window.preview.metadata.toolTip()
            window.preview.source_btn.click()
            pump(app)
            assert f"{source_bytes / 1024:.2f} KB" in window.preview.metadata.text()
            window.preview.result_btn.click()
            pump(app)
            assert f"{result.output_bytes / 1024:.2f} KB" in window.preview.metadata.text()
            assert result.search_attempts > 0
            assert tr("主动保留", "Kept") in window.result_detail.text()
            assert tr("输出", "Output") in window.result_detail.text()
            assert tr(f"智能编码尝试 {result.search_attempts} 次", f"Smart attempts {result.search_attempts}") in window.result_detail.text()
            assert tr("（均衡）", "(balanced)") in window.result_detail.text()
            assert tr("主动保留", "Kept") in window.table.item(2, 4).toolTip()
            check_english_widgets(window)
            for target in (result.output_frames - 1, 0, min(2, result.output_frames - 1)):
                window.preview.slider.setValue(target)
                wait_for(app, lambda: window.preview._seek_target is None,
                         description=f"seek to frame {target}")
                assert window.preview.movie.currentFrameNumber() == target
            window.preview.play_btn.click()
            pump(app, .06)
            window.preview.play_btn.click()
            pump(app)
            print("PASS: original/result preview sizes and average fps, result details, smart attempt count, frame preview")

            if screenshot:
                screenshot = screenshot.resolve()
                screenshot.parent.mkdir(parents=True, exist_ok=True)
                # Leave the output field at its documented default for the
                # interface image; this does not modify the saved test results.
                window.output_edit.clear()
                pump(app)
                assert window.grab().save(str(screenshot)), screenshot
                print(f"Screenshot: {screenshot}")

            for width, height in ((1080, 760), (1000, 720)):
                window.resize(width, height)
                pump(app)
                bottom = window.start_btn.mapTo(window, window.start_btn.rect().bottomRight()).y()
                assert bottom < window.height(), (width, height, bottom)
                assert window.preview.metadata.wordWrap()
                check_english_widgets(window)
            print("PASS: primary action visible at 1080x760 and 1000x720")

            # Release decoder handles before TemporaryDirectory cleanup on Windows.
            window.preview.clear_movie()
            pump(app)
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        print("ALL GUI SMOKE CHECKS PASSED")
    finally:
        if window.is_running():
            window.cancel_compression()
            wait_for(app, lambda: not window.is_running(), description="cleanup cancellation")
        window.close()
        pump(app)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshot", type=Path)
    parser.add_argument("--lang", choices=("en", "zh"), default="zh")
    arguments = parser.parse_args()
    run(arguments.screenshot, arguments.lang)
