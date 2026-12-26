"""GIF compression with explicit, disposal-safe full-frame reconstruction.

Pillow is used only for decoding and writing already-indexed single images.
No Pillow quantize, resize, thumbnail, adaptive palette, or RGBA-to-P conversion
is used. Resampling and palette reduction are performed by native Gifsicle.
Every sampled image is a fully composited snapshot, with a transparent index
and explicit restore-to-background disposal. Delays are summed as integers in
GIF's native 1/100 second units, including a final incomplete sampling group.
"""
from __future__ import annotations

from dataclasses import dataclass
from bisect import bisect_left
from io import BytesIO
from pathlib import Path
import math
import os
import shutil
import struct
import subprocess
import tempfile
import threading
from typing import Callable

from PIL import Image

from .i18n import tr, is_english


class CancelledError(Exception):
    """The user cancelled a job; its destination has not been committed."""


class CompressionError(Exception):
    """An input or native processing error that can be displayed to the user."""


@dataclass(frozen=True)
class CompressOptions:
    resize_300: bool = False
    colors: int | None = 32
    frame_mode: str = "smart"
    stride: int = 2
    target_kb: int = 300


@dataclass(frozen=True)
class GifInfo:
    width: int
    height: int
    frame_count: int
    duration_ms: int
    size_bytes: int
    loop: int | None


@dataclass(frozen=True)
class CompressionResult:
    source: Path
    output: Path
    original_bytes: int
    output_bytes: int
    original_frames: int
    output_frames: int
    duration_ms: int
    rounds: int
    target_met: bool
    message: str
    removed_frames: int = 0
    search_attempts: int = 0
    strategy: str = ""
    retained_frames: int = 0
    timing_balanced: bool = False
    min_frame_delay_ms: int = 0
    max_frame_delay_ms: int = 0


@dataclass
class _Frame:
    image: bytes  # image descriptor, local palette, LZW subblocks
    delay: int  # centiseconds, potentially above a single GCE's 65535 limit
    transparent: bool


@dataclass
class _Document:
    header: bytes
    frames: list[_Frame]
    loop: int | None
    has_transparency: bool


def _check_cancel(event: threading.Event | None) -> None:
    if event is not None and event.is_set():
        raise CancelledError(tr("已取消，未写入当前文件。", "Cancelled. The current output file was not written."))


def _subblocks_end(data: bytes, pos: int) -> int:
    while True:
        if pos >= len(data):
            raise CompressionError(tr("GIF 数据不完整：缺少数据块。", "The GIF data is incomplete. A data block is missing."))
        size = data[pos]
        pos += 1
        if not size:
            return pos
        pos += size
        if pos > len(data):
            raise CompressionError(tr("GIF 数据块被截断。", "A GIF data block is truncated."))


