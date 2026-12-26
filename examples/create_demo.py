"""Draw an original, transparent looping sample with an indexed palette."""
from math import sin, cos, pi, sqrt
from pathlib import Path
from PIL import Image, ImageDraw

PALETTE = [
    "000000", "1D214B", "4944A5", "6953D7", "8968F0", "BCA6FF",
    "F8F5FF", "FFC44F", "FF995E", "FF6D74", "FF477A", "B0377A",
    "4CE2D3", "138FA0", "FFF198", "9D83FF", "733595", "FCAFBD",
]
RGB = [v for color in PALETTE for v in bytes.fromhex(color)]
SIZE = 420


def picture(t):
    frame = Image.new("P", (SIZE, SIZE), 0)
    frame.putpalette(RGB + [0] * (768 - len(RGB)))
    pen = ImageDraw.Draw(frame)
    cx, cy = 210, 210 + 8 * sin(t)
    angle = -0.39 + .06 * sin(t)

    def rotate(x, y):
        return (round(cx + x * cos(angle) - y * sin(angle)),
                round(cy + x * sin(angle) + y * cos(angle)))

    def circle(x, y, r, color):
        pen.ellipse((round(x-r), round(y-r), round(x+r), round(y+r)), fill=color)

    def orbit(a, rx, ry):
        return rotate(rx * cos(a), ry * sin(a))

    def ring(start, end):
        points = [orbit(start + (end - start) * i / 200, 180, 52) for i in range(201)]
        for width, color in [(25, 1), (16, 7), (7, 14)]:
            pen.line(points, fill=color, width=width, joint="curve")

    for x, y, span, color in [(99, 75, 23, 7), (316, 328, 23, 4), (358, 265, 14, 12),
                              (48, 166, 10, 4), (174, 362, 11, 7), (247, 50, 12, 12)]:
        r = span * (1 + .23 * sin(t * 2 + x))
        pen.polygon([(x, y-r), (x+r*.27, y-r*.27), (x+r*.85, y), (x+r*.27, y+r*.27),
                     (x, y+r), (x-r*.27, y+r*.27), (x-r*.85, y), (x-r*.27, y-r*.27)], fill=color)
    for x, y, size in [(356, 110, 5), (70, 342, 7), (290, 78, 6), (57, 115, 5),
                       (125, 338, 3), (264, 359, 5), (379, 237, 3), (162, 43, 4)]:
        circle(x, y, size, 2)
    moon = orbit(t, 176, 133)

    def draw_moon():
        x, y = moon
        circle(x, y, 24, 1)
        circle(x, y, 20, 13)
        circle(x-3, y-4, 15, 12)
        circle(x-9, y-10, 4, 6)

    if sin(t) < 0:
        draw_moon()
    ring(pi, 2*pi)
    radius = 120
    circle(cx, cy, radius + 6, 1)
    # Colored latitude bands move around a tilted sphere. Each scan line
    # stops at the circular limb, leaving the canvas behind it transparent.
    for y in range(-radius, radius + 1):
        w = sqrt(radius**2 - y**2)
        for k in range(0, int(2*w) + 1, 2):
            x = k - w
            z = sqrt(max(0, w*w - x*x))
            wave = y + .23*x + 8*sin(.037*x + t + .015*y) - z*.07
            color = (5 if wave < -82 else 4 if wave < -54 else 15 if wave < -38
                     else 3 if wave < -8 else 4 if wave < 1 else 9 if wave < 21
                     else 8 if wave < 42 else 7 if wave < 60 else 9 if wave < 71
                     else 10 if wave < 96 else 11)
            if x*.53 + y*.53 - z*.58 > 13:
                color = {5: 4, 4: 3, 15: 3, 3: 2, 7: 8, 8: 9, 9: 10, 10: 11, 11: 16}[color]
            px, py = round(x+cx), round(y+cy)
            pen.line((px, py, px+1, py), fill=color)
    pen.arc((cx-100, cy-100, cx+100, cy+100), 208, 248, fill=6, width=10)
    circle(cx-21, cy-94, 5, 6)
    for x in (-37, 37):
        circle(cx+x, cy-29, 12, 1)
        circle(cx+x-3, cy-33, 4, 6)
        pen.ellipse((cx+x*1.6-13, cy-9, cx+x*1.6+13, cy+1), fill=17)
    pen.arc((cx-15, cy-33, cx+15, cy-6), 7, 173, fill=1, width=6)
    ring(0, pi)
    if sin(t) >= 0:
        draw_moon()
    return frame


if __name__ == "__main__":
    frames = [picture(2 * pi * i / 48) for i in range(48)]
    frames[0].save(Path(__file__).with_name("Orbit.gif"), save_all=True, append_images=frames[1:],
                   loop=0, disposal=2, transparency=0, duration=50, optimize=False)
