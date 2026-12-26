"""Deterministic GIF fixtures. Pillow is used only to author test inputs.

No resize or quantize operations are used, including in this fixture generator.
"""
from __future__ import annotations

from pathlib import Path
import random
import shutil

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "tests" / "fixtures"
PALETTE = [0, 0, 0, 241, 82, 96, 45, 116, 238, 21, 185, 142, 255, 205, 75,
           255, 255, 255, 29, 34, 55, 151, 98, 230] + [0, 0, 0] * 248


def canvas(size=(96, 64), background=0):
    image = Image.new("P", size, background)
    image.putpalette(PALETTE)
    image.info["transparency"] = 0
    return image


def save_animation(path, frames, durations, disposal=2, **kwargs):
    frames[0].save(path, save_all=True, append_images=frames[1:],
                   duration=durations, loop=0, transparency=0,
                   disposal=disposal, optimize=False, **kwargs)


def create_fixtures(destination=FIXTURES, copy_demo=True):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    moving = []
    for i in range(7):
        image = canvas()
        draw = ImageDraw.Draw(image)
        x = 3 + i * 11
        draw.ellipse((x, 20, x + 15, 35), fill=1 + i % 4)
        draw.rectangle((x + 4, 24, x + 8, 28), fill=5)
        moving.append(image)
    save_animation(destination / "transparent_disposal2.gif", moving,
                   [30, 70, 110, 50, 90, 130, 170], disposal=2)

    previous = []
    base = canvas()
    ImageDraw.Draw(base).rectangle((6, 6, 22, 22), fill=3)
    previous.append(base)
    for i in range(1, 7):
        image = canvas()
        draw = ImageDraw.Draw(image)
        draw.rectangle((26 + (i % 3) * 17, 16, 39 + (i % 3) * 17, 29), fill=1 + i % 4)
        previous.append(image)
    save_animation(destination / "restore_previous_disposal3.gif", previous,
                   [70, 90, 110, 130, 150, 170, 190], disposal=[1, 3, 3, 3, 3, 3, 3])

    incremental = []
    for i in range(9):
        image = canvas()
        draw = ImageDraw.Draw(image)
        draw.rectangle((3 + i * 10, 20, 10 + i * 10, 35), fill=1 + i % 4)
        incremental.append(image)
    save_animation(destination / "incremental_disposal1.gif", incremental,
                   [60, 100, 80, 120, 40, 140, 160, 180, 200], disposal=1)

    repeats = [moving[0], moving[0].copy(), moving[1], moving[1].copy(), moving[2]]
    save_animation(destination / "repeated_frames.gif", repeats,
                   [40, 80, 120, 160, 200], disposal=2)
    save_animation(destination / "long_delays.gif", moving[:4], [400000] * 4, disposal=2)
    save_animation(destination / "single_frame.gif", moving[:1], [420], disposal=2)
    moving[0].save(destination / "no_loop_zero_delays.gif", save_all=True,
                   append_images=moving[1:4], duration=[0, 10, 20, 0],
                   transparency=0, disposal=2, optimize=False)
    save_animation(destination / "all_zero_delays.gif", moving[:4], [0, 0, 0, 0], disposal=2)
    save_animation(destination / "one_centisecond_total.gif", moving[:4], [0, 10, 0, 0], disposal=2)
    save_animation(destination / "long_single_frame.gif", moving[:1], [600000], disposal=2)
    save_animation(destination / "long_two_frames_no_legal_reduction.gif", moving[:2],
                   [655350, 655350], disposal=2)

    fps20_frames = []
    for index in range(20):
        image = canvas((120, 64))
        draw = ImageDraw.Draw(image)
        x = 3 + index * 5
        draw.ellipse((x, 20, x + 12, 32), fill=1 + index % 4)
        fps20_frames.append(image)
    save_animation(destination / "twenty_fps_one_second.gif", fps20_frames,
                   [50] * 20, disposal=2)

    randomizer = random.Random(31991)
    noise_palette = []
    for _ in range(256):
        noise_palette.extend((randomizer.randrange(256), randomizer.randrange(256),
                              randomizer.randrange(256)))
    noise_frames = []
    for _ in range(12):
        image = Image.frombytes("P", (180, 160), randomizer.randbytes(180 * 160))
        image.putpalette(noise_palette)
        noise_frames.append(image)
    # Full opaque, uncorrelated frames make repeated sampling measurably smaller.
    noise_frames[0].save(destination / "noise_large.gif", save_all=True,
                         append_images=noise_frames[1:], duration=[80, 100, 120] * 4,
                         loop=3, disposal=1, optimize=False)

    local_palette_frames = []
    for side in range(2):
        image = Image.new("P", (64, 32), 0)
        palette = [0, 0, 0]
        for value in range(1, 256):
            palette.extend((value, value * 7 % 256, 64) if side == 0
                           else (value * 13 % 256, value, 192))
        image.putpalette(palette)
        image.info["transparency"] = 0
        for y in range(1, 31):
            for x in range(1, 31):
                image.putpixel((x + side * 32, y), (y * 30 + x) % 255 + 1)
        local_palette_frames.append(image)
    # The second displayed canvas accumulates 510 distinct opaque colors from
    # two local palettes; representing it as a single GIF frame needs a palette.
    save_animation(destination / "local_palettes_over256.gif", local_palette_frames,
                   [120, 340], disposal=1)

    many_frames = []
    small_randomizer = random.Random(71129)
    small_palette = []
    for index in range(32):
        small_palette.extend((index * 8, index * 39 % 256, index * 103 % 256))
    small_palette.extend([0] * (768 - len(small_palette)))
    for _ in range(137):
        pixels = bytes(small_randomizer.randrange(32) for _ in range(24 * 24))
        image = Image.frombytes("P", (24, 24), pixels)
        image.putpalette(small_palette)
        many_frames.append(image)
    many_frames[0].save(destination / "many_frames_137.gif", save_all=True,
                        append_images=many_frames[1:], duration=30,
                        loop=2, disposal=1, optimize=False)

    uneven_frames = []
    uneven_randomizer = random.Random(81206)
    for index in range(12):
        if index == 3:
            pixels = bytes(uneven_randomizer.randrange(32) for _ in range(96 * 96))
            image = Image.frombytes("P", (96, 96), pixels)
            image.putpalette(small_palette)
        else:
            image = Image.new("P", (96, 96), 0)
            image.putpalette(small_palette)
            draw = ImageDraw.Draw(image)
            # A static, very compressible pattern uses all selected 32 colors.
            for color in range(1, 32):
                draw.rectangle((color * 2, 5, color * 2 + 1, 18), fill=color)
            x = 3 + index * 6
            draw.rectangle((x, 55, x + 4, 59), fill=1)
        uneven_frames.append(image)
    uneven_durations = [40 + 10 * (index % 3) for index in range(12)]
    uneven_frames[0].save(destination / "uneven_frame_costs.gif", save_all=True,
                          append_images=uneven_frames[1:], duration=uneven_durations,
                          loop=0, disposal=1, optimize=False)
    # Deleting an ordinary small frame cannot meet the chosen budget while
    # the one expensive noise frame is still present.
    without_small = [image for index, image in enumerate(uneven_frames) if index != 5]
    without_small_durations = uneven_durations[:5] + uneven_durations[6:]
    without_small_durations[4] += uneven_durations[5]
    without_small[0].save(destination / "uneven_remove_small.gif", save_all=True,
                          append_images=without_small[1:], duration=without_small_durations,
                          loop=0, disposal=1, optimize=False)

    unicode_dir = destination / "中文 空格测试"
    unicode_dir.mkdir(exist_ok=True)
    shutil.copyfile(destination / "transparent_disposal2.gif", unicode_dir / "透明 动画.gif")
    (destination / "invalid.gif").write_bytes(b"GIF89a\x00broken")

    if copy_demo:
        demos = ROOT.parent / "outputs" / "示例GIF"
        demos.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(destination / "transparent_disposal2.gif", demos / "透明背景_不等帧时长.gif")
        shutil.copyfile(destination / "restore_previous_disposal3.gif", demos / "透明背景_恢复上一帧.gif")
        shutil.copyfile(destination / "noise_large.gif", demos / "自动压缩_大文件.gif")
    return destination


if __name__ == "__main__":
    for fixture in sorted(create_fixtures().rglob("*.gif")):
        print(f"{fixture.relative_to(ROOT)}: {fixture.stat().st_size:,} bytes")