def _parse(data: bytes) -> _Document:
    if len(data) < 14 or data[:6] not in (b"GIF87a", b"GIF89a"):
        raise CompressionError(tr("文件不是有效的 GIF。", "The file is not a valid GIF."))
    width, height = struct.unpack_from("<HH", data, 6)
    if not width or not height:
        raise CompressionError(tr("GIF 分辨率无效。", "The GIF dimensions are invalid."))
    gct_size = 3 * (2 << (data[10] & 7)) if data[10] & 128 else 0
    pos = 13 + gct_size
    if pos >= len(data):
        raise CompressionError(tr("GIF 全局调色板不完整。", "The GIF global color table is incomplete."))
    header = b"GIF89a" + data[6:pos]
    frames: list[_Frame] = []
    delay = 0
    transparent = False
    any_transparent = False
    loop = None
    terminated = False
    while pos < len(data):
        code = data[pos]
        if code == 0x3B:
            terminated = True
            break
        if code == 0x21:
            if pos + 2 >= len(data):
                raise CompressionError(tr("GIF 扩展块不完整。", "A GIF extension block is incomplete."))
            label = data[pos + 1]
            end = _subblocks_end(data, pos + 2)
            block = data[pos:end]
            if label == 0xF9:
                if len(block) != 8 or block[2] != 4:
                    raise CompressionError(tr("GIF 帧控制信息无效。", "The GIF frame control data is invalid."))
                delay = struct.unpack_from("<H", block, 4)[0]
                transparent = bool(block[3] & 1)
                any_transparent |= transparent
            elif label == 0xFF and block[3:14] in (b"NETSCAPE2.0", b"ANIMEXTS1.0"):
                if len(block) >= 19 and block[14:16] == b"\x03\x01":
                    loop = struct.unpack_from("<H", block, 16)[0]
            elif label == 0x01:
                # Plain-text rendering consumes its GCE; don't apply it to an image.
                delay, transparent = 0, False
            pos = end
        elif code == 0x2C:
            if pos + 10 >= len(data):
                raise CompressionError(tr("GIF 图像描述符不完整。", "A GIF image descriptor is incomplete."))
            palette_size = 3 * (2 << (data[pos + 9] & 7)) if data[pos + 9] & 128 else 0
            compressed = pos + 10 + palette_size
            if compressed >= len(data):
                raise CompressionError(tr("GIF 局部调色板不完整。", "A GIF local color table is incomplete."))
            end = _subblocks_end(data, compressed + 1)
            frames.append(_Frame(data[pos:end], delay, transparent))
            delay, transparent = 0, False
            pos = end
        else:
            raise CompressionError(tr(f"GIF 数据格式错误（偏移 {pos}）。", f"Invalid GIF data at offset {pos}."))
    if not frames or not terminated:
        raise CompressionError(tr("GIF 没有可读取的完整图像帧。", "The GIF contains no complete, readable image frames."))
    return _Document(header, frames, loop, any_transparent)


def inspect_gif(path: str | Path) -> GifInfo:
    path = Path(path)
    doc = _parse(path.read_bytes())
    width, height = struct.unpack_from("<HH", doc.header, 6)
    return GifInfo(width, height, len(doc.frames), sum(f.delay for f in doc.frames) * 10,
                   path.stat().st_size, doc.loop)


