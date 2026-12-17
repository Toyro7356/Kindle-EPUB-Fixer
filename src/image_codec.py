"""Image operations used by book repair and web sources."""

import io
import sys
from pathlib import Path

if hasattr(sys, "getandroidapilevel"):
    from com.toyro7356.kindleepubfixer.engine import BookImages
else:
    from PIL import Image

    BookImages = None


def image_size(source: Path | bytes) -> tuple[int, int]:
    if BookImages:
        size = BookImages.dimensions(source) if isinstance(source, bytes) else BookImages.fileDimensions(str(source))
        return size[0], size[1]
    with Image.open(io.BytesIO(source) if isinstance(source, bytes) else source) as image:
        return image.size


def verified_format(data: bytes) -> str:
    if BookImages:
        return BookImages.verifiedFormat(data)
    with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "GIF", "WEBP")) as image:
        if image.width * image.height > 40_000_000:
            raise ValueError("图片尺寸超出安全限制")
        image.verify()
        return image.format.lower()


def convert_webp(path: Path) -> Path:
    if BookImages:
        return Path(BookImages.convertWebp(str(path)))
    with Image.open(path) as image:
        alpha = image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info)
        suffix = ".png" if alpha else ".jpg"
        output = path.with_suffix(suffix)
        counter = 1
        while output.exists():
            output = path.with_name(f"{path.stem}_{counter}{suffix}")
            counter += 1
        if alpha:
            image.save(output, "PNG")
        else:
            image.convert("RGB").save(output, "JPEG", quality=95)
        return output


def first_frame_jpeg(data: bytes) -> bytes:
    if BookImages:
        return bytes(BookImages.firstFrameJpeg(data))
    with Image.open(io.BytesIO(data)) as image:
        frame = image.convert("RGBA")
        converted = Image.new("RGB", frame.size, "white")
        converted.paste(frame, mask=frame.getchannel("A"))
        output = io.BytesIO()
        converted.save(output, "JPEG", quality=92)
        return output.getvalue()


def is_animated_gif(data: bytes) -> bool:
    if not BookImages:
        with Image.open(io.BytesIO(data)) as image:
            return bool(getattr(image, "is_animated", False)) or getattr(image, "n_frames", 1) > 1
    if not data.startswith((b"GIF87a", b"GIF89a")) or len(data) < 13:
        return False

    def table_bytes(flags: int) -> int:
        return 3 << ((flags & 7) + 1) if flags & 128 else 0

    position = 13 + table_bytes(data[10])
    frames = 0
    while position < len(data):
        marker = data[position]
        if marker == 0x2C and position + 10 < len(data):
            frames += 1
            if frames == 2:
                return True
            position += 11 + table_bytes(data[position + 9])
        elif marker == 0x21:
            position += 2
        else:
            break
        while position < len(data) and data[position]:
            position += 1 + data[position]
        position += 1
    return False
