"""Create a reproducible desktop result and an explicitly synthetic browser input."""

import io
import json
from pathlib import Path
import sys

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from test_font_repair import tiny_font, web_font
from src.tasks import RepairRequest, TaskConfig, run_task
from src.novel_epub import EpubConversionOptions, KindleNovelEpubConverter
from src.novel_source import NovelAsset, NovelBook, NovelChapter
from inspect_book import contents


def picture(color):
    image = io.BytesIO()
    Image.new("RGB", (120, 180), color).save(image, "PNG")
    return image.getvalue()


def sample(folder):
    folder.mkdir(parents=True, exist_ok=True)
    cover = NovelAsset("cover", "cover.png", picture("#17625a"), "image/png")
    font = NovelAsset("print", "print.woff2", web_font(tiny_font(), "woff2"), "font/woff2", kind="font")
    style = '@font-face {font-family: Print; src: url("asset:print")} p { font-family: Print }'
    book = NovelBook("离线样本", "示例作者", "", identifier="urn:local:sample", cover=cover, assets=[font],
                     chapters=[NovelChapter("开篇", "<p>初夏的阅读室，中文。</p>", head_css=(style,))])
    source = KindleNovelEpubConverter(lambda message: None).convert(
        book, EpubConversionOptions(output_path=str(folder / "local-canary.epub"))
    )
    output = folder / "desktop.epub"
    result = run_task(RepairRequest(source, str(output)), config=TaskConfig(font_dirs=()))
    assert result.status == "success", result
    summary = contents(output)
    assert summary["font"] == [ord("中"), ord("文")] and "初夏的阅读室" in summary["chapters"][0]
    (folder / "expected.json").write_text(json.dumps(summary, ensure_ascii=False), "utf-8")
    (folder / "broken.epub").write_bytes(b"Invalid book")
    (folder / "cover.png").write_bytes(cover.data)
    (folder / "chapter.woff2").write_bytes(font.data)
    (folder / "art.png").write_bytes(picture("#954611"))


if __name__ == "__main__":
    sample(Path(sys.argv[1]))
