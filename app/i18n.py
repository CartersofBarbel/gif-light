"""One language per running application, shared by the UI and batch worker."""
from __future__ import annotations

_language = "zh"


def set_language(language: str) -> None:
    """Choose a locale before creating any widgets or starting a batch."""
    if language not in ("zh", "en"):
        raise ValueError(f"Unknown language: {language!r}")
    global _language
    _language = language


def is_english() -> bool:
    return _language == "en"


def tr(zh: str, en: str) -> str:
    return en if is_english() else zh
