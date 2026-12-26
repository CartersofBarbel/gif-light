"""GUI entry point, plus a deterministic packaged-runtime verification route."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import traceback

from . import __version__
from .i18n import tr


_windows_icu = None


def _prepare_windows_runtime() -> None:
    """Qt 6.10 uses Windows ICU, whose ABI differs from third-party ICU.

    Explicitly resolve the OS DLL through System32 before Qt is imported. The
    build also excludes unrelated ICU DLLs discovered on the builder's PATH.
    No system files, PATH entries, or machine settings are modified.
    """
    global _windows_icu
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        import ctypes
        _windows_icu = ctypes.WinDLL("icuuc.dll", winmode=0x00000800)


def main() -> int:
    _prepare_windows_runtime()
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox

    QCoreApplication.setOrganizationName("GIFLight")
    QCoreApplication.setApplicationName(tr("GIF轻压", "GIF Light"))
    QCoreApplication.setApplicationVersion(__version__)
    QApplication.setStyle("Fusion")
    application = QApplication(sys.argv)
    application.setFont(QFont(tr("Microsoft YaHei UI", "Segoe UI"), 10))
    icon = Path(__file__).resolve().parent / "assets" / "app.ico"
    if icon.exists():
        application.setWindowIcon(QIcon(str(icon)))

    if len(sys.argv) == 5 and sys.argv[1] == "--self-test":
        from dataclasses import asdict
        from .engine import compress_gif, CompressOptions, inspect_gif
        report = Path(sys.argv[4])
        try:
            from .gui import MainWindow
            window = MainWindow([sys.argv[2]])
            window.show()
            application.processEvents()
            assert tr("GIF 轻压", "GIF Light") in window.windowTitle()
            assert window.start_btn.text() == tr("开始压缩", "Compress")
            assert __version__ in window.windowTitle()
            assert window.mode_combo.currentData() == "smart"
            assert window.colors_combo.currentData() == 32
            assert window.colors_check.isChecked() and not window.colors_check.isEnabled()
            assert window.preview.movie is not None and window.preview.movie.isValid()
            result = compress_gif(sys.argv[2], sys.argv[3],
                                  CompressOptions(colors=256, frame_mode="smart", target_kb=300))
            source_info = inspect_gif(sys.argv[2])
            fixed_output = Path(sys.argv[3]).with_stem(Path(sys.argv[3]).stem + "_fixed3")
            fixed_result = compress_gif(sys.argv[2], fixed_output,
                                        CompressOptions(colors=None, frame_mode="fixed", stride=3))
            assert fixed_result.retained_frames == source_info.frame_count - source_info.frame_count // 3
            assert result.duration_ms == fixed_result.duration_ms == source_info.duration_ms
            window.preview.set_paths(Path(sys.argv[2]), Path(sys.argv[3]), prefer_output=True)
            application.processEvents()
            assert window.preview.movie is not None and window.preview.movie.isValid()
            assert f"{result.output_bytes / 1024:.2f} KB" in window.preview.metadata.text()
            from PIL import Image
            with Image.open(sys.argv[3]) as movie:
                output_delays = []
                for frame_number in range(movie.n_frames):
                    movie.seek(frame_number)
                    output_delays.append(movie.info.get("duration", 0))
            if result.timing_balanced:
                assert len(output_delays) == result.output_frames
                assert all(delay > 0 for delay in output_delays)
                assert sum(output_delays) == source_info.duration_ms
            data = {"ok": True, "result": asdict(result), "output_info": asdict(inspect_gif(sys.argv[3])),
                    "fixed_every3_result": asdict(fixed_result),
                    "defaults": {"mode": window.mode_combo.currentData(), "colors": window.colors_combo.currentData(),
                                 "target_kb": window.target_spin.value()},
                    "qt_gui_created": True, "qt_source_and_output_previews": True,
                    "preview_size_displayed": True, "output_frame_delays_ms": output_delays,
                    "version": __version__, "language": tr("zh", "en"),
                    "title": window.windowTitle(), "start_button": window.start_btn.text(),
                    "frozen": bool(getattr(sys, "frozen", False))}
            window.close()
            code = 0
        except Exception:
            data = {"ok": False, "traceback": traceback.format_exc()}
            code = 1
        report.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        return code

    def handle_exception(kind, value, trace):
        QMessageBox.critical(None, tr("GIF轻压 · 程序错误", "GIF Light · Application error"),
                             tr("发生异常，请保留以下信息。\n\n",
                                "An unexpected error occurred. Please keep the details below.\n\n") +
                             "".join(traceback.format_exception(kind, value, trace))[-6000:])

    sys.excepthook = handle_exception
    from .gui import MainWindow
    paths = [argument for argument in sys.argv[1:] if Path(argument).exists()]
    window = MainWindow(paths)
    window.show()
    return application.exec()
