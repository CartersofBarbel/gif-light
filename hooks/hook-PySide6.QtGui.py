"""Collect native QtGui dependencies while limiting image plugins to GIF/ICO.

The UI only accepts GIF files. Removing unrelated image-format and SVG icon
plugins avoids pulling QtPdf / QtSvg / QtImageFormats into the application.
"""
from pathlib import Path
from PyInstaller.utils.hooks.qt import add_qt6_dependencies

hiddenimports, binaries, datas = add_qt6_dependencies(__file__)

def needed(entry):
    source, destination = entry
    folder = destination.replace('\\', '/').lower()
    name = Path(source).name.lower()
    if '/plugins/imageformats' in folder:
        return name in {'qgif.dll', 'qico.dll'}
    if '/plugins/iconengines' in folder:
        return False
    if '/plugins/platforms' in folder:
        return name == 'qwindows.dll'
    if '/plugins/' in folder:
        return False
    return True

binaries = [entry for entry in binaries if needed(entry)]
