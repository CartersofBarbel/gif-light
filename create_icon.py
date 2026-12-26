"""Draw the application's own icon; unrelated to GIF image processing."""
from pathlib import Path
from PIL import Image, ImageDraw

folder = Path(__file__).parent / "app" / "assets"
folder.mkdir(exist_ok=True)
im = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
d = ImageDraw.Draw(im)
d.rounded_rectangle((8, 8, 248, 248), 58, fill="#6554e8")
d.rounded_rectangle((48, 56, 190, 182), 17, fill="#a69afa")
d.rounded_rectangle((65, 75, 207, 201), 17, fill="#ffffff")
d.polygon([(119, 107), (119, 169), (165, 138)], fill="#6554e8")
im.save(folder / "app.png")
im.save(folder / "app.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
