"""Build a local NovelBook from explicitly separated plain-text chapters."""

import html
import re

from .image_codec import verified_format
from .novel_source import NovelAsset, NovelBook, NovelChapter


def _image(identifier: str, data: bytes) -> NovelAsset:
    try:
        kind = verified_format(data)
    except (OSError, ValueError, SyntaxError) as error:
        raise ValueError("图片损坏或尺寸超限，请使用 PNG 或 JPEG。") from error
    if kind not in {"jpeg", "png"}:
        raise ValueError("仅支持 PNG 或 JPEG 图片。")
    suffix = "jpg" if kind == "jpeg" else "png"
    return NovelAsset(identifier, identifier + "." + suffix, data, "image/" + kind)


def local_book(title: str, author: str, text: str, cover: bytes | None = None,
               illustrations: dict[str, bytes] | None = None) -> NovelBook:
    title, author = title.strip(), author.strip()
    if not title or max(len(title), len(author)) > 200:
        raise ValueError("请填写书名。书名和作者各最多 200 个字符。")
    if len(text.encode("utf-8")) > 2 * 1024**2:
        raise ValueError("正文超过 2 MiB，请分卷处理。")
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", title + author + text):
        raise ValueError("文本中含有无效字符。")
    images = illustrations or {}
    if len(images) > 100 or sum(map(len, images.values())) + len(cover or b"") > 32 * 1024**2:
        raise ValueError("插图最多 100 张，图片合计不得超过 32 MiB。")
    used = {}
    chapters = []
    heading = ""
    blocks = []

    def finish():
        if not heading:
            return
        if not blocks:
            raise ValueError(f"章节缺少正文或图片：{heading}")
        chapters.append(NovelChapter(heading, "\n".join(blocks)))
        blocks.clear()

    for line in text.removeprefix("\ufeff").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("# "):
            finish()
            heading = line[2:].strip()
            if len(heading) > 200 or len(chapters) >= 1000:
                raise ValueError("章节最多 1,000 章，标题最多 200 个字符。")
            continue
        if not heading:
            raise ValueError("请以 # 加空格和章节标题开始。")
        marker = re.fullmatch(r"\[\[(.+?)\]\]", line)
        if marker:
            name = marker[1]
            if name not in images:
                raise ValueError(f"缺少插图：{name}")
            if name not in used:
                used[name] = _image(f"art-{len(used) + 1}", images[name])
            blocks.append(f'<p><img src="asset:{used[name].id}" alt=""/></p>')
        else:
            blocks.append(f"<p>{html.escape(line)}</p>")
    finish()
    if not chapters:
        raise ValueError("请至少提供一个章节。")
    if images.keys() - used.keys():
        raise ValueError("存在未引用的插图，请检查文件名及插图标记。")
    return NovelBook(title, author, "", chapters=chapters, cover=_image("cover", cover) if cover is not None else None,
                     assets=list(used.values()))
