# -*- mode: python ; coding: utf-8 -*-
"""Portable Windows build; excludes foreign ICU DLLs that shadow Windows ICU."""
import os
from pathlib import Path

source_root = Path(SPECPATH)
directory_mode = os.environ.get('GIFLIGHT_BUNDLE_MODE', 'onefile') == 'onedir'
english = os.environ.get('GIFLIGHT_LANGUAGE', 'zh') == 'en'
app_name = 'GIFLight' if english else 'GIF轻压'
entry_point = 'launcher_en.py' if english else 'launcher.py'

a = Analysis(
    [str(source_root / entry_point)],
    pathex=[str(source_root)],
    binaries=[(str(source_root / 'app/bin/gifsicle.exe'), 'app/bin')],
    datas=[
        (str(source_root / 'app/assets'), 'app/assets'),
        (str(source_root / 'third_party/licenses'), 'third_party/licenses'),
        (str(source_root / 'third_party/THIRD-PARTY.md'), 'third_party'),
        (str(source_root / 'third_party/SOURCE-SHA256.txt'), 'third_party'),
        (str(source_root / 'third_party/SOURCES.txt'), 'third_party'),
        (str(source_root / 'LICENSE.txt'), '.'),
    ],
    hiddenimports=[],
    hookspath=[str(source_root / 'hooks')],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets', 'PySide6.QtWebEngineQuick',
        'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtQuickWidgets', 'PySide6.QtMultimedia',
        'PySide6.QtDesigner', 'numpy', 'PyQt5', 'PyQt6', 'PySide2',
    ],
    noarchive=False,
    optimize=0,
)

# Qt 6.10 uses the unversioned Windows ICU API. PATH may contain an unrelated
# ICU build exporting only ucnv_open_78 etc.; packaging that file makes QtCore
# fail with WinError 127. Use Windows' own System32 ICU instead. Filtering must
# run AFTER dependency analysis, because ICU is discovered as a PE dependency.
shadowing_icu = {'icuuc.dll', 'icudt78.dll'}
removed = [entry[0] for entry in a.binaries if Path(entry[0]).name.lower() in shadowing_icu]
a.binaries = [entry for entry in a.binaries if Path(entry[0]).name.lower() not in shadowing_icu]
print('Windows ICU: excluded shadowing binaries:', ', '.join(removed) or 'none')

pyz = PYZ(a.pure)
common_options = dict(
    name=app_name,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=[str(source_root / 'app/assets/app.ico')],
)
if directory_mode:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, **common_options)
    collect = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=app_name)
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], **common_options)
