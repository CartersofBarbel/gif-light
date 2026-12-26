# GIF Light

## User guide · v1.3.0

English edition · [简体中文手册](User-Guide.zh-CN.md)

Compress GIFs on your PC while keeping transparency, total duration and loop settings. Choose a size limit or remove frames at a fixed interval.

![GIF Light English interface with compression settings and frame preview](images/en.png)

> A useful first try is **Smart (keep more frames)** with **32 colors** and a **300 KB** target. Check the compressed preview before choosing stronger settings.

## 1. Start the app

Use Windows 10 version 1809 or later, or Windows 11, on a 64-bit PC. Open **GIFLight.exe** for the English interface. The Chinese download is named **GIFLight-zh-CN.exe** on GitHub Releases. Local builds use **GIF轻压.exe** for the same Chinese executable. Each edition has a fixed interface language and uses the same compression engine.

The single executable includes its runtime. Allow a few seconds for the first launch.

## 2. Compress your first GIF

1. Choose **Add GIF** or drag GIF files into the window. **Add folder** also finds GIFs in subfolders.
2. Select a row to inspect its original animation.
3. Choose a compression mode and adjust the color setting. The defaults are Smart, 32 colors, and 300 KB.
4. Enable **Stretch to 300 × 300 px** when you want a square output of that exact size.
5. Set **Output folder** with **Browse…**, or leave it empty for a **GIF Results** folder beside each source file.
6. Choose **Compress**. After completion, select **Compressed GIF** and review the animation and actual file size.

**Compress** processes every file in the list. Row selection controls the preview. **Remove** and **Clear** manage the list while your files stay on disk.

## 3. Review the result

Use **Original GIF** and **Compressed GIF** to switch the preview. The information below the picture shows dimensions, frame count, total duration, average fps, and actual file size. Hover over it for the exact byte count.

- **Play** and **Pause** control playback.
- Drag the frame slider to inspect a position in the animation.
- Use **◀** and **▶** for the previous and next frame. These buttons pause playback.
- Check transparent edges against the checkerboard. It represents transparent areas in the GIF.

The result summary reports deliberately retained and removed frames, output size, and Smart attempts. Hover over the **Status** cell or double-click it for details. Lossless storage optimization can merge identical pictures, so the saved frame count may also reflect those merges.

## 4. Choose a compression mode

| Mode | Main behavior | Size condition |
| --- | --- | --- |
| **Smart (keep more frames)** | Tries actual encodings while keeping the selected palette setting and output dimensions. When removal is needed, it samples across time and redistributes the total duration evenly. | Strictly below the target |
| **Fixed frame removal** | Removes one frame from each complete group in a single pass. | Uses the selected interval |
| **Repeat to target size** | Repeats the selected removal pattern and checks the actual size after each pass. | At or below the target |
| **Keep all frames** | Applies the enabled size and color settings, followed by lossless storage optimization. | Keeps all source pictures |

### Fixed frame removal

Set **Interval** to **Drop 1 of every N frames**, with N from 2 to 7. The last frame of each complete group is removed. An incomplete final group is kept.

For a seven-frame GIF, N = 3 removes frames 3 and 6, leaving **1, 2, 4, 5, 7**. N = 4 removes frame 4. N = 2 removes roughly half the frames in one pass. N = 7 removes roughly one seventh.

### Repeat to target size

Set **Per pass** and **Target**. Each pass groups the currently remaining frames again. If fewer than N remain and the GIF is still too large, subsequent passes remove the final frame one at a time, down to one frame.

### Smart

Set **Target (<)** and the color preset. Smart keeps **Reduce colors (required for Smart)** checked, with the palette preset available for adjustment. A GIF that already meets the target after preprocessing keeps its original timing and receives no deliberate frame removal.

When removal is needed, Smart samples the timeline at regular intervals, keeping the original order and selecting each source frame at most once. Results with at least two retained frames include the first and last source pictures. It favors evenly paced playback and keeping more animation content. The search evaluates a limited set of candidates, so it does not guarantee the best result among every possible frame combination.

## 5. Set colors and resolution

**Optional 300 × 300 stretch → selected color reduction → frame processing → GIF storage optimization**

**Stretch to 300 × 300 px** sets both dimensions to 300 pixels and changes the aspect ratio of a non-square source. It can enlarge a small GIF.

