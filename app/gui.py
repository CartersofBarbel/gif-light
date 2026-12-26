"""Bilingual desktop interface for the GIF compression application.

All image transformations live in engine.py.  Qt's movie decoder is used only
for displaying the source/result and does not participate in GIF encoding.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
import threading
import time

from PySide6.QtCore import Qt, QThread, Signal, QSize, QUrl, QTimer
from PySide6.QtGui import QColor, QDesktopServices, QFont, QMovie, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QButtonGroup, QCheckBox, QComboBox,
    QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLayout,
    QLineEdit, QMainWindow, QMessageBox, QPushButton, QProgressBar,
    QScrollArea, QSizePolicy, QSlider, QSpinBox, QSplitter, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from .engine import CompressOptions, compress_gif, inspect_gif, CancelledError
from .i18n import tr, is_english


def format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.2f} MB"


def result_summary(result) -> str:
    """Show measured results, with graceful fallback for older engine results."""
    removed = getattr(result, "removed_frames", max(0, result.original_frames - result.output_frames))
    retained = getattr(result, "retained_frames", 0) or max(1, result.original_frames - removed)
    summary = tr(
        f"主动保留 {retained} / {result.original_frames} 帧 · 抽掉 {removed} 帧 · 输出 {result.output_frames} 帧"
        f"\n最终 {result.output_bytes / 1024:.2f} KB · 时长 {result.duration_ms / 1000:.2f} 秒",
        f"Kept {retained} / {result.original_frames} source {'frame' if result.original_frames == 1 else 'frames'} · Removed {removed} · Output {result.output_frames} {'frame' if result.output_frames == 1 else 'frames'}"
        f"\nFinal {result.output_bytes / 1024:.2f} KB · Duration {result.duration_ms / 1000:.2f} s",
    )
    attempts = getattr(result, "search_attempts", 0)
    if attempts or getattr(result, "strategy", "") == "smart":
        summary += tr(f" · 智能编码尝试 {attempts} 次", f" · Smart attempts {attempts}")
    if getattr(result, "timing_balanced", False):
        minimum = getattr(result, "min_frame_delay_ms", 0)
        maximum = getattr(result, "max_frame_delay_ms", 0)
        summary += tr(f"\n帧延时 {minimum}–{maximum} ms（均衡）", f"\nFrame delay {minimum}–{maximum} ms (balanced)")
    return summary


def label(text: str, name: str = "", wrap: bool = False) -> QLabel:
    item = QLabel(text)
    if name:
        item.setObjectName(name)
    item.setWordWrap(wrap)
    return item


def button(text: str, name: str = "", tooltip: str = "") -> QPushButton:
    item = QPushButton(text)
    item.setCursor(Qt.CursorShape.PointingHandCursor)
    if name:
        item.setObjectName(name)
    if tooltip:
        item.setToolTip(tooltip)
    return item


def card(title: str, subtitle: str | None = None) -> tuple[QFrame, QVBoxLayout]:
    box = QFrame()
    box.setObjectName("card")
    layout = QVBoxLayout(box)
    layout.setContentsMargins(20, 17, 20, 17)
    layout.setSpacing(10)
    if title:
        layout.addWidget(label(title, "cardTitle"))
    if subtitle:
        layout.addWidget(label(subtitle, "muted", True))
    return box, layout


class Checkerboard(QWidget):
    """The background makes transparent pixels visible instead of black."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(180)
        self.setObjectName("checkerboard")
        self.image = QLabel(self)
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setStyleSheet("background: transparent; border: none;")
        self.empty = QLabel(tr("拖入 GIF，开始预览", "Drop a GIF here to preview"), self)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setStyleSheet("color: #8490a6; background: transparent; border: none;")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.image.setGeometry(self.rect())
        self.empty.setGeometry(self.rect())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#ffffff"))
        tile = 14
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#edf0f5"))
        for y in range(0, self.height(), tile):
            for x in range(0, self.width(), tile):
                if (x // tile + y // tile) % 2 == 0:
                    painter.drawRect(x, y, tile, tile)


class PreviewPanel(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.movie: QMovie | None = None
        self.source: Path | None = None
        self.output: Path | None = None
        self.mode = "source"
        self.info = None
        self._seeking = False
        self._was_playing = False
        self._seek_target = None
        self._seek_resume = False
        self._seek_timer = QTimer(self)
        self._seek_timer.setSingleShot(True)
        self._seek_timer.timeout.connect(self.seek_tick)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 17, 20, 17)
        outer.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(label(tr("帧预览", "Frame preview"), "cardTitle"))
        top.addStretch()
        top.addWidget(label(tr("透明棋盘格", "Transparency grid"), "muted"))
        outer.addLayout(top)

        tabs = QHBoxLayout()
        tabs.setSpacing(5)
        self.source_btn = button(tr("原始 GIF", "Original GIF"), "previewTab")
        self.result_btn = button(tr("压缩结果", "Compressed GIF"), "previewTab")
        self.source_btn.setCheckable(True)
        self.result_btn.setCheckable(True)
        group = QButtonGroup(self)
        group.setExclusive(True)
        group.addButton(self.source_btn)
        group.addButton(self.result_btn)
        self.source_btn.setChecked(True)
        self.result_btn.setEnabled(False)
        self.source_btn.clicked.connect(lambda: self.switch_mode("source"))
        self.result_btn.clicked.connect(lambda: self.switch_mode("output"))
        tabs.addWidget(self.source_btn)
        tabs.addWidget(self.result_btn)
        outer.addLayout(tabs)

        self.canvas = Checkerboard()
        self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        outer.addWidget(self.canvas, 1)
        self.filename = label(tr("尚未选择文件", "No file selected"), "previewFilename")
        self.filename.setMinimumWidth(0)
        outer.addWidget(self.filename)
        self.metadata = label(tr("尺寸 —   ·   帧数 —   ·   时长 —   ·   帧率 —   ·   大小 —", "Size —   ·   Frames —   ·   Duration —   ·   FPS —   ·   File size —"), "muted", True)
        self.metadata.setMinimumWidth(0)
        self.metadata.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        outer.addWidget(self.metadata)

        slider_row = QHBoxLayout()
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.setEnabled(False)
        self.slider.sliderPressed.connect(self.seek_start)
        self.slider.sliderMoved.connect(self.seek)
        self.slider.sliderReleased.connect(self.seek_end)
        self.slider.valueChanged.connect(self.slider_changed)
        self.frame_label = label("0 / 0", "muted")
        self.frame_label.setMinimumWidth(65)
        self.frame_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        slider_row.addWidget(self.slider, 1)
        slider_row.addWidget(self.frame_label)
        outer.addLayout(slider_row)

        controls = QHBoxLayout()
        controls.setSpacing(7)
        self.prev_btn = button("◀", "smallButton", tr("上一帧（暂停播放）", "Previous frame (pauses playback)"))
        self.play_btn = button(tr("播放", "Play"), "playButton")
        self.next_btn = button("▶", "smallButton", tr("下一帧（暂停播放）", "Next frame (pauses playback)"))
        self.prev_btn.setFixedWidth(42)
        self.next_btn.setFixedWidth(42)
        self.play_btn.setMinimumWidth(88)
        self.prev_btn.clicked.connect(lambda: self.step(-1))
        self.next_btn.clicked.connect(lambda: self.step(1))
        self.play_btn.clicked.connect(self.toggle_play)
        controls.addStretch()
        controls.addWidget(self.prev_btn)
        controls.addWidget(self.play_btn)
        controls.addWidget(self.next_btn)
        controls.addStretch()
        outer.addLayout(controls)
        self.set_controls(False)

    def set_controls(self, enabled):
        for item in (self.prev_btn, self.play_btn, self.next_btn, self.slider):
            item.setEnabled(enabled)

    def set_paths(self, source: Path | None, output: Path | None = None, prefer_output=False):
        self.source, self.output = source, output
        self.result_btn.setEnabled(output is not None and output.exists())
        self.mode = "output" if prefer_output and self.result_btn.isEnabled() else "source"
        self.source_btn.setChecked(self.mode == "source")
        self.result_btn.setChecked(self.mode == "output")
        self.load_current()

    def switch_mode(self, mode):
        if self.mode != mode:
            self.mode = mode
            self.load_current()

    def clear_movie(self):
        self._seek_timer.stop()
        self._seek_target = None
        self._seeking = False
        if self.movie:
            old_movie = self.movie
            self.movie = None
            old_movie.blockSignals(True)
            old_movie.stop()
            self.canvas.image.setMovie(None)
            # Close the decoder's QFile now, rather than waiting for deleteLater.
            # Otherwise previewed results can remain locked on Windows.
            old_movie.setFileName("")
            old_movie.deleteLater()
        self.canvas.image.clear()
        self.set_controls(False)
        self.play_btn.setText(tr("播放", "Play"))

    def load_current(self):
        self.clear_movie()
        path = self.output if self.mode == "output" else self.source
        if path is None:
            self.filename.setText(tr("尚未选择文件", "No file selected"))
            self.filename.setToolTip("")
            self.metadata.setText(tr("尺寸 —   ·   帧数 —   ·   时长 —   ·   帧率 —   ·   大小 —", "Size —   ·   Frames —   ·   Duration —   ·   FPS —   ·   File size —"))
            self.metadata.setToolTip("")
            self.frame_label.setText("0 / 0")
            self.slider.setRange(0, 0)
            self.canvas.empty.setText(tr("拖入 GIF，开始预览", "Drop a GIF here to preview"))
            self.canvas.empty.show()
            return
        try:
            self.info = inspect_gif(path)
            self.filename.setText(path.name)
            self.filename.setToolTip(str(path))
            fps_text = (
                tr(f"平均 {self.info.frame_count * 1000 / self.info.duration_ms:.1f} fps",
                   f"Average {self.info.frame_count * 1000 / self.info.duration_ms:.1f} fps")
                if self.info.duration_ms > 0 else tr("平均帧率 —", "Average FPS —")
            )
            self.metadata.setText(
                f"{self.info.width} × {self.info.height} px   ·   "
                + tr(f"{self.info.frame_count} 帧   ·   {self.info.duration_ms / 1000:.2f} 秒",
                     f"{self.info.frame_count} {'frame' if self.info.frame_count == 1 else 'frames'}   ·   {self.info.duration_ms / 1000:.2f} s")
                + f"   ·   {fps_text}"
                f"   ·   {self.info.size_bytes / 1024:.2f} KB"
            )
            self.metadata.setToolTip(
                (tr("压缩结果", "Compressed GIF") if self.mode == "output" else tr("原始 GIF", "Original GIF"))
                + tr(f" · 实际大小 {self.info.size_bytes:,} 字节（{self.info.size_bytes / 1024:.2f} KB）",
                     f" · Actual size {self.info.size_bytes:,} bytes ({self.info.size_bytes / 1024:.2f} KB)")
            )
            self.create_movie(path)
            self.canvas.empty.hide()
            self.slider.setRange(0, max(0, self.info.frame_count - 1))
            self.set_controls(True)
            self.slider.setValue(0)
            self.frame_changed(0)
        except Exception as exc:
            self.clear_movie()
            self.canvas.empty.setText(tr("无法预览该文件\n", "Unable to preview this file\n") + str(exc)[:100])
            self.canvas.empty.show()
            self.metadata.setText(tr("请检查文件是否为有效的 GIF", "Check that this is a valid GIF file."))
            self.metadata.setToolTip("")

    def create_movie(self, path):
        self.movie = QMovie(str(path))
        self.movie.setCacheMode(QMovie.CacheMode.CacheNone)
        self.movie.setScaledSize(self.display_size())
        self.movie.frameChanged.connect(self.frame_changed)
        self.movie.finished.connect(self.finished)
        # Qt's enum argument does not always marshal to Python bound methods
        # across PySide versions. A no-argument lambda keeps the callback safe.
        self.movie.error.connect(lambda: self.movie_error())
        self.canvas.image.setMovie(self.movie)
        if not self.movie.jumpToNextFrame():
            raise ValueError(tr("Qt 无法解码该 GIF 的首帧", "Qt could not decode the first GIF frame."))

    def display_size(self):
        if not self.info:
            return QSize(300, 230)
        max_w = max(100, self.canvas.width() - 24)
        max_h = max(100, self.canvas.height() - 24)
        scale = min(max_w / self.info.width, max_h / self.info.height, 1.0)
        return QSize(max(1, int(self.info.width * scale)), max(1, int(self.info.height * scale)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.movie and self.info:
            self.movie.setScaledSize(self.display_size())

    def frame_changed(self, index):
        if not self._seeking:
            self.slider.blockSignals(True)
            self.slider.setValue(index)
            self.slider.blockSignals(False)
        count = self.info.frame_count if self.info else 0
        self.frame_label.setText(f"{index + 1} / {count}")

    def toggle_play(self):
        if not self.movie:
            return
        if self._seek_target is not None:
            self._seek_resume = not self._seek_resume
            self.play_btn.setText(tr("暂停", "Pause") if self._seek_resume else tr("播放", "Play"))
            return
        if self.movie.state() == QMovie.MovieState.Running:
            self.movie.setPaused(True)
            self.play_btn.setText(tr("播放", "Play"))
        else:
            if self.movie.state() == QMovie.MovieState.NotRunning:
                self.movie.start()
            else:
                self.movie.setPaused(False)
            self.play_btn.setText(tr("暂停", "Pause"))

    def step(self, delta):
        if self.movie and self.info:
            self.movie.setPaused(True)
            self.play_btn.setText(tr("播放", "Play"))
            current = self._seek_target if self._seek_target is not None else max(0, self.movie.currentFrameNumber())
            self.request_seek((current + delta) % self.info.frame_count)

    def seek_start(self):
        if self.movie:
            self._was_playing = self.movie.state() == QMovie.MovieState.Running
            self.movie.setPaused(True)
            self._seeking = True

    def seek(self, index):
        if self.movie:
            self.request_seek(index)

    def slider_changed(self, index):
        if not self._seeking and self.movie and index != self.movie.currentFrameNumber():
            self.movie.setPaused(True)
            self.play_btn.setText(tr("播放", "Play"))
            self.request_seek(index)

    def seek_end(self):
        if self.movie:
            self.request_seek(self.slider.value(), resume=self._was_playing)
            self.play_btn.setText(tr("暂停", "Pause") if self._was_playing else tr("播放", "Play"))

    def request_seek(self, index, resume=False):
        """Seek without CacheAll or unsupported random GIF decoder jumps.

        GIF is sequential; decoding at most a few frames per event-loop turn
        keeps backwards/random seeks usable on large animations with bounded
        memory. Only the movie decoder's current image is retained.
        """
        if not self.movie or not self.info:
            return
        index = max(0, min(int(index), self.info.frame_count - 1))
        self._seek_timer.stop()
        self.movie.setPaused(True)
        self._seek_target = index
        self._seek_resume = resume
        self._seeking = True
        self.slider.blockSignals(True)
        self.slider.setValue(index)
        self.slider.blockSignals(False)
        self._seek_timer.start(0)

    def seek_tick(self):
        if self.movie is None or self._seek_target is None:
            return
        target = self._seek_target
        try:
            if self.movie.currentFrameNumber() > target:
                # A fresh reader safely reconstructs disposal state from frame 0.
                path = self.output if self.mode == "output" else self.source
                old = self.movie
                self.movie = None
                old.blockSignals(True)
                old.stop()
                self.canvas.image.setMovie(None)
                old.setFileName("")
                old.deleteLater()
                self.create_movie(path)
            deadline = time.monotonic() + .015
            decoded = 0
            while self.movie.currentFrameNumber() < target and decoded < 6:
                if not self.movie.jumpToNextFrame():
                    raise ValueError(tr("该帧无法解码", "This frame could not be decoded."))
                decoded += 1
                if time.monotonic() >= deadline:
                    break
            if self.movie.currentFrameNumber() < target:
                self._seek_timer.start(0)
                return
            self._seek_target = None
            self._seeking = False
            self.frame_changed(self.movie.currentFrameNumber())
            if self._seek_resume:
                if self.movie.state() == QMovie.MovieState.NotRunning:
                    self.movie.start()
                else:
                    self.movie.setPaused(False)
        except Exception as exc:
            self._seek_target = None
            self._seeking = False
            self.play_btn.setText(tr("播放", "Play"))
            self.canvas.empty.setText(tr("无法预览所选帧：", "Unable to preview the selected frame: ") + str(exc)[:80])
            self.canvas.empty.show()

    def finished(self):
        self.play_btn.setText(tr("播放", "Play"))

    def movie_error(self):
        if self.movie:
            self.canvas.empty.setText(tr("预览解码失败：", "Preview decoding failed: ") + self.movie.lastErrorString())
            self.canvas.empty.show()
            self.play_btn.setText(tr("播放", "Play"))


class BatchWorker(QThread):
    started_file = Signal(int, str)
    progress_file = Signal(int, int, str)
    done_file = Signal(int, object)
    error_file = Signal(int, str)
    cancelled_file = Signal(int)
    completed = Signal(int, int, bool)

    def __init__(self, jobs, options, parent=None):
        super().__init__(parent)
        self.jobs = jobs
        self.options = options
        self.cancel_event = threading.Event()

    def run(self):
        success = failed = 0
        for row, source, output in self.jobs:
            if self.cancel_event.is_set():
                break
            self.started_file.emit(row, source.name)
            try:
                def callback(percent, message, row=row):
                    self.progress_file.emit(row, max(0, min(100, int(percent))), str(message))
                result = compress_gif(
                    source, output, self.options,
                    progress=callback, cancel_event=self.cancel_event,
                )
                success += 1
                self.done_file.emit(row, result)
            except CancelledError:
                self.cancelled_file.emit(row)
                break
            except Exception as exc:
                failed += 1
                self.error_file.emit(row, str(exc))
        self.completed.emit(success, failed, self.cancel_event.is_set())


class MainWindow(QMainWindow):
    def __init__(self, paths: list[str] | None = None):
        super().__init__()
        self.setWindowTitle(tr("GIF 轻压 1.3.0 · 透明动图压缩工具", "GIF Light 1.3.0 · Transparent GIF Compressor"))
        self.setMinimumSize(1000, 720)
        screen = QApplication.primaryScreen()
        if screen:
            available = screen.availableGeometry()
            self.resize(min(1280, available.width() - 24), min(870, available.height() - 48))
        else:
            self.resize(1280, 800)
        self.setAcceptDrops(True)
        self.paths: list[Path] = []
        self.results: dict[str, object] = {}
        self.worker: BatchWorker | None = None
        self.jobs = []
        self._finished_jobs = 0
        self._close_when_finished = False
        self._last_output_dir: Path | None = None
        self._job_errors: list[str] = []
        self._job_warnings: list[str] = []
        self._build()
        self.setStyleSheet(
            STYLESHEET.replace('"Microsoft YaHei UI", "Segoe UI"', '"Segoe UI", "Microsoft YaHei UI"')
            if is_english() else STYLESHEET
        )
        self.refresh_count()
        if paths:
            QTimer.singleShot(0, lambda: self.add_paths(paths))

    def _build(self):
        root = QWidget()
        root.setObjectName("appRoot")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(26, 22, 26, 18)
        outer.setSpacing(18)
        header = QHBoxLayout()
        logo = label("G", "logo")
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setFixedSize(49, 49)
        header.addWidget(logo)
        titles = QVBoxLayout()
        titles.setSpacing(3)
        titles.addWidget(label(tr("GIF 轻压", "GIF Light"), "appTitle"))
        titles.addWidget(label(tr("让动图更轻，让透明与节奏完整保留。", "Lighter GIFs. Clear transparency. Natural timing."), "muted"))
        header.addLayout(titles)
        header.addStretch()
        header.addWidget(label(tr("本地处理  ·  无需上传", "Local processing · No uploads"), "badge"))
        outer.addLayout(header)

        columns = QHBoxLayout()
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(18)
        left = QVBoxLayout()
        left.setSpacing(16)

        files_card, files_layout = card("")
        files_card.setMinimumWidth(590)
        files_top = QHBoxLayout()
        files_top.addWidget(label(tr("待处理文件", "Files"), "cardTitle"))
        self.count_label = label(tr("0 个文件", "0 files"), "muted")
        files_top.addWidget(self.count_label)
        files_top.addStretch()
        self.add_btn = button(tr("＋ 添加 GIF", "+ Add GIF"), "accentButton")
        self.folder_btn = button(tr("添加文件夹", "Add folder"))
        self.remove_btn = button(tr("移除", "Remove"))
        self.clear_btn = button(tr("清空", "Clear"))
        for item in (self.add_btn, self.folder_btn, self.remove_btn, self.clear_btn):
            files_top.addWidget(item)
        files_layout.addLayout(files_top)
        self.add_btn.clicked.connect(self.choose_files)
        self.folder_btn.clicked.connect(self.choose_folder)
        self.remove_btn.clicked.connect(self.remove_selected)
        self.clear_btn.clicked.connect(self.clear_files)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels([tr("GIF 文件", "GIF file"), tr("原大小", "Original"), tr("结果大小", "Result"), tr("变化", "Change"), tr("状态", "Status")])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(False)
        self.table.setMinimumHeight(155)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, width in ((1, 85), (2, 85), (3, 68), (4, 105)):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(col, width)
        self.table.verticalHeader().setDefaultSectionSize(43)
        self.table.itemSelectionChanged.connect(self.selection_changed)
        self.table.itemDoubleClicked.connect(self.show_file_details)
        files_layout.addWidget(self.table, 1)
        self.empty_hint = label(tr("也可以将 GIF 或文件夹直接拖到窗口中 · 支持批量处理", "Drag GIFs or folders into the window · Batch processing supported"), "muted")
        files_layout.addWidget(self.empty_hint)
        left.addWidget(files_card, 1)

        settings_card, settings = card(tr("压缩设置", "Compression"))
        pipeline = label(tr("① 调整尺寸     →     ② 降低色深     →     ③ 抽帧", "① Resize     →     ② Reduce colors     →     ③ Remove frames"), "pipeline")
        settings.addWidget(pipeline)

        resize_row = QHBoxLayout()
        self.resize_check = QCheckBox(tr("拉伸到 300 × 300 px", "Stretch to 300 × 300 px"))
        self.resize_check.setToolTip(tr("最先执行，强制拉伸为正方形；不会按比例留白。", "Runs first. Stretches to a square without padding or preserving the aspect ratio."))
        resize_row.addWidget(self.resize_check)
        resize_row.addStretch()
        resize_row.addWidget(label(tr("强制拉伸，不保留宽高比", "Stretches the aspect ratio"), "muted"))
        settings.addLayout(resize_row)

        color_row = QHBoxLayout()
        self.colors_check = QCheckBox(tr("降低色深（先于抽帧）", "Reduce colors (before frames)"))
        self.colors_check.setChecked(True)
        color_row.addWidget(self.colors_check)
        color_row.addStretch()
        self.colors_combo = QComboBox()
        for colors, bits, desc in (
            (256, 8, tr("完整", "Full")), (128, 7, tr("轻度", "Light")), (64, 6, tr("细腻", "Detailed")),
            (32, 5, tr("推荐", "Recommended")), (16, 4, tr("强力", "Compact")), (8, 3, tr("极简", "Minimal")),
            (4, 2, tr("4 色", "Limited")), (2, 1, tr("2 色", "Two-tone")),
        ):
            self.colors_combo.addItem(tr(f"{colors} 色 · {bits} bit  {desc}", f"{colors} colors · {bits} bit  {desc}"), colors)
        self.colors_combo.setCurrentIndex(3)
        self.colors_combo.setMinimumWidth(210 if is_english() else 185)
        self.colors_check.toggled.connect(self.colors_combo.setEnabled)
        color_row.addWidget(self.colors_combo)
        settings.addLayout(color_row)

        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFixedHeight(1)
        settings.addWidget(divider)
        frame_row = QHBoxLayout()
        frame_row.addWidget(label(tr("抽帧方式", "Frame mode")))
        frame_row.addStretch()
        self.mode_combo = QComboBox()
        self.mode_combo.addItem(tr("智能压缩（尽量少抽帧）", "Smart (keep more frames)"), "smart")
        self.mode_combo.addItem(tr("固定抽帧", "Fixed frame removal"), "fixed")
        self.mode_combo.addItem(tr("自动压到指定大小", "Repeat to target size"), "target")
        self.mode_combo.addItem(tr("不抽帧", "Keep all frames"), "none")
        self.mode_combo.setMinimumWidth(240)
        self.mode_combo.currentIndexChanged.connect(self.update_mode_controls)
        frame_row.addWidget(self.mode_combo)
        settings.addLayout(frame_row)

        self.frame_options = QWidget()
        fo = QHBoxLayout(self.frame_options)
        fo.setContentsMargins(0, 0, 0, 0)
        self.stride_label = label(tr("抽帧间隔", "Interval"))
        fo.addWidget(self.stride_label)
        self.stride_combo = QComboBox()
        for stride in range(2, 8):
            self.stride_combo.addItem(tr(f"每 {stride} 帧抽掉 1 帧", f"Drop 1 of every {stride} frames"), stride)
        self.stride_combo.setMinimumWidth(190 if is_english() else 165)
        fo.addWidget(self.stride_combo)
        fo.addStretch()
        self.target_label = label(tr("目标", "Target"))
        self.target_spin = QSpinBox()
        self.target_spin.setRange(1, 1024 * 1024)
        self.target_spin.setValue(300)
        self.target_spin.setSuffix(" KB")
        self.target_spin.setMinimumWidth(114)
        self.target_spin.setToolTip(tr("1 KB = 1024 字节。体积按实际编码文件计算。", "1 KB = 1024 bytes. File sizes are measured after encoding."))
        fo.addWidget(self.target_label)
        fo.addWidget(self.target_spin)
        settings.addWidget(self.frame_options)
        self.mode_hint = label(tr("保留帧累加被跳过帧的停留时间，GIF 总时长保持不变。", "Removed frames' delays are added to retained frames. Total GIF duration stays the same."), "hint", True)
        settings.addWidget(self.mode_hint)
        self.stride_combo.currentIndexChanged.connect(self.update_mode_controls)
        left.addWidget(settings_card)

        output_card, output_layout = card("")
        out_top = QHBoxLayout()
        out_top.addWidget(label(tr("输出位置", "Output folder"), "cardTitle"))
        out_top.addStretch()
        out_top.addWidget(label(tr("保留原文件 · 自动避免重名", "Originals preserved · Unique output names"), "muted"))
        output_layout.addLayout(out_top)
        out_row = QHBoxLayout()
        self.output_edit = QLineEdit()
        self.output_edit.setPlaceholderText(tr("默认保存到每个源文件同级的「GIF压缩结果」文件夹", "Default folder \"GIF Results\" beside each source GIF"))
        self.output_edit.setClearButtonEnabled(True)
        self.output_btn = button(tr("选择…", "Browse…"))
        self.output_btn.clicked.connect(self.choose_output)
        out_row.addWidget(self.output_edit, 1)
        out_row.addWidget(self.output_btn)
        output_layout.addLayout(out_row)
        left.addWidget(output_card)

        # The settings column scrolls independently, so the main action at the
        # bottom right stays visible on laptops and high-DPI Windows displays.
        left.setContentsMargins(0, 0, 0, 0)
        left.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        left_content = QWidget()
        left_content.setObjectName("contentRoot")
        left_content.setLayout(left)
        left_scroll = QScrollArea()
        left_scroll.setObjectName("contentScroll")
        left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        left_scroll.setWidgetResizable(True)
        left_scroll.setWidget(left_content)
        left_scroll.setMinimumWidth(590)
        columns.addWidget(left_scroll, 7)
        right = QVBoxLayout()
        right.setSpacing(16)
        self.preview = PreviewPanel()
        self.preview.setMinimumWidth(330)
        self.preview.setMaximumWidth(510)
        preview_scroll = QScrollArea()
        preview_scroll.setObjectName("contentScroll")
        preview_scroll.setFrameShape(QFrame.Shape.NoFrame)
        preview_scroll.setWidgetResizable(True)
        preview_scroll.setWidget(self.preview)
        preview_scroll.setMinimumHeight(180)
        preview_scroll.setMinimumWidth(330)
        right.addWidget(preview_scroll, 1)

        progress_card, progress_layout = card(tr("压缩进度", "Progress"))
        self.progress_title = label(tr("准备就绪", "Ready"), "progressTitle")
        self.progress_detail = label(tr("添加 GIF 并选择设置，即可开始。", "Add GIFs and choose your settings to begin."), "muted", True)
        progress_layout.addWidget(self.progress_title)
        progress_layout.addWidget(self.progress_detail)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("%p%")
        self.progress_bar.setFixedHeight(18)
        progress_layout.addWidget(self.progress_bar)
        self.stage_label = label(tr("当前文件  —", "Current file —"), "muted", True)
        self.stage_label.setMinimumWidth(0)
        progress_layout.addWidget(self.stage_label)
        self.result_detail = label(tr("完成后显示保留 / 移除帧数、实际体积与智能尝试次数。", "Results will show kept / removed frames, file size and Smart attempts."), "hint", True)
        self.result_detail.setMinimumWidth(0)
        progress_layout.addWidget(self.result_detail)
        run_row = QHBoxLayout()
        self.start_btn = button(tr("开始压缩", "Compress"), "primaryButton")
        self.cancel_btn = button(tr("取消", "Cancel"))
        self.cancel_btn.setEnabled(False)
        self.start_btn.setMinimumHeight(43)
        self.cancel_btn.setMinimumHeight(43)
        self.start_btn.clicked.connect(self.start_compression)
        self.cancel_btn.clicked.connect(self.cancel_compression)
        run_row.addWidget(self.start_btn, 1)
        run_row.addWidget(self.cancel_btn)
        progress_layout.addLayout(run_row)
        self.open_btn = button(tr("打开结果文件夹", "Open results folder"), "openButton")
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(self.open_output)
        progress_layout.addWidget(self.open_btn)
        right.addWidget(progress_card)
        columns.addLayout(right, 4)
        outer.addLayout(columns, 1)

        footer = QHBoxLayout()
        footer.addWidget(label(tr("透明背景保护  ·  不改变总时长  ·  离线批量处理", "Transparency preserved · Duration unchanged · Offline batch processing"), "footer"))
        footer.addStretch()
        footer.addWidget(label(tr("GIF 轻压  1.3.0", "GIF Light  1.3.0"), "footer"))
        outer.addLayout(footer)
        self.update_mode_controls()

    def choose_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr("添加 GIF 文件", "Add GIF files"), "", tr("GIF 动图 (*.gif *.GIF)", "GIF animations (*.gif *.GIF)"), options=self.dialog_options())
        self.add_paths(paths)

    def choose_folder(self):
        directory = QFileDialog.getExistingDirectory(self, tr("添加文件夹（包含子文件夹中的 GIF）", "Add a folder (includes GIFs in subfolders)"), options=self.dialog_options())
        if directory:
            self.add_paths([directory])

    def choose_output(self):
        directory = QFileDialog.getExistingDirectory(self, tr("选择输出文件夹", "Choose an output folder"), self.output_edit.text(), options=self.dialog_options())
        if directory:
            self.output_edit.setText(directory)

    @staticmethod
    def dialog_options():
        # Use Qt's English controls for the English build even on a Chinese
        # Windows installation. The Chinese build keeps the native dialogs.
        return QFileDialog.Option.DontUseNativeDialog if is_english() else QFileDialog.Option(0)

    def add_paths(self, paths):
        if self.is_running():
            return
        existing = {str(p).casefold() for p in self.paths}
        candidates = []
        for entry in paths:
            path = Path(entry)
            if path.is_dir():
                try:
                    candidates.extend(p for p in path.rglob("*") if p.is_file() and p.suffix.casefold() == ".gif")
                except OSError:
                    pass
            else:
                candidates.append(path)
        added = 0
        for source in candidates:
            try:
                source = source.resolve()
                key = str(source).casefold()
                if key in existing or not source.is_file() or source.suffix.casefold() != ".gif":
                    continue
                size = source.stat().st_size
            except OSError:
                continue
            existing.add(key)
            self.paths.append(source)
            row = self.table.rowCount()
            self.table.insertRow(row)
            for col, text in enumerate((source.name, format_size(size), "—", "—", tr("等待处理", "Waiting"))):
                cell = QTableWidgetItem(text)
                cell.setToolTip(str(source) if col == 0 else text)
                if col:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, col, cell)
            self.table.item(row, 4).setForeground(QColor("#8490a6"))
            added += 1
        self.refresh_count()
        if self.paths and self.table.currentRow() < 0:
            self.table.selectRow(0)
        if added:
            self.progress_title.setText(tr("准备就绪", "Ready"))
            self.progress_detail.setText(tr(
                f"已添加 {added} 个 GIF，当前共 {len(self.paths)} 个文件。",
                f"Added {added} {'GIF' if added == 1 else 'GIFs'}. {len(self.paths)} {'file' if len(self.paths) == 1 else 'files'} in the queue.",
            ))

    def refresh_count(self):
        total = 0
        for path in self.paths:
            try:
                total += path.stat().st_size
            except OSError:
                pass
        self.count_label.setText(tr(f"{len(self.paths)} 个 · {format_size(total)}", f"{len(self.paths)} {'file' if len(self.paths) == 1 else 'files'} · {format_size(total)}"))
        self.start_btn.setEnabled(bool(self.paths) and not self.is_running())

    def remove_selected(self):
        if self.is_running():
            return
        rows = sorted({item.row() for item in self.table.selectedItems()}, reverse=True)
        for row in rows:
            self.results.pop(str(self.paths[row]), None)
            self.paths.pop(row)
            self.table.removeRow(row)
        self.refresh_count()
        self.selection_changed()

    def clear_files(self):
        if self.is_running():
            return
        self.paths.clear()
        self.results.clear()
        self.table.setRowCount(0)
        self.preview.set_paths(None)
        self.refresh_count()

    def selection_changed(self):
        row = self.table.currentRow()
        if 0 <= row < len(self.paths):
            path = self.paths[row]
            result = self.results.get(str(path))
            self.preview.set_paths(path, Path(result.output) if result else None)
            self.result_detail.setText(result_summary(result) if result else tr("完成后显示保留 / 移除帧数、实际体积与智能尝试次数。", "Results will show kept / removed frames, file size and Smart attempts."))
            self.result_detail.setToolTip(result.message if result else "")
        else:
            self.preview.set_paths(None)
            self.result_detail.setText(tr("完成后显示保留 / 移除帧数、实际体积与智能尝试次数。", "Results will show kept / removed frames, file size and Smart attempts."))
            self.result_detail.setToolTip("")

    def show_file_details(self, item):
        if item.column() == 4:
            message = self.table.item(item.row(), 4).toolTip()
            if message:
                QMessageBox.information(self, tr("处理详情", "Processing details"), message)

    def update_mode_controls(self):
        mode = self.mode_combo.currentData()
        smart = mode == "smart"
        busy = self.is_running()
        self.frame_options.setVisible(mode != "none")
        self.target_label.setVisible(mode in ("smart", "target"))
        self.target_spin.setVisible(mode in ("smart", "target"))
        self.stride_label.setVisible(mode in ("fixed", "target"))
        self.stride_combo.setVisible(mode in ("fixed", "target"))
        self.stride_label.setText(tr("每轮抽帧", "Per pass") if mode == "target" else tr("抽帧间隔", "Interval"))
        self.target_label.setText(tr("目标（小于）", "Target (<)") if smart else tr("目标", "Target"))
        if smart:
            self.colors_check.setChecked(True)
        self.colors_check.setText(tr("降低色深（智能模式必选）", "Reduce colors (required for Smart)") if smart else tr("降低色深（先于抽帧）", "Reduce colors (before frames)"))
        self.colors_check.setEnabled(not busy and not smart)
        self.colors_combo.setEnabled(not busy and self.colors_check.isChecked())
        self.colors_check.setToolTip(tr("智能压缩需要指定色深；色数可自由选择。", "Smart compression requires color reduction. You can choose the color count.") if smart else tr("降低色深在抽帧之前执行。", "Color reduction runs before frame removal."))
        stride = self.stride_combo.currentData()
        if smart:
            self.mode_hint.setText(tr("优先保持均匀节奏并尽量少删，按所选色深实际试压。体积以实测为准，总时长不变。", "Smart prioritizes even timing and keeping more frames at your chosen color count. Size is measured after encoding. Total duration is preserved."))
            self.target_spin.setToolTip(tr("1 KB = 1024 字节。智能模式要求最终文件严格小于目标；无法达到时会明确提示。", "1 KB = 1024 bytes. Smart requires a result strictly below the target. Unreachable targets are clearly reported."))
        elif mode == "target":
            self.mode_hint.setText(tr(
                f"每轮按每 {stride} 帧抽掉 1 帧，直至 ≤ 目标。不足 {stride} 帧仍超限时继续逐帧减少。延时合并，总时长不变。",
                f"Drops 1 of every {stride} frames per pass until the target is met. If fewer than {stride} remain, removes one at a time. Delays are merged. Total duration stays the same.",
            ))
            self.target_spin.setToolTip(tr("1 KB = 1024 字节。循环抽帧直至 ≤ 目标或仅剩 1 帧；无法达到时会明确提示。", "1 KB = 1024 bytes. Repeats frame removal until the result is at or below the target, or only one frame remains. Unreachable targets are reported."))
        elif mode == "none":
            self.mode_hint.setText(tr("保留所有动画帧，仅执行已勾选的尺寸与色深处理，并优化 GIF 存储。", "Keeps all animation frames. Applies enabled resize / color options and optimizes GIF storage."))
        else:
            self.mode_hint.setText(tr(
                f"每完整 {stride} 帧抽掉最后 1 帧，末组不足 {stride} 帧保留。延时并入前一保留帧，总时长不变。",
                f"Drops the last frame in each full group of {stride}. An incomplete final group is kept. Removed delays are added to the preceding frame. Total duration stays the same.",
            ))

    def is_running(self):
        return self.worker is not None and self.worker.isRunning()

    def set_busy(self, busy):
        for control in (
            self.add_btn, self.folder_btn, self.remove_btn, self.clear_btn,
            self.resize_check, self.mode_combo,
            self.stride_combo, self.target_spin, self.output_edit, self.output_btn,
        ):
            control.setEnabled(not busy)
        self.colors_check.setEnabled(not busy and self.mode_combo.currentData() != "smart")
        self.colors_combo.setEnabled(not busy and self.colors_check.isChecked())
        self.start_btn.setEnabled(not busy and bool(self.paths))
        self.cancel_btn.setEnabled(busy)

    def start_compression(self):
        if self.is_running() or not self.paths:
            return
        text = self.output_edit.text().strip()
        output_dir = Path(text).expanduser().resolve() if text else None
        if output_dir is not None and output_dir.exists() and not output_dir.is_dir():
            QMessageBox.warning(self, tr("输出位置不可用", "Output folder unavailable"), tr("输出位置是一个文件，请选择文件夹。", "This path is a file. Choose a folder instead."))
            return
        options = CompressOptions(
            resize_300=self.resize_check.isChecked(),
            colors=self.colors_combo.currentData() if self.colors_check.isChecked() else None,
            frame_mode=self.mode_combo.currentData(),
            stride=self.stride_combo.currentData(), target_kb=self.target_spin.value(),
        )
        self.jobs = []
        reserved = set()
        for row, source in enumerate(self.paths):
            directory = output_dir if output_dir is not None else source.parent / tr("GIF压缩结果", "GIF Results")
            destination = directory / (source.stem + "_compressed.gif")
            suffix = 2
            while destination.exists() or str(destination).casefold() in reserved:
                destination = directory / (source.stem + f"_compressed_{suffix}.gif")
                suffix += 1
            reserved.add(str(destination).casefold())
            self.jobs.append((row, source, destination))
            self.set_status(row, tr("排队中", "Queued"), "#8490a6")
            for col in (2, 3):
                self.table.item(row, col).setText("—")
        self.results.clear()
        self.result_detail.setText(tr("处理中，完成后显示实际保留 / 移除帧数与文件体积。", "Processing. Measured frame counts and file size will appear when finished."))
        self.result_detail.setToolTip("")
        self._job_errors = []
        self._job_warnings = []
        self._finished_jobs = 0
        self.progress_bar.setValue(0)
        self.progress_title.setText(tr(f"正在处理 1 / {len(self.jobs)}", f"Processing 1 / {len(self.jobs)}"))
        self.progress_detail.setText(tr("准备压缩引擎…", "Preparing the compression engine…"))
        self.set_busy(True)
        self.worker = BatchWorker(self.jobs, options, self)
        self.worker.started_file.connect(self.file_started)
        self.worker.progress_file.connect(self.file_progress)
        self.worker.done_file.connect(self.file_done)
        self.worker.error_file.connect(self.file_error)
        self.worker.cancelled_file.connect(self.file_cancelled)
        self.worker.completed.connect(self.batch_completed)
        self.worker.finished.connect(self.worker_finished)
        self.worker.start()

    def set_status(self, row, text, color, tooltip=None):
        item = self.table.item(row, 4)
        if item:
            item.setText(text)
            item.setForeground(QColor(color))
            item.setToolTip(tooltip if tooltip is not None else text)

    def file_started(self, row, filename):
        self.set_status(row, tr("处理中", "Processing"), "#6757db")
        self.progress_title.setText(tr(f"正在处理 {self._finished_jobs + 1} / {len(self.jobs)}", f"Processing {self._finished_jobs + 1} / {len(self.jobs)}"))
        self.progress_detail.setText(filename)
        self.progress_detail.setToolTip(str(self.paths[row]))

    def file_progress(self, row, percent, message):
        self.set_status(row, tr(f"处理中 {percent}%", f"Processing {percent}%"), "#6757db", message)
        self.stage_label.setText(message)
        total = int((self._finished_jobs + percent / 100) * 100 / max(1, len(self.jobs)))
        self.progress_bar.setValue(total)

    def file_done(self, row, result):
        self._finished_jobs += 1
        source = self.paths[row]
        self.results[str(source)] = result
        self.table.item(row, 2).setText(format_size(result.output_bytes))
        ratio = (1 - result.output_bytes / result.original_bytes) * 100 if result.original_bytes else 0
        change = f"−{ratio:.1f}%" if ratio >= 0 else f"+{-ratio:.1f}%"
        self.table.item(row, 3).setText(change)
        self.table.item(row, 3).setForeground(QColor("#16836b" if ratio >= 0 else "#b37b18"))
        details = result_summary(result) + "\n\n" + result.message
        self.table.item(row, 2).setToolTip(details)
        if result.target_met:
            self.set_status(row, tr("已完成", "Done"), "#16836b", details)
        else:
            self.set_status(row, tr("未达目标", "Target missed"), "#b37b18", details)
            self._job_warnings.append(tr(f"{source.name}：{result.message}", f"{source.name}: {result.message}"))
        self._last_output_dir = Path(result.output).parent
        self.open_btn.setEnabled(True)
        self.progress_bar.setValue(int(self._finished_jobs * 100 / len(self.jobs)))
        if self.table.currentRow() == row:
            self.preview.set_paths(source, Path(result.output), prefer_output=True)
            self.result_detail.setText(result_summary(result))
            self.result_detail.setToolTip(result.message)

    def file_error(self, row, message):
        self._finished_jobs += 1
        self._job_errors.append(tr(f"{self.paths[row].name}：{message}", f"{self.paths[row].name}: {message}"))
        self.set_status(row, tr("失败 · 双击详情", "Failed · details"), "#c3475c", message)
        self.progress_bar.setValue(int(self._finished_jobs * 100 / len(self.jobs)))

    def file_cancelled(self, row):
        self.set_status(row, tr("已取消", "Cancelled"), "#8490a6")

    def batch_completed(self, success, failed, cancelled):
        if cancelled:
            self.progress_title.setText(tr("已取消后续处理", "Remaining jobs cancelled"))
            self.progress_detail.setText(tr(f"已完成 {success} 个文件，失败 {failed} 个；已完成结果已保留。", f"Completed {success}, failed {failed}. Finished results have been kept."))
            for row, _, _ in self.jobs:
                if self.table.item(row, 4).text() == tr("排队中", "Queued"):
                    self.set_status(row, tr("未处理", "Not processed"), "#8490a6")
        else:
            self.progress_bar.setValue(100)
            self.progress_title.setText(tr("批量处理完成", "Batch complete") if len(self.jobs) > 1 else tr("处理完成", "Complete"))
            warnings = tr(f"，{len(self._job_warnings)} 个未达目标", f", {len(self._job_warnings)} {'target' if len(self._job_warnings) == 1 else 'targets'} missed") if self._job_warnings else ""
            self.progress_detail.setText(tr(f"成功 {success} 个，失败 {failed} 个{warnings}。选择文件查看压缩结果。", f"Succeeded {success}, failed {failed}{warnings}. Select a file to view its result."))
        if self._job_errors:
            self.stage_label.setText(tr("部分文件失败，可双击列表中的状态查看原因。", "Some files failed. Double-click a status in the list for details."))
        elif self._job_warnings:
            self.stage_label.setText(tr("已保存可用结果。请查看详情，尝试降低色数、调整尺寸或调高目标。", "An available result was saved. Check the details. Try fewer colors, a different resolution or a higher target."))
        else:
            self.stage_label.setText(tr("结果已保存，原始 GIF 保持完整。", "Results saved. Original GIFs are preserved.") if success else tr("当前文件未写入结果。", "No result was written for the current file."))

    def worker_finished(self):
        self.set_busy(False)
        self.cancel_btn.setText(tr("取消", "Cancel"))
        if self._close_when_finished:
            QTimer.singleShot(0, self.close)

    def cancel_compression(self):
        if self.is_running():
            self.worker.cancel_event.set()
            self.cancel_btn.setEnabled(False)
            self.cancel_btn.setText(tr("正在取消…", "Cancelling…"))
            self.stage_label.setText(tr("正在安全停止，已完成的文件会保留。", "Stopping safely. Completed results will be kept."))

    def open_output(self):
        row = self.table.currentRow()
        result = self.results.get(str(self.paths[row])) if 0 <= row < len(self.paths) else None
        directory = Path(result.output).parent if result else self._last_output_dir
        if directory and directory.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and not self.is_running():
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not self.is_running():
            self.add_paths([url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()])
            event.acceptProposedAction()

    def closeEvent(self, event):
        if self.is_running():
            self._close_when_finished = True
            self.cancel_compression()
            event.ignore()
        else:
            self.preview.clear_movie()
            event.accept()


STYLESHEET = """
QWidget { color: #243149; font-family: "Microsoft YaHei UI", "Segoe UI"; font-size: 12px; }
QMainWindow, QWidget#appRoot { background: #f4f6fb; }
QWidget#contentRoot, QScrollArea#contentScroll { background: #f4f6fb; border: none; }
QFrame#card { background: #ffffff; border: 1px solid #e2e7f0; border-radius: 13px; }
QLabel { background: transparent; border: none; }
QLabel#appTitle { font-size: 25px; font-weight: 700; color: #1e2844; }
QLabel#logo { background: #7261df; color: white; font-size: 31px; font-weight: 700; border-radius: 13px; }
QLabel#cardTitle { color: #26324a; font-size: 15px; font-weight: 700; }
QLabel#muted { color: #7c879d; font-size: 11px; }
QLabel#badge { background: #eae7fb; color: #7160ca; padding: 8px 13px; border-radius: 13px; font-size: 11px; }
QLabel#pipeline { background: #f2f0fc; color: #7765c6; padding: 8px 10px; border-radius: 6px; font-size: 11px; }
QLabel#hint { color: #7a85a0; font-size: 11px; }
QLabel#footer { color: #939db1; font-size: 10px; }
QLabel#progressTitle { color: #6757d4; font-size: 16px; font-weight: 600; }
QLabel#previewFilename { color: #39465d; font-size: 12px; font-weight: 600; }
QPushButton { background: #ffffff; border: 1px solid #dce2ed; border-radius: 6px; padding: 7px 11px; color: #4b5871; }
QPushButton:hover { background: #f0f2fa; border-color: #b6b2d5; }
QPushButton:pressed { background: #e8e6f7; }
QPushButton:disabled { color: #aeb6c6; background: #f3f5f9; border-color: #e7eaf1; }
QPushButton#accentButton { color: #7560d2; background: #f1edff; border-color: #ddd5ff; }
QPushButton#accentButton:hover { background: #e8e0ff; }
QPushButton#primaryButton { color: white; background: #7360dd; border-color: #7360dd; font-size: 14px; font-weight: 600; }
QPushButton#primaryButton:hover { background: #6552cf; }
QPushButton#primaryButton:disabled { background: #b8b0dc; border-color: #b8b0dc; color: #f7f5ff; }
QPushButton#previewTab { border: 1px solid #e6e9f2; color: #8690a4; background: #f6f7fb; padding: 8px; }
QPushButton#previewTab:checked { background: #efebff; color: #7057d7; border-color: #dfd6ff; font-weight: 600; }
QPushButton#playButton { color: #735cd3; background: #f2edff; border-color: #ded6fb; }
QPushButton#smallButton { color: #7b7e9b; padding: 7px; }
QPushButton#openButton { color: #7564cc; border: none; padding: 4px; }
QPushButton#openButton:hover { background: #f4f0ff; }
QPushButton#openButton:disabled { color: #aeb6c6; }
QComboBox, QSpinBox, QLineEdit { background: #f9faff; border: 1px solid #dfe4ee; border-radius: 6px; padding: 6px 9px; min-height: 20px; selection-background-color: #dcd5ff; }
QComboBox:hover, QSpinBox:hover, QLineEdit:focus { border-color: #aea2df; }
QComboBox:disabled, QSpinBox:disabled, QLineEdit:disabled { color: #aab2c2; background: #f4f5f8; }
QComboBox QAbstractItemView { background: white; selection-background-color: #ece6ff; selection-color: #6553b9; border: 1px solid #ddd8ed; }
QCheckBox { spacing: 9px; color: #45516a; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #cbd2df; border-radius: 4px; background: white; }
QCheckBox::indicator:checked { background: #7a66dd; border-color: #7a66dd; image: none; }
QCheckBox::indicator:checked:hover { background: #6653ca; }
QCheckBox::indicator:disabled { background: #e7e8ee; border-color: #d6d9e2; }
QCheckBox::indicator:checked:disabled { background: #b5a7e7; border-color: #b5a7e7; }
QFrame#divider { background: #edf0f6; border: none; }
QTableWidget { background: white; border: none; selection-background-color: #efebff; selection-color: #4e408d; outline: 0; }
QTableWidget::item { border-bottom: 1px solid #f1f3f8; padding: 5px 7px; }
QTableWidget::item:selected { background: #f0ecff; color: #4b3e89; }
QHeaderView::section { background: #f7f8fc; color: #8891a5; border: none; border-bottom: 1px solid #edf0f5; padding: 9px 6px; font-size: 11px; }
QProgressBar { background: #eeedf7; border: none; border-radius: 5px; text-align: center; color: #585174; font-size: 10px; }
QProgressBar::chunk { background: #b1a3ee; border-radius: 5px; }
QSlider::groove:horizontal { height: 4px; background: #e5e8f0; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #a392e2; border-radius: 2px; }
QSlider::handle:horizontal { background: #7c68d7; border: 2px solid white; width: 12px; height: 12px; margin: -6px 0; border-radius: 7px; }
QScrollBar:vertical { background: #f4f5fa; width: 9px; margin: 0; border-radius: 4px; }
QScrollBar::handle:vertical { background: #d2d7e3; min-height: 30px; border-radius: 4px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QToolTip { background: #28324b; color: white; border: none; padding: 6px; }
"""
