"""LightNovel.fun front matter."""

from __future__ import annotations

import re
from unicodedata import normalize

import lxml.html


FRONT_MATTER_TITLE = re.compile(
    r"^\s*[【〔［「\[]?\s*(?:第\s*[\d一二三四五六七八九十百〇零]+\s*卷[：:· -]*)?"
    r"(?:卷[首头頭前初](?:[语語]|[图圖]|彩[页頁])?|(?:翻[译譯]|[製制]作|出版|[图圖]源|[译譯]者|[扫掃][图圖]|[錄录]入|[书書]籍|作品|本卷)"
    r"\s*(?:信息|[资資][讯訊]|[简簡]介|[说說]明|[资資]料|[职職]员表)|"
    r"封面|[彩扉][页頁]|[简簡]介|翻[译譯](?=\s*(?:[+＋&／/、]|$)))"
    r"(?=$|[\s】〕］」\]:：·+＋&／/、—\-（(])"
)
SUMMARY_LABEL = r"(?:(?:故事|[剧劇]情|[内內]容|作品|[本该該]卷)?[简簡]介|[内內]容提要|梗概|あらすじ|Synopsis|Summary)"
SUMMARY_HEADING = re.compile(rf"^\s*[【〔［「\[]?\s*({SUMMARY_LABEL})\s*[】〕］」\]]?\s*(?:[:：]\s*(.*))?$", re.I)
FRONT_MATTER_END = re.compile(
    r"^(?:(?:本卷)?(?:[目章][录錄]|目次)|contents|table of contents|版[權权][聲声]明|"
    r"(?:作者|[绘繪画畫]|插[画畫图圖]|[译譯]者|翻[譯译]|[图圖]源|下[載载])\s*[:：]|"
    r"[-─━—_=＊*]{3,}|第[0-9一二三四五六七八九十百零〇]+[章节節話话](?:[\s:：.、]|$))", re.I
)


def _volume_summary(wrapper: lxml.html.HtmlElement, title: str) -> list[str]:
    def text_parts(node):
        if node.tag in {"div", "p", "li", "h1", "h2", "h3", "h4", "br", "hr"}:
            yield "\n"
        if node.tag == "hr":
            yield "---"
        if node.text and isinstance(node.tag, str):
            yield node.text
        for child in node:
            yield from text_parts(child)
            if child.tail:
                yield child.tail
        if node.tag in {"div", "p", "li", "h1", "h2", "h3", "h4", "hr"}:
            yield "\n"

    summary: list[str] = []
    in_summary = bool(re.fullmatch(SUMMARY_LABEL, title.strip(), re.I))
    for raw_line in "".join(text_parts(wrapper)).splitlines():
        line = " ".join(raw_line.split())
        if not line:
            continue
        heading = SUMMARY_HEADING.fullmatch(line)
        if heading and not summary:
            in_summary = True
            if heading[2]:
                summary.append(heading[2])
            continue
        if in_summary:
            if heading or FRONT_MATTER_END.match(line):
                break
            summary.append(line)
    return summary


def _front_matter_detection(title: str, summary: list[str] | None = None) -> str:
    if FRONT_MATTER_TITLE.match(normalize("NFKC", title)):
        return "title"
    if summary is None:
        return "unknown"
    return "summary" if summary else "none"
