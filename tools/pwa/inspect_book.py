"""Inspect the downloaded bytes independently of the application's success message."""

import hashlib
import io
import posixpath
from zipfile import ZIP_STORED, ZipFile

from fontTools.ttLib import TTFont
from lxml import etree


def contents(path):
    with ZipFile(path) as archive:
        assert archive.infolist()[0].filename == "mimetype"
        assert archive.infolist()[0].compress_type == ZIP_STORED
        assert archive.testzip() is None
        package = etree.fromstring(archive.read("OEBPS/content.opf"))
        items = {item.get("id"): item for item in package.findall("{*}manifest/{*}item")}
        paths = {key: "OEBPS/" + item.get("href") for key, item in items.items()}
        assert set(paths.values()).issubset(archive.namelist())
        cover, = [paths[key] for key, item in items.items() if "cover-image" in item.get("properties", "").split()]
        pages = [paths[node.get("idref")] for node in package.findall("{*}spine/{*}itemref")]
        chapters = []
        images = []
        for name in pages:
            page = etree.fromstring(archive.read(name))
            if posixpath.basename(name).startswith("chapter-"):
                chapters.append("".join(page.find("{*}body").itertext()).strip())
            for image in page.iter("{*}img"):
                target = posixpath.normpath(posixpath.join(posixpath.dirname(name), image.get("src")))
                assert target in paths.values()
                images.append(target)
        assert cover in images
        fonts = [name for name in paths.values() if name.startswith("OEBPS/Fonts/")]
        characters = []
        if fonts:
            font_path, = fonts
            assert font_path.endswith(".ttf")
            assert any(posixpath.basename(font_path).encode() in archive.read(page) for page in pages)
            with TTFont(io.BytesIO(archive.read(font_path))) as font:
                assert font.flavor is None and "glyf" in font
                characters = sorted(font.getBestCmap())
        return {
            "chapters": chapters, "font": characters,
            "cover": hashlib.sha256(archive.read(cover)).hexdigest(),
            "images": [hashlib.sha256(archive.read(target)).hexdigest() for target in images],
            "nav": [link.text for link in etree.fromstring(archive.read("OEBPS/nav.xhtml")).iter("{*}a")],
        }
