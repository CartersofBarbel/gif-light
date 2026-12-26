"""Shared startup and localized diagnostics for both Windows editions."""
import sys

from app.i18n import set_language, tr

def launch(language: str = "zh") -> int:
    set_language(language)
    try:
        from app.main import main
        result = main()
    except Exception:
        import traceback
        details = traceback.format_exc()
        if len(sys.argv) == 5 and sys.argv[1] == "--self-test":
            import json
            from pathlib import Path
            Path(sys.argv[4]).write_text(json.dumps({"ok": False, "traceback": details},
                                                   ensure_ascii=False, indent=2), encoding="utf-8")
        elif sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None, tr("程序启动失败。\n\n", "The application could not start.\n\n") + details[-4500:],
                tr("GIF轻压 · 启动错误", "GIF Light · Startup error"), 0x10)
        else:
            raise
        result = 1
    return result


if __name__ == "__main__":
    raise SystemExit(launch())
