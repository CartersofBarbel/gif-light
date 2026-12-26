# Third-party components

GIF Light (GIF 轻压) is distributed with independently licensed components. See the [license texts](licenses/) and the [Chinese source and build notes](SOURCES.txt). The application makes no changes to the following upstream libraries.

| Component | Distribution and sources |
| --- | --- |
| [Gifsicle 1.97](https://www.lcdf.org/gifsicle/) | Separate executable, GPL-2.0-only. [Windows x64 build](https://eternallybored.org/misc/gifsicle/releases/gifsicle-1.97-win64.zip) by Jernej Simončič and [corresponding source](https://eternallybored.org/misc/gifsicle/src/gifsicle-1.97.tar.gz). See [GPL v2](licenses/gifsicle-GPL-2.0.txt). |
| [Qt Base 6.10.2](https://github.com/qt/qtbase/tree/v6.10.2) | Dynamically loaded Qt libraries and Windows, GIF and ICO plugins. See [LGPL v3](licenses/LGPL-3.0.txt), [GPL v3](licenses/GPL-3.0.txt) and [Qt notices](licenses/QtBase-6.10.2/). |
| [PySide6 and Shiboken 6.10.2](https://github.com/pyside/pyside-setup/tree/v6.10.2) | Qt bindings under LGPL v3 and applicable [component licenses](licenses/PySide-Shiboken-6.10.2/). |
| [Pillow 12.2.0](https://github.com/python-pillow/Pillow/tree/12.2.0) | GIF decoding and indexed-frame writing. See [license and notices](licenses/Pillow-LICENSE). |
| [Python 3.13.0](https://www.python.org/downloads/release/python-3130/) | Windows x64 runtime. See [Python license](licenses/Python-LICENSE.txt). |
| [PyInstaller 6.21.0](https://github.com/pyinstaller/pyinstaller/tree/v6.21.0) | Windows bootloader. See [license and bootloader exception](licenses/PyInstaller-COPYING.txt). |

## Corresponding sources and replacement

The [release](https://github.com/CartersofBarbel/gif-light/releases/tag/v1.3.0) ships a **GIFLight-source-1.3.0.zip** with the application source and build scripts, plus the Gifsicle, Qt Base and PySide/Shiboken source archives inside `third_party/`. Their [SHA-256 values](SOURCE-SHA256.txt) are provided separately. The smaller Git checkout includes the native Gifsicle program, its source archive and the license texts. Building GIF Light with prebuilt Qt wheels does not require downloading the Qt source archives.

You may modify the libraries and reverse engineer the application to debug those modifications. To use a compatible Gifsicle build, replace `app/bin/gifsicle.exe` and rebuild. For Qt and PySide, install the pinned dependencies into a Windows x64 Python 3.13 virtual environment, build your modified libraries as described by their upstream projects and substitute compatible DLLs, extensions and plugins in the environment. Test with `python launcher_en.py` or `python launcher.py`. Run `build.ps1 -SkipInstall -Onedir` to keep the dynamic libraries available for replacement in the distribution's `_internal/PySide6` folder. Single-file builds extract the same runtime components to a temporary folder at launch.
