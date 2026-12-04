"""Draws the app icon (two crossed wrenches) and writes icon.ico + icon.png.
Run once with Pillow installed:  python make_icon.py

Small sizes (16-32 px, used in the title bar) get a chunkier drawing with a thinner outline, so the
wrenches still read as wrenches instead of a blur."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

S = 1024                      # drawing size; scaled down for each icon size
FILL = (245, 154, 35, 255)    # orange
EDGE = (40, 40, 46, 255)      # dark outline, so it shows on light and dark backgrounds
OUT = Path(__file__).with_name("icon")

DETAILED = dict(hw=62, head=165, slot=62, ring=120, hole=58, edge=41)
CHUNKY = dict(hw=100, head=215, slot=78, ring=150, hole=62, edge=29)


def wrench_mask(hw, head, slot, ring, hole, **_):
    """One wrench standing upright: open jaw at the top, ring at the bottom."""
    m = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(m)
    cx, hy, ry = S // 2, 250, 845          # head centre, ring centre
    d.rounded_rectangle([cx - hw, hy, cx + hw, ry], radius=hw // 2, fill=255)   # handle
    d.ellipse([cx - head, hy - head, cx + head, hy + head], fill=255)          # head
    d.rectangle([cx - slot, 0, cx + slot, hy - 10], fill=0)                    # jaw slot
    d.ellipse([cx - slot, hy - 10 - slot, cx + slot, hy - 10 + slot], fill=0)  # round bottom of the slot
    d.ellipse([cx - ring, ry - ring, cx + ring, ry + ring], fill=255)          # ring end
    d.ellipse([cx - hole, ry - hole, cx + hole, ry + hole], fill=0)            # ring hole
    return m


def layer(mask, angle, edge):
    mask = mask.rotate(angle, resample=Image.BICUBIC, center=(S / 2, S / 2))
    grown = mask.filter(ImageFilter.MaxFilter(edge))
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(Image.new("RGBA", (S, S), EDGE), (0, 0), grown)
    img.paste(Image.new("RGBA", (S, S), FILL), (0, 0), mask)
    return img


def draw(p):
    m = wrench_mask(**p)
    img = layer(m, 45, p["edge"])
    img.alpha_composite(layer(m, -45, p["edge"]))
    return img


def main():
    big, small = draw(DETAILED), draw(CHUNKY)
    sizes = [16, 20, 24, 32, 48, 64, 128, 256]
    frames = [(small if s <= 32 else big).resize((s, s), Image.LANCZOS) for s in sizes]
    frames[-1].save(OUT.with_suffix(".png"))
    frames[-1].save(OUT.with_suffix(".ico"), sizes=[(s, s) for s in sizes], append_images=frames[:-1])
    print("wrote", OUT.with_suffix(".ico"), "and", OUT.with_suffix(".png"))


if __name__ == "__main__":
    main()
