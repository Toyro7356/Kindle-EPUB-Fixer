"""Export layered Android artwork and desktop icons from the local portrait masters."""

from __future__ import annotations

import argparse
import io
from pathlib import Path
import shutil
import struct

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "android/app/src/main/res"
SIZES = (16, 20, 24, 28, 32, 36, 40, 44, 48, 60, 64, 72, 80, 96, 128, 144, 150, 180, 192, 256, 310, 384, 512, 768, 1024, 2048)
ICO_SIZES = (16, 20, 24, 28, 32, 36, 40, 44, 48, 60, 64, 72, 80, 96, 128, 144, 150, 180, 192, 256)
DESIGNS = {
    "aqua": (0.44, 0.41, "#034567", "#35cbc3", "#111a38", "#147377"),
    "sakura": (0.59, 0.41, "#0f3091", "#97abff", "#171839", "#453679"),
    "smile": (0.60, 0.40, "#0059c2", "#1896ed", "#061135", "#164880"),
    "midnight": (0.50, 0.44, "#112455", "#618bff", "#0b1238", "#162b70"),
    "berry": (0.53, 0.41, "#004b71", "#5fceca", "#201531", "#933852"),
}
LANCZOS = Image.Resampling.LANCZOS


def icon(original: Image.Image, size: int, key: str, rounded: bool = True) -> Image.Image:
    center_x, center_y = DESIGNS[key][:2]
    focus = max(0.0, min(1.0, (72 - size) / 56))
    scale = 1 - 0.22 * focus
    left = min(1 - scale, max(0, 0.5 + (center_x - 0.5) * focus - scale * 0.5))
    top = min(1 - scale, max(0, 0.5 + (center_y - 0.5) * focus - scale * 0.5))
    crop = tuple(value * original.width for value in (left, top, left + scale, top + scale))
    result = original.resize((size, size), LANCZOS, box=crop)
    if size < 256:
        amount = max(focus, 0.24)
        result = ImageEnhance.Contrast(result).enhance(1 + 0.16 * amount)
        result = ImageEnhance.Color(result).enhance(1 + 0.10 * amount)
        result = result.filter(ImageFilter.UnsharpMask(0.68, int(50 + 64 * amount), 3))
    if rounded:
        factor = 8 if size <= 128 else 4 if size <= 768 else 2
        width = size * factor
        mask = Image.new("L", (width, width))
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, width - 1, width - 1), radius=width * 0.226, fill=255)
        result.putalpha(mask.resize((size, size), LANCZOS))
    return result


def write_ico(path: Path, images: dict[int, Image.Image]) -> None:
    header = bytearray(struct.pack("<HHH", 0, 1, len(ICO_SIZES)))
    parts = []
    offset = 6 + len(ICO_SIZES) * 16
    for size in ICO_SIZES:
        bitmap = images[size]
        if size < 64:
            pixel_data = bitmap.transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes("raw", "BGRA")
            stride = (size + 31) // 32 * 4
            mask = bytearray(stride * size)
            for row in range(size):
                for col in range(size):
                    if bitmap.getpixel((col, size - row - 1))[3] < 8:
                        mask[stride * row + col // 8] |= 128 >> (col % 8)
            info = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, len(pixel_data), 0, 0, 0, 0)
            data = info + pixel_data + mask
        else:
            buffer = io.BytesIO()
            bitmap.save(buffer, "PNG")
            data = buffer.getvalue()
        header.extend(struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset))
        parts.append(data)
        offset += len(data)
    path.write_bytes(header + b"".join(parts))
    with Image.open(path) as saved:
        if saved.ico.sizes() != {(size, size) for size in ICO_SIZES}:
            raise ValueError(f"Incomplete ICO: {path.name}")
        for size in ICO_SIZES:
            decoded = saved.ico.getimage((size, size)).convert("RGBA")
            if decoded.tobytes() != images[size].tobytes():
                raise ValueError(f"Invalid {size}px ICO frame in {path.name}")


def background(size: int, key: str, dark: bool) -> Image.Image:
    top, bottom = DESIGNS[key][4:6] if dark else DESIGNS[key][2:4]
    ramp = Image.linear_gradient("L").resize((size, size))
    color = ImageOps.colorize(ramp, top, bottom)
    if key == "smile":
        return color
    draw = ImageDraw.Draw(color, "RGBA")
    for start, thickness, alpha in [(0.43, 0.07, 24), (0.54, 0.014, 36), (1.14, 0.12, 31)]:
        draw.polygon([(0, size * start), (size * start, 0), (size * (start + thickness), 0),
                      (0, size * (start + thickness))], (230, 255, 255, alpha))
    for horizontal, vertical, radius in [(0.05, 0.65, .026), (0.94, 0.15, .034), (0.88, 0.68, .018)]:
        center_x, center_y, width = size * horizontal, size * vertical, size * radius
        points = [(0, -1.25), (.18, -.22), (1, 0), (.18, .2), (0, 1.25), (-.18, .2), (-1, 0), (-.18, -.22)]
        draw.polygon([(center_x + dx * width, center_y + dy * width) for dx, dy in points], (255, 247, 195, 194))
    return color


