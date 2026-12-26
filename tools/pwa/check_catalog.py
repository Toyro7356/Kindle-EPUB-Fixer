"""Verify the actual downloads from the isolated web conversion test."""

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from lxml import etree


def check(source, title, entries, fonts, art):
    with ZipFile(source) as book:
        assert book.testzip() is None
        package = etree.fromstring(book.read("OEBPS/content.opf"))
        assert package.findtext(".//{*}title") == title
        nav = etree.fromstring(book.read("OEBPS/nav.xhtml"))
        ncx = etree.fromstring(book.read("OEBPS/toc.ncx"))
        assert ncx.findtext(".//{*}docTitle/{*}text") == title
        assert [(len(list(a.iterancestors("{*}li"))), a.text) for a in nav.iter("{*}a")][1:] == entries
        assert [(len(list(node.iterancestors("{*}navPoint"))), node.findtext("{*}text"))
                for node in ncx.iter("{*}navLabel")][1:] == entries
        pages = sorted(name for name in book.namelist() if name.startswith("OEBPS/Text/chapter-"))
        assert [b"@font-face" in book.read(page) for page in pages] == fonts
        assert [b"<img" in book.read(page) for page in pages] == art


if __name__ == "__main__":
    root = Path("build/roadmap/pwa-sample")
    name = "【完结】自定"
    outline = [(1, "02 上"), (2, "序章"), (1, "02 下 台版"), (2, "序章")]
    check(root / "web-grouped.epub", name, outline, [False, True], [True, False])
    check(root / "web-grouped-draft.epub", name, outline, [False, False], [True, False])
    with ZipFile(root / "web-split.zip") as archive:
        assert archive.testzip() is None
        assert archive.namelist() == [f"{name} 02 上.epub", f"{name} 02 下 台版.epub"]
        for i, path in enumerate(archive.namelist()):
            check(BytesIO(archive.read(path)), path[:-5], [(1, "序章")], [i == 1], [i == 0])
    print("Browser downloads verified: filenames, OPF, NAV, NCX, chapter fonts, images and ZIP CRC")
