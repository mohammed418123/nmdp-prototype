"""Prepare Android launcher and splash images using the existing authority logo."""
from pathlib import Path
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent.parent / "static" / "identity" / "ysbda.png"
DEST = HERE / "resources" / "authority-icon"
BACKGROUND = (247, 244, 235, 255)


def prepare():
    source = Image.open(SOURCE).convert("RGBA")
    source = source.crop(source.getchannel("A").getbbox())
    DEST.mkdir(parents=True, exist_ok=True)
    sizes = {
        "round": (48, 72, 96, 144, 192),
        "square": (48, 72, 96, 144, 192, 320, 480, 640, 960, 1280),
        "adaptive": (108, 162, 216, 324, 432),
    }
    for variant, dimensions in sizes.items():
        for size in dimensions:
            canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            if variant == "square":
                canvas.paste(BACKGROUND, (0, 0, size, size))
            elif variant == "round":
                ImageDraw.Draw(canvas).ellipse((0, 0, size - 1, size - 1), fill=BACKGROUND)
            ratio = 0.58 if variant == "adaptive" else 0.78
            logo = source.copy()
            logo.thumbnail((max(1, round(size * ratio)),) * 2, Image.Resampling.LANCZOS)
            # Upscale only for the high-density splash, preserving original proportions.
            if max(logo.size) < round(size * ratio):
                factor = size * ratio / max(logo.size)
                logo = logo.resize(tuple(max(1, round(v * factor)) for v in logo.size), Image.Resampling.LANCZOS)
            canvas.alpha_composite(logo, ((size - logo.width) // 2, (size - logo.height) // 2))
            target = DEST / f"{variant}-{size}.png"
            canvas.save(target, optimize=True)
            with Image.open(target) as check:
                assert check.size == (size, size)
    print("Prepared authority logo launcher images:", sum(map(len, sizes.values())))


if __name__ == "__main__":
    prepare()