def bleed(image: Image.Image) -> Image.Image:
    side = 432
    visible = 288
    outer = (side - visible) // 2
    sample = image.resize((visible, visible), LANCZOS)
    result = Image.new(sample.mode, (side, side))
    result.paste(sample, (outer, outer))
    for bound, dest in [(0, 0), (visible - 1, side - outer)]:
        strip = sample.crop((bound, 0, bound + 1, visible))
        result.paste(strip.resize((outer, visible)), (dest, outer))
    for bound, dest in [(outer, 0), (side - outer - 1, side - outer)]:
        strip = result.crop((0, bound, side, bound + 1))
        result.paste(strip.resize((side, outer)), (0, dest))
    return result


def night_tone(portrait: Image.Image) -> Image.Image:
    curve = [round(value * (0.75 + 0.19 * (value / 255) ** 1.6)) for value in range(256)]
    return portrait.point(curve + [min(255, value + 1) for value in curve] + [min(255, value + 7) for value in curve])


def export_design(source: Path, mask: Path, key: str, destination: Path, android: bool) -> None:
    master = Image.open(source).convert("RGB")
    if master.width != master.height or master.width < 1024:
        raise ValueError(f"Expected square artwork of at least 1024px, received {master.size}")
    original_mask = Image.open(mask).convert("L")
    if original_mask.size != master.size:
        raise ValueError(f"Mask and artwork dimensions differ for {key}")
    alpha = original_mask.point(lambda value: (value - 15) * 255 / 225)
    if alpha.getextrema() != (0, 255):
        raise ValueError(f"Missing cutout for {key}")
    folder = destination / key
    folder.mkdir(parents=True, exist_ok=True)
    master.save(folder / "original.png")
    original_mask.save(folder / "alpha.png")
    for variant in ("light", "dark"):
        dark = variant == "dark"
        foreground = night_tone(master) if dark else master.copy()
        foreground.putalpha(alpha)
        backdrop = background(master.width, key, dark)
        artwork = Image.composite(foreground.convert("RGB"), backdrop, alpha)
        if key == "smile" and not dark:
            artwork = master
        elif not dark:
            artwork = Image.blend(artwork, master, 0.68)
        output = folder / variant
        output.mkdir(exist_ok=True)
        versions = {size: icon(artwork, size, key) for size in SIZES}
        for size, graphic in versions.items():
            graphic.save(output / f"reader-{size}.png")
        write_ico(folder / f"reader-{variant}.ico", versions)
        artwork.resize((2048, 2048), LANCZOS).save(output / "square-2048.png")
        layers = output / "adaptive"
        layers.mkdir(exist_ok=True)
        for name, layer in (("face", foreground), ("back", backdrop)):
            adaptive = bleed(layer)
            adaptive.save(layers / f"{name}.png")
            if android:
                resource = RES / ("drawable-night-xxxhdpi" if dark else "drawable-xxxhdpi")
                resource.mkdir(exist_ok=True)
                adaptive.save(resource / f"launcher_{key}_{name}.webp", quality=96, method=6)
        if android:
            avatars = RES / "drawable-nodpi"
            avatars.mkdir(exist_ok=True)
            icon(artwork, 384, key, rounded=False).save(avatars / f"reader_{key}_{variant}.webp", quality=95, method=6)
    print(f"Exported {key} with {len(SIZES)} PNG sizes and {len(ICO_SIZES)} ICO frames per theme", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=ROOT / "android/art")
    parser.add_argument("--output", type=Path, default=ROOT / "dist/Kindle-EPUB-Fixer-Icons")
    parser.add_argument("--android", action="store_true")
    parser.add_argument("--desktop", action="store_true")
    parser.add_argument("--design", choices=tuple(DESIGNS), action="append")
    args = parser.parse_args()
    for key in args.design or (["smile"] if args.input == ROOT / "android/art" else DESIGNS):
        source = args.input / key / "original.png"
        export_design(source, source.with_name("alpha.png"), key, args.output, args.android)
        if key == "smile" and args.desktop:
            assets = ROOT / "native/KindleEpubFixer.WinUI/Assets"
            for variant, suffix in (("light", ""), ("dark", "-dark")):
                folder = args.output / key
                shutil.copyfile(folder / f"reader-{variant}.ico", assets / f"app{suffix}.ico")
                shutil.copyfile(folder / variant / "reader-64.png", assets / f"app{suffix}.png")
                shutil.copyfile(folder / variant / "reader-256.png", ROOT / f"android/art/reader-{variant}.png")
    if args.android:
        import resvg_py

        rendered = resvg_py.svg_to_bytes(svg_path=str(ROOT / "android/art/library.svg"))
        with Image.open(io.BytesIO(rendered)) as library:
            library.save(RES / "drawable-nodpi/book_illustration.webp", lossless=True, method=6)


if __name__ == "__main__":
    main()