**Reduce colors (before frames)** limits the palette. Use the preview to judge gradients, shading, and fine details.

| Palette limit | Nominal color depth |
| --- | --- |
| 256 colors | 8 bit |
| 128 colors | 7 bit |
| 64 colors | 6 bit |
| 32 colors | 5 bit |
| 16 colors | 4 bit |
| 8 colors | 3 bit |
| 4 colors | 2 bit |
| 2 colors | 1 bit |

Try 128–256 colors for gradients, 32–64 for illustrations, and 2–16 for simple artwork. A transparent GIF uses one palette entry for transparency. A two-color transparent result therefore has one visible color and one transparent entry.

In the other modes, you can turn color reduction off to retain the source colors in ordinary GIFs. A rare GIF whose restored picture combines more colors than one GIF frame can hold needs palette unification. The result details identify that compatibility step.

## 6. Understand size and timing

The app uses **1 KB = 1,024 bytes**. A 300 KB target equals **307,200 bytes**. Smart requires a result below that byte count. Repeat accepts a result equal to it. For an exact 300,000-byte upload limit, a 292 KB target provides a small margin.

All modes preserve the recorded total duration and loop settings.

- Fixed and Repeat add each removed frame's delay to the preceding retained frame. Seven frames at 100 ms each become five frames at **100, 200, 100, 200, 100 ms** after dropping every third frame. The total remains 700 ms.
- Smart redistributes duration only when it deliberately removes frames. If it keeps five frames from a 700 ms animation, their delays are about **140 ms each**. Intentional pauses may change, so review the result.

GIF records delays in 10 ms units. Actual playback intervals follow the total duration and retained frame count. **One second with 20 frames gives about 50 ms per frame, or 20 fps.** The average fps shown in the preview describes the whole animation.

File sizes change in discrete steps as pictures, palettes, and stored data change. A result can land well below the target. Viewers may also apply their own minimum delay to very short or zero-delay frames.

## 7. Run batches and find your files

One set of settings applies to the whole list. The progress area shows batch completion and the current file's stage. Smart may take longer as it tests candidates.

Choose **Cancel** to stop safely. Completed results remain available. The current file is committed after processing and validation, and remaining queued files stay unprocessed. Starting again processes the current list with the current settings.

The English edition saves into **GIF Results** beside each source by default. A custom **Output folder** collects all results in one location. The first and second runs use different filenames.

```text
banner.gif → banner_compressed.gif
existing result → banner_compressed_2.gif
```

Source GIFs and existing output files are preserved through unique result names. Select a completed row and choose **Open results folder** to find its output.

## 8. Try these settings

| Goal | Starting settings | Review |
| --- | --- | --- |
| A sticker below 300 KB | Smart, 32 colors, Target (<) 300 KB | Transparency, motion, and actual size |
| A square 300 × 300 graphic | Enable stretch, choose 64 colors, then use Smart or Keep all frames | Shape changes and small details |
| A single gentle removal pass | Fixed, Drop 1 of every 7 frames, 64–128 colors | Pauses and frame transitions |
| Preserve intentional pauses | Keep all frames, then try color reduction | Colors, duration, and file size |

## 9. Solve common problems

| What you see | What to do |
| --- | --- |
| The target was not reached | Review the saved result. Try fewer colors, a larger target, or the 300 × 300 option when its shape and size suit your use. |
| Smart cannot remove more frames | A single frame, zero recorded duration, or GIF's per-frame delay limit can prevent resampling. The details explain the reason. |
| The result is larger | Check whether stretching enlarged the source. Try another color setting and compare the actual sizes. A compact source offers limited savings. |
| The preview feels uneven | Compare the average fps against the original. Try fewer colors or a higher target to keep more frames. Choose Keep all frames for intentional pauses. |
| Compressed GIF is unavailable | Complete a compression for that row, then select it again. |
| One file failed | Double-click its Status cell. Check that the file is a valid GIF, the output folder is writable, and enough disk space is available. Other files can continue. |
| The app fails to start | Confirm the supported Windows version and 64-bit system. Keep the exact error text and app version for troubleshooting. |

When a target is unreachable, the app saves the smallest valid result found during the search and marks it accordingly. If there is no valid way to remove frames, it keeps the preprocessed animation. GIF's single-frame delay limit is 655.35 seconds.

[简体中文手册](User-Guide.zh-CN.md)
