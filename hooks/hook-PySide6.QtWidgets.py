"""Collect only the Qt plugins used by this Windows GIF application."""
from pathlib import Path
from PyInstaller.utils.hooks.qt import add_qt6_dependencies

hiddenimports, binaries, datas = add_qt6_dependencies(__file__)

def needed(entry):
    source, destination = entry
    folder = destination.replace('\\', '/').lower()
    name = Path(source).name.lower()
    if '/plugins/imageformats' in folder:
        return name in {'qgif.dll', 'qico.dll'}
    if '/plugins/platforms' in folder:
        return name == 'qwindows.dll'
    if '/plugins/styles' in folder:
        return name in {'qmodernwindowsstyle.dll', 'qwindowsvistastyle.dll'}
    if '/plugins/' in folder:
        return False
    return True

binaries = [entry for entry in binaries if needed(entry)]
