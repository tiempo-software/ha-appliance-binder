"""Render icon.png, icon@2x.png and logo.png from the same geometry as icon.svg.

The Home Assistant brands repository wants PNGs on a transparent background.
Nothing on the dev Mac rasterises SVG with transparency, so this draws the
icon again with Pillow, supersampled for smooth edges. Keep the numbers in
step with icon.svg.

    uv run python brands/appliance_binder/render.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent
BLUE = "#03a9f4"
INK = "#1c2b36"
WHITE = "#ffffff"
SCALE = 8  # supersampling factor over the 256 px design grid

FONT_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)


def _s(value: float) -> int:
    return round(value * SCALE)


def _line(
    draw: ImageDraw.ImageDraw, points: list[tuple[float, float]], width: float
) -> None:
    """Draw a polyline with round caps and joins."""
    scaled = [(_s(x), _s(y)) for x, y in points]
    draw.line(scaled, fill=INK, width=_s(width), joint="curve")
    r = _s(width) / 2
    for x, y in (scaled[0], scaled[-1]):
        draw.ellipse((x - r, y - r, x + r, y + r), fill=INK)


def draw_icon() -> Image.Image:
    """Draw the binder at 256 * SCALE pixels on a transparent background."""
    image = Image.new("RGBA", (_s(256), _s(256)), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    # Cover and page
    draw.rounded_rectangle((_s(56), _s(36), _s(208), _s(220)), radius=_s(18), fill=BLUE)
    draw.rounded_rectangle(
        (_s(80), _s(54), _s(196), _s(202)), radius=_s(10), fill=WHITE
    )
    # Rings
    for y in (84, 128, 172):
        _line(draw, [(48, y), (80, y)], 10)
    for y in (84, 128, 172):
        draw.ellipse(
            (_s(48 - 12), _s(y - 12), _s(48 + 12), _s(y + 12)),
            fill=WHITE,
            outline=INK,
            width=_s(6),
        )
    # Plug: prongs, body (flat top, half-circle bottom), cord
    _line(draw, [(120, 86), (120, 112)], 10)
    _line(draw, [(156, 86), (156, 112)], 10)
    _line(draw, [(104, 130), (104, 112), (172, 112), (172, 130)], 10)
    draw.arc(
        (_s(104), _s(130 - 34), _s(172), _s(130 + 34)),
        start=0,
        end=180,
        fill=INK,
        width=_s(10),
    )
    _line(draw, [(138, 164), (138, 188)], 10)
    return image


def _font(size: int) -> ImageFont.FreeTypeFont:
    for candidate in FONT_CANDIDATES:
        if Path(candidate).exists():
            index = 1 if candidate.endswith(".ttc") else 0  # Helvetica.ttc: 1 is Bold
            return ImageFont.truetype(candidate, size, index=index)
    msg = "No TrueType font found for the wordmark"
    raise FileNotFoundError(msg)


def draw_logo(icon: Image.Image) -> Image.Image:
    """Draw the icon plus the wordmark, 256 px tall, transparent background."""
    height = 256
    text = "Appliance Binder"
    font = _font(88)
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    left, top, right, bottom = probe.textbbox((0, 0), text, font=font)
    width = height + 8 + (right - left) + 16
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    image.alpha_composite(icon.resize((height, height), Image.LANCZOS))
    draw = ImageDraw.Draw(image)
    y = (height - (bottom - top)) / 2 - top
    draw.text((height + 8 - left, y), text, font=font, fill=INK)
    return image


def main() -> None:
    """Write the three PNGs next to this script."""
    big = draw_icon()
    big.resize((256, 256), Image.LANCZOS).save(HERE / "icon.png")
    big.resize((512, 512), Image.LANCZOS).save(HERE / "icon@2x.png")
    draw_logo(big).save(HERE / "logo.png")
    for name in ("icon.png", "icon@2x.png", "logo.png"):
        with Image.open(HERE / name) as image:
            print(name, image.size, image.mode)  # noqa: T201


if __name__ == "__main__":
    main()
