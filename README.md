# GIF Light · GIF 轻压

An offline GIF compressor for Windows. Set an upload limit, choose a palette and compare the original with the result frame by frame. Both editions run locally and keep your source files intact.

在 Windows 上批量压缩 GIF，保留透明背景、总时长和循环设置。可按文件大小智能抽帧，也可指定每 2～7 帧抽掉 1 帧。文件在本机处理，原图保留。

| Windows x64 · v1.3.0 | Download / 下载 | Online guide / 在线手册 | PDF |
| --- | --- | --- | --- |
| English | [GIFLight.exe](https://github.com/CartersofBarbel/gif-light/releases/download/v1.3.0/GIFLight.exe) | [User guide](docs/User-Guide.en.md) | [English PDF](https://github.com/CartersofBarbel/gif-light/releases/download/v1.3.0/User-Guide.en.pdf) |
| 简体中文 | [GIFLight-zh-CN.exe](https://github.com/CartersofBarbel/gif-light/releases/download/v1.3.0/GIFLight-zh-CN.exe) | [用户手册](docs/User-Guide.zh-CN.md) | [中文 PDF](https://github.com/CartersofBarbel/gif-light/releases/download/v1.3.0/User-Guide.zh-CN.pdf) |

Choose **one** executable for your preferred language and double-click it. Windows 10 1809 or later and Windows 11 x64 are the intended platforms. Python is bundled.

按界面语言下载一个 EXE 即可，双击运行，无需另装 Python。[发布文件与 SHA-256 校验值](https://github.com/CartersofBarbel/gif-light/releases/tag/v1.3.0)

![English interface showing the compressed Orbit animation, its file size and frame timing](docs/images/en.png)

<details>
<summary>查看中文界面</summary>

![中文界面展示压缩后的透明动图、文件大小与帧延时](docs/images/zh.png)

</details>

## Try the included animation · 试压示例

<img src="examples/Orbit.gif" width="150" alt="A smiling ringed planet and a small moon on a transparent background">

1. Save [Orbit.gif](examples/Orbit.gif) and drag it into the window. 将示例 GIF 保存并拖进窗口。
2. Leave **Smart**, **32 colors** and **300 KB** selected. Keep stretching off. 保持默认的智能压缩、32 色和 300 KB，关闭拉伸。
3. Click **Compress**, then **Compressed GIF**. 点击 **开始压缩**，切换到 **压缩结果**。

| Measured on this sample / 示例实测 | Original / 原图 | Result / 结果 |
| --- | ---: | ---: |
| Size / 大小 | 363,530 bytes | 302,488 bytes |
| Frames / 帧数 | 48 | 46 |
| Duration / 总时长 | 2.40 s | 2.40 s |
| Average / 平均帧率 | 20.0 fps | 19.2 fps |

These figures apply to this sample. A small size target can reduce motion detail. If playback looks choppy, try fewer colors or a higher size limit to keep more frames.

不同动图的压缩效果会有差异。如果帧率过低，可降低色数或调高目标大小，让智能模式保留更多帧。

## Choose a mode · 选择模式

| Mode / 模式 | Behavior / 用法 |
| --- | --- |
| Smart · 智能压缩 | Tests encoded sizes **below** the limit. When removing frames, samples across the timeline and balances delays. 以严格小于目标为准，需要删帧时均匀选帧并重新分配时长。 |
| Fixed frame removal · 固定抽帧 | Drops the last frame of each complete group of 2–7. 每组只删除末帧，最后不足一组的全部保留。 |
| Repeat to target size · 自动压到指定大小 | Repeats removal until the result is **at or below** the limit or only one frame remains. 逐轮抽帧，直到小于等于目标或只剩一帧。 |
| Keep all frames · 不抽帧 | Applies the selected resize and color options and optimizes storage. 仅执行勾选的尺寸、色深处理和存储优化。 |

**1 KB = 1,024 bytes.** Smart uses the chosen palette and dimensions. It tries to keep more frames, but does not exhaust every combination. If the target cannot be reached, check the reported size and status before uploading.

**1 KB = 1,024 字节。** 智能模式在选定色数和尺寸下尽量多保留画面，无法保证恰好填满目标体积。若界面提示未达目标，请查看实际大小再上传。

## Build and test · 构建与测试

Use Windows x64 with Python 3.13. Run these commands in the repository root. The build creates a local virtual environment and installs the pinned dependencies.

在 Windows x64 上使用 Python 3.13，从仓库根目录运行以下命令，构建脚本会准备虚拟环境并安装依赖。

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1 -Language both
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe gui_smoke.py --lang en
.\.venv\Scripts\python.exe gui_smoke.py --lang zh
```

The tests generate their own fixtures. GUI tests require a desktop session. To run from source, use `launcher_en.py` or `launcher.py` with the same Python environment. To build one edition, use `-Language en` or `-Language zh`. The default output directory is `..\outputs`. The local Chinese filename is `GIF轻压.exe`. The release uses the same file under the name `GIFLight-zh-CN.exe`.

测试会生成所需样例，界面测试需在桌面会话中运行。英文和中文源码入口分别为 `launcher_en.py` 和 `launcher.py`。可用 `-Language en` 或 `-Language zh` 单独构建，默认输出到 `..\outputs`。中文构建文件 `GIF轻压.exe` 在发布时改名为 `GIFLight-zh-CN.exe`。

## Licenses · 许可

The application code is available under the [MIT license](LICENSE.txt). Gifsicle runs as a separate program. Qt and PySide are dynamically loaded. See the [third-party notices and replacement instructions](third_party/THIRD-PARTY.md) and [corresponding source bundle](https://github.com/CartersofBarbel/gif-light/releases/download/v1.3.0/GIFLight-source-1.3.0.zip).

应用源码采用 MIT 许可，各第三方组件保留原有许可证。详见[第三方来源及重建说明](third_party/SOURCES.txt)。含第三方对应源码的完整压缩包请选发布页中的 **GIFLight-source-1.3.0.zip**。
