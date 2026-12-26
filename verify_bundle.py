"""Verify packaging invariants that prevent the Windows ICU ABI regression."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path, PureWindowsPath

from PyInstaller.archive.readers import CArchiveReader


def verify(path: Path, directory_mode: bool = False) -> None:
    executable = path / (path.name + ".exe") if directory_mode else path
    archive = CArchiveReader(str(executable))
    names = list(archive.toc)
    if directory_mode:
        names += [str(item.relative_to(path / "_internal")) for item in (path / "_internal").rglob("*") if item.is_file()]
    lower_names = [name.replace("\\", "/").lower() for name in names]
    shadowing = [name for name in names if PureWindowsPath(name).name.lower() in {"icuuc.dll", "icudt78.dll"}]
    assert not shadowing, f"Foreign ICU DLLs must not shadow Windows ICU: {shadowing}"
    assert not any("numpy" in name for name in lower_names), "Unused NumPy was bundled"
    for name in ("app/bin/gifsicle.exe", "app/assets/app.ico", "pyside6/qtcore.pyd", "pyside6/plugins/imageformats/qgif.dll"):
        assert name in lower_names, f"Required bundled file missing: {name}"
    for archive_name in archive.toc:
        if archive_name.lower().endswith(".pyz"):
            python_archive = archive.open_embedded_archive(archive_name)
            assert not any(name == "numpy" or name.startswith("numpy.") for name in python_archive.toc), "NumPy code was bundled"
    size = executable.stat().st_size
    digest = hashlib.sha256(executable.read_bytes()).hexdigest()
    print(f"Bundle verification passed; foreign ICU=0; NumPy=0; bytes={size}; SHA256={digest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--onedir", action="store_true")
    arguments = parser.parse_args()
    verify(arguments.path, arguments.onedir)