def _native(input_path: Path, output_path: Path, args: list[str], event: threading.Event | None) -> None:
    """Use redirected handles so non-ASCII Windows paths never reach C fopen."""
    _check_cancel(event)
    executable = Path(__file__).resolve().parent / "bin" / "gifsicle.exe"
    if not executable.is_file():
        raise CompressionError(tr("缺少内置压缩引擎 gifsicle.exe，请重新解压或重新构建程序。",
                                  "The bundled compression engine gifsicle.exe is missing. Extract the application again or rebuild it."))
    with input_path.open("rb") as src, output_path.open("wb") as dst, tempfile.TemporaryFile() as err:
        process = subprocess.Popen(
            [str(executable), "--no-ignore-errors", "--conserve-memory", *args, "-"],
            stdin=src, stdout=dst, stderr=err, cwd=input_path.parent,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            while True:
                _check_cancel(event)
                try:
                    code = process.wait(timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        _check_cancel(event)
        if code:
            err.seek(0)
            details = err.read(8192).decode("utf-8", errors="replace").strip()
            raise CompressionError(tr("压缩引擎无法处理此 GIF：", "The compression engine could not process this GIF. ")
                                   + (details or tr(f"退出码 {code}", f"exit code {code}")))
    _parse(output_path.read_bytes())


class _TooManyColors(Exception):
    pass


def _rgba_pixels(image: Image.Image):
    # Memoryviews avoid allocating one Python tuple for every pixel at once.
    # A large frame therefore needs only its RGBA byte buffer plus index data.
    data = memoryview(image.tobytes())
    return zip(data[0::4], data[1::4], data[2::4], data[3::4])


def _indexed_snapshot(rgba: Image.Image, transparent: bool, event=None) -> bytes:
    """Build an exact per-frame palette; this never invokes quantization."""
    mapping: dict[tuple[int, int, int], int] = {}
    palette = [0, 0, 0] if transparent else []
    next_index = 1 if transparent else 0
    pixels = bytearray(rgba.width * rgba.height)
    for index, (red, green, blue, alpha) in enumerate(_rgba_pixels(rgba)):
        if index % 16384 == 0:
            _check_cancel(event)
        if alpha == 0:
            pixels[index] = 0
            continue
        rgb = (red, green, blue)
        value = mapping.get(rgb)
        if value is None:
            if next_index > 255:
                raise _TooManyColors
            value = next_index
            next_index += 1
            mapping[rgb] = value
            palette.extend(rgb)
        pixels[index] = value
    palette.extend([0] * (768 - len(palette)))
    image = Image.frombytes("P", rgba.size, bytes(pixels))
    image.putpalette(palette)
    buffer = BytesIO()
    kwargs = {"transparency": 0} if transparent else {}
    image.save(buffer, format="GIF", optimize=False, **kwargs)
    image.close()
    data = buffer.getvalue()
    doc = _parse(data)
    frame = doc.frames[0].image
    # Turn the single image's global palette into an explicit local palette.
    packed = (frame[9] & 0x78) | 0x87
    return frame[:9] + bytes([packed]) + bytes(palette) + frame[10:]


def _canonicalize(path: Path, original: _Document, progress, event) -> _Document:
    result: list[_Frame] = []
    with Image.open(path) as decoder:
        if decoder.n_frames != len(original.frames):
            raise CompressionError(tr("解码后的帧数与 GIF 结构不一致。", "The decoded frame count does not match the GIF structure."))
        # The input decoder applies each original frame's disposal before seek.
        # Only the final displayed canvas is converted to RGBA, never to P.
        for index, frame in enumerate(original.frames):
            _check_cancel(event)
            decoder.seek(index)
            rgba = decoder.convert("RGBA")
            try:
                encoded = _indexed_snapshot(rgba, original.has_transparency, event)
            finally:
                rgba.close()
            result.append(_Frame(encoded, frame.delay, original.has_transparency))
            progress(30 + int((index + 1) * 25 / len(original.frames)),
                     tr(f"重建透明展示帧 {index + 1}/{len(original.frames)}",
                        f"Reconstructing transparent display frame {index + 1}/{len(original.frames)}"))
    width, height = struct.unpack_from("<HH", original.header, 6)
    # A deterministic background index 0. All images carry their own palette.
    header = b"GIF89a" + struct.pack("<HHBBB", width, height, 0xF0, 0, 0) + b"\0\0\0\0\0\0"
    return _Document(header, result, original.loop, original.has_transparency)


def _write_document(doc: _Document, path: Path, event=None) -> None:
    with path.open("wb") as stream:
        stream.write(doc.header)
        if doc.loop is not None:
            stream.write(b"\x21\xff\x0bNETSCAPE2.0\x03\x01" + struct.pack("<H", doc.loop) + b"\x00")
        for frame in doc.frames:
            _check_cancel(event)
            remaining = frame.delay
            while True:
                # Long holds are split, never clamped or wrapped to uint16.
                delay = min(remaining, 65535)
                packed = (2 << 2) | int(frame.transparent)
                stream.write(b"\x21\xf9\x04" + bytes([packed]) + struct.pack("<H", delay) + b"\x00\x00")
                stream.write(frame.image)
                remaining -= delay
                if remaining <= 0:
                    break
        stream.write(b"\x3b")


def _select_frames(doc: _Document, indices: tuple[int, ...]) -> _Document:
    """Retain snapshots and add each omitted hold to its preceding snapshot."""
    if not indices or indices[0] != 0 or tuple(sorted(set(indices))) != indices:
        raise CompressionError(tr("保留帧序列无效。", "The retained frame sequence is invalid."))
    if indices[-1] >= len(doc.frames):
        raise CompressionError(tr("保留帧序列超出源帧数。", "The retained frame sequence exceeds the source frame count."))
    frames = []
    ends = (*indices[1:], len(doc.frames))
    for start, end in zip(indices, ends):
        chosen = doc.frames[start]
        frames.append(_Frame(chosen.image, sum(f.delay for f in doc.frames[start:end]), chosen.transparent))
    return _Document(doc.header, frames, doc.loop, doc.has_transparency)


def _thin(doc: _Document, stride: int, ensure_progress: bool = False) -> _Document:
    """Drop the Nth image of each complete group, leaving an incomplete tail."""
    count = len(doc.frames)
    indices = tuple(index for index in range(count) if (index + 1) % stride)
    if ensure_progress and len(indices) == count and count > 1:
        indices = tuple(range(count - 1))
    return _select_frames(doc, indices)


def _smooth_document(doc: _Document, keep: int, variant: int = 0) -> _Document:
    """Pick unique snapshots near an even time grid and balance their holds.

    Unlike fixed deletion, smart resampling never transfers an entire gap to
    one preceding image. Integer centisecond boundaries preserve total time
    exactly and spread the format's rounding error throughout the animation.
    """
    count = len(doc.frames)
    total = sum(frame.delay for frame in doc.frames)
    if not 1 <= keep <= count or total < keep or total > keep * 65535:
        raise CompressionError(tr("无法在 GIF 延时精度和单帧时长范围内均匀重采样。",
                                  "Even resampling is not possible within GIF timing precision and per-frame delay limits."))
    starts = []
    elapsed = 0
    for frame in doc.frames:
        starts.append(elapsed)
        elapsed += frame.delay
    indices = [0]
    if keep > 1:
        end_time = starts[-1]
        # Alternate candidates shift only the interior time grid by at most
        # 1/4 of a grid interval; no candidate removes a cluster for byte cost.
        shift = (0, -1, 1)[variant]
        denominator = 4 * (keep - 1)
        for position in range(1, keep - 1):
            target = ((4 * position + shift) * end_time + denominator // 2) // denominator
            lower = indices[-1] + 1
            upper = count - (keep - position)
            right = bisect_left(starts, target, lower, upper + 1)
            candidates = {max(lower, min(upper, right)), max(lower, min(upper, right - 1))}
            selected = min(candidates, key=lambda index: (abs(starts[index] - target), index))
            indices.append(selected)
        indices.append(count - 1)
    boundaries = [(position * total + keep // 2) // keep for position in range(keep + 1)]
    frames = [_Frame(doc.frames[index].image, boundaries[position + 1] - boundaries[position],
                     doc.frames[index].transparent) for position, index in enumerate(indices)]
    return _Document(doc.header, frames, doc.loop, doc.has_transparency)


def compress_gif(source: str | Path, destination: str | Path, options: CompressOptions,
                 progress: Callable[[int, str], None] | None = None,
                 cancel_event: threading.Event | None = None) -> CompressionResult:
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if source == destination:
        raise CompressionError(tr("输出路径不能与源文件相同。", "The output path must differ from the source file."))
    if destination.exists() and os.path.samefile(source, destination):
        raise CompressionError(tr("输出路径指向源文件，已停止以保护原图。",
                                  "The output path refers to the source file. Processing stopped to protect the original."))
    if options.frame_mode not in ("none", "fixed", "target", "smart"):
        raise CompressionError(tr("抽帧模式无效。", "The frame removal mode is invalid."))
    if options.stride not in (2, 3, 4, 5, 6, 7):
        raise CompressionError(tr("抽帧间隔只能是 2、3、4、5、6 或 7。", "The frame removal interval must be 2, 3, 4, 5, 6, or 7."))
    if options.colors is not None and options.colors not in (2, 4, 8, 16, 32, 64, 128, 256):
        raise CompressionError(tr("色数必须是 2、4、8、16、32、64、128 或 256。",
                                  "The color count must be 2, 4, 8, 16, 32, 64, 128, or 256."))
    if not isinstance(options.target_kb, (int, float)) or not math.isfinite(options.target_kb) or options.target_kb <= 0:
        raise CompressionError(tr("目标大小必须大于 0 KB。", "The target size must be greater than 0 KB."))
    if options.frame_mode == "smart" and options.colors is None:
        raise CompressionError(tr("智能压缩需要选定色深，请启用降低色深并选择颜色数。",
                                  "Smart compression requires a selected color depth. Enable color reduction and choose a color count."))
    _check_cancel(cancel_event)
    last_percent = 0

    def report(percent: int, message: str):
        nonlocal last_percent
        last_percent = max(last_percent, min(100, int(percent)))
        if progress:
            progress(last_percent, message)

    report(0, tr("读取 GIF 帧结构与时长", "Reading GIF frames and duration"))
    original = inspect_gif(source)
    original_doc = _parse(source.read_bytes())
    threshold = (math.ceil(options.target_kb * 1024) - 1 if options.frame_mode == "smart"
                 else math.floor(options.target_kb * 1024))
    notes = []
    rounds = 0
    search_attempts = 0
    timing_balanced = False
    with tempfile.TemporaryDirectory(prefix="giflight_") as directory:
        temp = Path(directory)
        current = temp / "input.gif"
        shutil.copyfile(source, current)
        if options.resize_300:
            report(8, tr("原生引擎拉伸分辨率至 300 × 300", "Stretching to 300 × 300 with the native engine"))
            resized = temp / "resized.gif"
            _native(current, resized, ["--resize=300x300", "--resize-method=mix"], cancel_event)
            current = resized
        if options.colors is not None:
            report(20, tr(f"原生引擎降低调色板至 {options.colors} 色（含透明索引）",
                          f"Reducing the palette to {options.colors} colors, including transparency, with the native engine"))
            reduced = temp / "palette.gif"
            # Gifsicle reserves transparency outside its requested opaque budget.
            # A one-colour opaque palette handles the special 1-bit case.
            opaque_budget = options.colors - 1 if original_doc.has_transparency else options.colors
            if opaque_budget == 1:
                palette2 = temp / "palette2.gif"
                _native(current, palette2, ["--colors=2", "--color-method=diversity", "--no-dither"], cancel_event)
                # Select an actually visible representative using the decoded image.
                with Image.open(palette2) as image:
                    with image.convert("RGBA") as pixels:
                        visible = next((rgb[:3] for rgb in _rgba_pixels(pixels) if rgb[3]), (255, 255, 255))
                (temp / "mono.txt").write_text("%d %d %d\n" % visible, encoding="ascii")
                _native(current, reduced, ["--use-colormap=mono.txt", "--no-dither"], cancel_event)
            else:
                _native(current, reduced, [f"--colors={opaque_budget}", "--color-method=diversity", "--no-dither"], cancel_event)
            current = reduced
        report(30, tr("按原始 disposal 规则解码完整展示帧", "Decoding complete display frames using the original disposal rules"))
        processed_doc = _parse(current.read_bytes())
        try:
            canonical = _canonicalize(current, processed_doc, report, cancel_event)
        except _TooManyColors:
            # Composite local palettes can contain >256 visible colours. Such a
            # canvas needs a native global palette before it fits one GIF frame.
            report(35, tr("合成帧包含多个局部调色板，原生引擎统一 GIF 调色板",
                          "Unifying multiple local color tables with the native engine"))
            limited = temp / "unified.gif"
            budget = 255 if processed_doc.has_transparency else 256
            _native(current, limited, [f"--colors={budget}", "--no-dither"], cancel_event)
            canonical = _canonicalize(limited, _parse(limited.read_bytes()), report, cancel_event)
            notes.append(tr("合成帧超出 GIF 单帧色数上限，已用原生引擎统一调色板",
                            "Composite frames exceeded the GIF per-frame color limit. The native engine unified the palette"))
        # Use source timing/loop exactly, independent of native output defaults.
        if len(canonical.frames) != original.frame_count:
            raise CompressionError(tr("预处理改变了帧数，已停止以保护时间轴。",
                                      "Preprocessing changed the frame count. Processing stopped to protect the timeline."))
        for frame, source_frame in zip(canonical.frames, original_doc.frames):
            frame.delay = source_frame.delay
        canonical.loop = original.loop

        def encode(doc: _Document, number: int, preserve_timing: bool = False) -> Path:
            raw = temp / f"round_{number}_full.gif"
            optimized = temp / f"round_{number}.gif"
            _write_document(doc, raw, cancel_event)
            native_args = ["-O3", "--careful"]
            if preserve_timing:
                native_args.append("-Okeep-empty")
            _native(raw, optimized, native_args, cancel_event)
            info = inspect_gif(optimized)
            if info.duration_ms != original.duration_ms or info.loop != original.loop:
                # Some encoders combine holds exceeding GCE's integer limit.
                # The explicit full-frame stream always preserves them exactly.
                return raw
            if preserve_timing:
                actual = _parse(optimized.read_bytes()).frames
                if [frame.delay for frame in actual] != [frame.delay for frame in doc.frames]:
                    # Optimizers can merge identical frames into a long hold.
                    # Never accept that rewrite for a balanced smart candidate.
                    return raw
            return optimized if optimized.stat().st_size <= raw.stat().st_size else raw

        report(58, tr("无损优化 GIF 数据", "Optimizing GIF data without quality loss"))
        candidate = encode(canonical, 0)
        best = candidate
        best_size = candidate.stat().st_size
        working = canonical
        best_retained = len(canonical.frames)
        if options.frame_mode == "fixed" and len(working.frames) > 1:
            rounds = 1
            report(68, tr(f"每 {options.stride} 帧抽掉 1 帧，延时并入前一保留帧",
                          f"Removing 1 in every {options.stride} frames and adding its delay to the preceding retained frame"))
            working = _thin(working, options.stride)
            best = encode(working, 1)
            best_size = best.stat().st_size
            best_retained = len(working.frames)
        elif options.frame_mode == "target":
            remaining, max_rounds = len(working.frames), 0
            while remaining > 1:
                remaining -= max(1, remaining // options.stride)
                max_rounds += 1
            max_rounds = max(1, max_rounds)
            while candidate.stat().st_size > threshold and len(working.frames) > 1:
                _check_cancel(cancel_event)
                rounds += 1
                working = _thin(working, options.stride, ensure_progress=True)
                report(58 + int(33 * rounds / max_rounds),
                       tr(f"自动抽帧第 {rounds} 轮 · 剩余 {len(working.frames)} 帧 · 当前 {candidate.stat().st_size / 1024:.1f} KB",
                          f"Automatic frame removal, round {rounds} · {len(working.frames)} frames remaining · Current size {candidate.stat().st_size / 1024:.1f} KB"))
                candidate = encode(working, rounds)
                size = candidate.stat().st_size
                if size < best_size or size <= threshold:
                    best, best_size = candidate, size
                    best_retained = len(working.frames)
                report(58 + int(33 * rounds / max_rounds),
                       tr(f"第 {rounds} 轮完成 · {size / 1024:.1f} KB / 目标 {options.target_kb:g} KB",
                          f"Round {rounds} complete · {size / 1024:.1f} KB / Target {options.target_kb:g} KB"))
        elif options.frame_mode == "smart" and best_size > threshold:
            count = len(canonical.frames)
            total_cs = sum(frame.delay for frame in canonical.frames)
            minimum_keep = max(1, math.ceil(total_cs / 65535))
            maximum_keep = min(count - 1, total_cs)
            cache: dict[tuple[tuple[bytes, int], ...], tuple[Path, int]] = {}
            feasible: dict[int, tuple[Path, int]] = {}
            tested_counts = {count}
            have_smoothed = False
            exact_search = count <= 120
            estimated_tests = max(1, (maximum_keep - minimum_keep + 1) if exact_search
                                  else 2 * math.ceil(math.log2(max(count, 2))) + 24)

            def try_count(keep: int, variant: int = 0) -> tuple[Path, int]:
                nonlocal rounds, search_attempts, best, best_size, best_retained, have_smoothed, timing_balanced
                _check_cancel(cancel_event)
                selected = _smooth_document(canonical, keep, variant)
                key = tuple((frame.image, frame.delay) for frame in selected.frames)
                if key in cache:
                    return cache[key]
                rounds += 1
                search_attempts += 1
                report(58 + min(32, int(30 * search_attempts / estimated_tests)),
                       tr(f"平滑智能试压 {search_attempts} · 均匀保留 {keep}/{count} 帧 · 固定 {options.colors} 色",
                          f"Smooth smart trial {search_attempts} · Evenly retaining {keep}/{count} frames · Fixed at {options.colors} colors"))
                path = encode(selected, rounds, preserve_timing=True)
                size = path.stat().st_size
                cache[key] = (path, size)
                tested_counts.add(keep)
                if size <= threshold:
                    previous = feasible.get(keep)
                    if previous is None or size > previous[1]:
                        feasible[keep] = (path, size)
                    # Fewest deletions takes priority over closeness in bytes.
                    if not any(k > keep for k in feasible):
                        best, best_size, best_retained = feasible[keep][0], feasible[keep][1], keep
                elif not feasible and (not have_smoothed or size < best_size):
                    best, best_size, best_retained = path, size, keep
                have_smoothed = True
                timing_balanced = True
                report(58 + min(32, int(30 * search_attempts / estimated_tests)),
                       tr(f"智能试压 {search_attempts} · {keep} 帧 = {size / 1024:.2f} KB · 目标 < {options.target_kb:g} KB",
                          f"Smart trial {search_attempts} · {keep} frames = {size / 1024:.2f} KB · Target < {options.target_kb:g} KB"))
                return path, size

            def probe_count(keep: int) -> tuple[Path, int]:
                return try_count(keep)

            if maximum_keep < minimum_keep:
                if count <= 1:
                    reason = tr("已是单帧，无法继续删帧", "Only one frame remains. No further frames can be removed")
                elif total_cs == 0:
                    reason = tr("原 GIF 记录的总时长为零，无法均匀重采样", "The original GIF records zero total duration, so even resampling is not possible")
                else:
                    reason = tr("受 GIF 单帧延时范围限制，无法继续均匀删帧", "GIF per-frame delay limits prevent further even frame removal")
                notes.append(reason + tr("；已保留预处理结果", ". The preprocessed result has been kept"))
            elif exact_search:
                # GIF size is not strictly monotone. Test each count from most
                # frames downward, rather than letting binary search skip a fit.
                for keep in range(maximum_keep, minimum_keep - 1, -1):
                    _, size = probe_count(keep)
                    if size <= threshold:
                        break
            elif count > 1:
                # On long animations, avoid quadratic full-clip re-encoding.
                # Actual-size prediction brackets the boundary; integer search
                # plus explicit higher-count probes handles local irregularity.
                guess = max(minimum_keep, min(maximum_keep, int(count * max(threshold, 0) / max(best_size, 1))))
                _, guessed_size = probe_count(guess)
                low, high = (guess + 1, maximum_keep) if guessed_size <= threshold else (minimum_keep, guess - 1)
                while low <= high:
                    keep = (low + high) // 2
                    _, size = probe_count(keep)
                    if size <= threshold:
                        low = keep + 1
                    else:
                        high = keep - 1
                if minimum_keep not in tested_counts and not feasible:
                    probe_count(minimum_keep)
                boundary = max(feasible) if feasible else minimum_keep
                # Check higher counts even if a binary-search comparison failed.
                # This is a bounded heuristic, not a global-combination optimum.
                probes = set(range(boundary + 1, min(maximum_keep + 1, boundary + 13)))
                probes.update(boundary + (maximum_keep + 1 - boundary) * step // 5 for step in range(1, 5))
                for keep in sorted((k for k in probes if boundary < k <= maximum_keep), reverse=True):
                    probe_count(keep)
                if feasible:
                    boundary = max(feasible)
                    for keep in range(min(maximum_keep, boundary + 6), boundary, -1):
                        probe_count(keep)
            if feasible:
                # Same retained count, alternate even spacing. Keep the feasible
                # result nearest the cap without sacrificing another source frame.
                keep = max(feasible)
                for variant in (1, 2):
                    try_count(keep, variant)
                best, best_size = feasible[keep]
                best_retained = keep
        _check_cancel(cancel_event)
        report(94, tr("校验总时长、循环信息与输出文件", "Verifying total duration, loop settings, and output file"))
        result_info = inspect_gif(best)
        output_delays = [frame.delay * 10 for frame in _parse(best.read_bytes()).frames]
        if result_info.duration_ms != original.duration_ms or result_info.loop != original.loop:
            raise CompressionError(tr("输出校验失败：时间轴或循环信息发生变化。", "Output validation failed. The timeline or loop settings changed."))
        met = options.frame_mode not in ("target", "smart") or result_info.size_bytes <= threshold
        if met:
            message = tr("压缩完成，保持原始总时长", "Compression complete. Original total duration preserved")
        else:
            relation = tr("未严格小于", "not strictly below") if options.frame_mode == "smart" else tr("仍大于", "still above")
            constraint = (tr("已在均匀节奏及 GIF 帧延时范围内搜索", "The search preserved an even playback cadence and stayed within GIF frame delay limits")
                          if options.frame_mode == "smart" else tr("已尝试抽至 1 帧", "The search tried reducing the animation to one frame"))
            message = tr(f"未达目标：{constraint}，最小实测结果 {result_info.size_bytes / 1024:.2f} KB，"
                         f"{relation} {options.target_kb:g} KB；可启用 300×300 或降低色深。",
                         f"Target not reached. {constraint}. The smallest measured result is {result_info.size_bytes / 1024:.2f} KB, "
                         f"{relation} {options.target_kb:g} KB. Enable 300×300 resizing or reduce the color depth.")
        removed = original.frame_count - best_retained
        message += tr(f"；主动保留 {best_retained}/{original.frame_count} 帧，抽掉 {removed} 帧；输出 {result_info.size_bytes / 1024:.2f} KB",
                      f". Retained {best_retained}/{original.frame_count} source frames and removed {removed}. Output size is {result_info.size_bytes / 1024:.2f} KB")
        if options.frame_mode == "smart":
            message += tr(f"；智能试压 {search_attempts} 次（固定 {options.colors} 色）",
                          f". Completed {search_attempts} smart trials. Color count stayed at {options.colors}")
            if timing_balanced:
                message += tr(f"；帧延时 {min(output_delays)}–{max(output_delays)} ms，节奏均衡",
                              f". Frame delays are {min(output_delays)}–{max(output_delays)} ms. Playback cadence is balanced")
        if result_info.size_bytes > original.size_bytes:
            message += tr("；结果比原文件大", ". The result is larger than the original file")
        if notes:
            separator = ". " if is_english() else "；"
            message += separator + separator.join(notes)
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Stage alongside the destination for an atomic replace, even across drives.
        # A cancelled/failed job cannot leave a partially written GIF behind.
        fd, staged_name = tempfile.mkstemp(prefix=".giflight_", suffix=".tmp", dir=destination.parent)
        staged = Path(staged_name)
        try:
            with os.fdopen(fd, "wb") as target, best.open("rb") as src:
                while chunk := src.read(1024 * 1024):
                    _check_cancel(cancel_event)
                    target.write(chunk)
                target.flush()
                os.fsync(target.fileno())
            _check_cancel(cancel_event)
            os.replace(staged, destination)
        finally:
            staged.unlink(missing_ok=True)
        report(100, message)
    return CompressionResult(source, destination, original.size_bytes, result_info.size_bytes,
                             original.frame_count, result_info.frame_count, original.duration_ms,
                             rounds, met, message, removed, search_attempts, options.frame_mode, best_retained,
                             timing_balanced, min(output_delays), max(output_delays))
