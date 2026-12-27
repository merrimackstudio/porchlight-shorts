import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from porchlight.art import checkout_comedy as art
from porchlight.art import engine
from porchlight.art.clay_night import ClayStage
from porchlight.art.engine import tr

art.install()
g = engine.Renderer(540, 540, "checkout")
sheet = Image.new("RGB", (1080, 1320), "#10232e")
d = ImageDraw.Draw(sheet)
f = ImageFont.truetype("DejaVuSans-Bold.ttf", 38)
small = ImageFont.truetype("DejaVuSans.ttf", 24)
d.text((32, 24), "PROP MODEL QC", font=f, fill="#f7e4a4")
d.text((32, 78), "Original meshes · actual rendered assets", font=small, fill="#d1e5e7")


def frame(name, draw, eye, target, x, y):
    s = ClayStage()
    s.box(tr(), 0, -0.22, 0, 4, 0.09, 4, "76919b", r=0.02)
    draw(s)
    s.cam(eye, target, 39)
    im = g.render(s)
    sheet.paste(im, (x, y))
    d.rectangle((x, y + 475, x + 540, y + 540), fill="#172a36")
    d.text((x + 20, y + 492), name, font=small, fill="#f9f2d5")


frame(
    "01  Banana / tapered crescent",
    lambda s: art.banana(s, tr(0, 0, 0, rz=0.10)),
    (0.12, 0.20, 0.95),
    (0, 0.045, 0),
    0,
    128,
)
frame(
    "02  Scanner / lens and trigger",
    lambda s: art.scanner(s, tr(0, 0, 0, ry=0.48), True),
    (0.30, 0.23, 0.80),
    (0, 0.10, 0),
    540,
    128,
)
frame(
    "03  Keys / open metal ring",
    lambda s: art.keys(s, tr(0, 0.19, 0, rz=0.16)),
    (0.15, 0.15, 0.77),
    (0, 0.095, 0),
    0,
    690,
)
frame(
    "04  Juice / folded carton and straw",
    lambda s: art.juice(s, tr(0, -0.075, 0, ry=-0.24)),
    (0.18, 0.23, 0.98),
    (0, 0.14, 0),
    540,
    690,
)
d.text(
    (30, 1260),
    "Every hero prop needs readable silhouette, grip, scale and material.",
    font=small,
    fill="#d1e5e7",
)
sheet.save(Path(sys.argv[1]), quality=93)
g.close()
