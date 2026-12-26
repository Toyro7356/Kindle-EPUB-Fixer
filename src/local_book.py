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
               illustrations: dict[str, bytes] | None = None, *, volume_syntax: bool = False,
               volume_label: str = "") -> NovelBook:
    title, author = title.strip(), author.strip()
    if not title or len(author) > 200 or (not volume_label and len(title) > 200):
        raise ValueError("请填写书名。书名和作者各最多 200 个字符。")
    if len(title) > 1024 or len(volume_label) > 1024:
        raise ValueError("合成书名过长，请缩短书名或卷名。")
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
    depth = 0
    chapter_count = 0

    def finish():
        nonlocal chapter_count
        if not heading:
            return
        if not blocks:
            raise ValueError(f"章节缺少正文或图片：{heading}")
        chapters.append(NovelChapter(heading, "\n".join(blocks), nav_depth=depth if volume_syntax else None))
        chapter_count += 1
        blocks.clear()

    for line in text.removeprefix("\ufeff").splitlines():
        line = line.strip()
        if not line:
            continue
        if volume_syntax and (marker := re.fullmatch(r"(#{2,33})(?: (.+))?", line)):
            finish()
            heading = ""
            level = len(marker[1]) - 2
            label = (marker[2] or "").strip()
            if level > depth or len(label) > 200 or len(chapters) >= 4000:
                raise ValueError("卷标题层级不连续、过长或数量过多，请核对。")
            if chapters and chapters[-1].is_volume and (not label or level < depth):
                raise ValueError("卷标题后缺少章节。")
            depth = level
            if label:
                chapters.append(NovelChapter(label, is_volume=True, nav_depth=depth))
                depth += 1
            continue
        if line.startswith("# "):
            finish()
            heading = line[2:].strip()
            if len(heading) > 200 or chapter_count >= 1000:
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
    if chapters and chapters[-1].is_volume:
        raise ValueError("卷标题后缺少章节。")
    if not chapter_count:
        raise ValueError("请至少提供一个章节。")
    if images.keys() - used.keys():
        raise ValueError("存在未引用的插图，请检查文件名及插图标记。")
    return NovelBook(title, author, "", chapters=chapters, cover=_image("cover", cover) if cover is not None else None,
                     assets=list(used.values()), volume_label=volume_label)
