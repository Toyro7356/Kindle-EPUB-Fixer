"""Conservative book titles and structured volume names for web novel exports."""

import re
from dataclasses import dataclass
from decimal import Decimal
from unicodedata import normalize


_SCOPE = r"(?:本篇|本[传傳]|正文|正篇|全[书書]|全篇|全本|番外)"
_STATUS = (
    rf"(?:{_SCOPE}?已?(?:完[结結]|完本|完[毕畢]|完[译譯])|{_SCOPE}已?完|已完"
    r"|[连連][载載]中?|休[载載]中?|停更|已坑)"
)


def _bracketed(pattern: str) -> str:
    pairs = ("[]", "【】", "〔〕", "［］", "（）", "()")
    return "(?:" + "|".join(
        rf"{re.escape(left)}\s*{pattern}\s*{re.escape(right)}" for left, right in pairs
    ) + ")"


_TAG = _bracketed(_STATUS)
_SHORT_TAG = _bracketed("完")
_SEPARATOR = r"(?:\s*[:：|｜]\s*|\s+[-—–]\s+|\s+)"
_PREFIX = re.compile(rf"^(?:({_TAG})(?:{_SEPARATOR})?|({_STATUS}|{_SHORT_TAG}){_SEPARATOR})")
_SUFFIX = re.compile(rf"(?<!\s)(?:(?:{_SEPARATOR})?({_TAG}|{_SHORT_TAG})|{_SEPARATOR}({_STATUS}))$")


@dataclass(frozen=True)
class BookTitle:
    original: str
    display_name: str
    status_tags: tuple[str, ...]

    @property
    def conflicting_status(self) -> bool:
        return (any("完" in tag for tag in self.status_tags)
                and any("完" not in tag for tag in self.status_tags))


def parse_book_title(original: str) -> BookTitle:
    """Separate paired edge markers from the title without altering its typography."""
    title = original.strip()
    prefixes, suffixes = [], []
    while match := _PREFIX.match(title):
        prefixes.append(match[1] or match[2])
        title = title[match.end():].strip()
    while match := _SUFFIX.search(title):
        suffixes.append(match[1] or match[2])
        title = title[:match.start()].strip()
    if not title:
        return BookTitle(original, original.strip(), ())
    return BookTitle(original, title, (*prefixes, *reversed(suffixes)))


def export_title(original: str, override: str = "") -> str:
    """A manual title is final, even if it intentionally includes a status."""
    return override.strip() or parse_book_title(original).display_name


@dataclass(frozen=True)
class VolumeName:
    original: str
    number: str = ""
    span: tuple[str, str] | None = None
    series: str = ""
    part: str = ""
    edition: str = ""
    collection: str = ""
    implicit: bool = False
    conflict: str = ""

    @property
    def display_name(self) -> str:
        """An empty suggestion leaves the original label available to the caller."""
        number = "–".join(self.span) if self.span else self.number
        if not number:
            return ""
        return " ".join(filter(None, (self.series, number, self.part, self.edition, self.collection)))

    def export_label(self, *, single: bool) -> str:
        return self.display_name or ("" if single else export_title(self.original))


_DIGITS = "零一二三四五六七八九"
_ALIASES = str.maketrans("〇两兩壹贰貳叁參肆伍陆陸柒捌玖拾佰", "零二二一二二三三四五六六七八九十百")
_ARABIC = r"[0-9]{1,3}(?:\.[0-9]{1,2})?"
_HAN = rf"[{_DIGITS}十百〇两兩壹贰貳叁參肆伍陆陸柒捌玖拾佰]{{1,6}}"
_NUMBER = rf"(?:{_ARABIC}|{_HAN}|[IVXLCDM]{{1,12}})"
_UNIT = r"[卷巻册冊]"
_BEFORE = rf"(?<![0-9.IVXLCDM{_DIGITS}十百])"
_AFTER = r"(?![0-9a-z]|\.[0-9]|\s*[年月日])"
_PREFIX_UNIT = rf"(?:{_BEFORE}{_UNIT}之?|(?<![a-z])vol(?:ume)?\.?)"
_VOLUME = re.compile(
    rf"{_BEFORE}(?:第\s*)?({_NUMBER})\s*{_UNIT}"
    rf"|{_PREFIX_UNIT}\s*({_NUMBER}){_AFTER}", re.I,
)
_JOIN = r"\s*[-~～〜—–至到]\s*"
_RANGE = re.compile(
    rf"{_BEFORE}(?:第\s*)?({_NUMBER})\s*{_UNIT}?{_JOIN}(?:第\s*)?({_NUMBER})\s*{_UNIT}"
    rf"|{_PREFIX_UNIT}\s*({_NUMBER}){_JOIN}(?:{_PREFIX_UNIT}\s*)?({_NUMBER}){_AFTER}", re.I,
)
_TOTAL = rf"(?:全|共|总计|總計|合计|合計)\s*{_NUMBER}\s*{_UNIT}"
_TOTAL_NOTE = re.compile(rf"[(【\[]\s*{_TOTAL}\s*[)】\]]", re.I)
_NOT_VOLUME = re.compile(
    rf"{_TOTAL}|{_NUMBER}\s*[章話话回集]|(?:^|\s)(?:ep(?:isode)?|ch(?:apter)?)\.?\s*\d", re.I,
)
_NON_VOLUME_NUMBER = re.compile(rf"\d\s*[年月日岁歲才天时時点點分秒]|{_ARABIC}{_JOIN}{_ARABIC}")
# A detached number can also follow a translated title, e.g. "书名 2[台/繁]".
_BARE_NUMBER = re.compile(rf"(?:^|\s)({_ARABIC})\s*(?:[\[【(][^\]】)]*[\]】)]\s*)*$")
_LEADING_NUMBER = re.compile(rf"^({_ARABIC})(?:\s+(?=[^\s\d年月日岁歲才天时時点點分秒章集話话回部季\-~至到])|[、:]|\.\s)")
_BOUNDARY = r"[\s()【】\[\]、:·・/-]"
_SERIES = re.compile(
    rf"(?:^|(?<={_BOUNDARY}))(?:外[传傳伝]|番外篇?|短篇集)(?=$|{_BOUNDARY})"
    rf"|第\s*(?:{_ARABIC}|{_HAN})\s*[季部]"
)
_QUALIFIER = re.compile(
    rf"(?:^|{_BOUNDARY})"
    r"(?:(?P<part>[上中下](?:[卷巻册冊篇部編编集])?|[前后後][篇編编])"
    r"|(?P<edition>[台臺日港陆陸美英]版|[简簡繁][体體]版?|重[译譯]版?|修[订訂]版|新[装裝]?版|"
    r"初版|再版|增[补補]版|文[库庫]版|特[装裝]版|完整版|WEB版)"
    rf"|(?P<collection>合集|合本|合[订訂]本))(?=$|{_BOUNDARY})", re.I,
)


def _chinese_number(text: str) -> int | None:
    text = text.translate(_ALIASES)
    if "十" not in text and "百" not in text:
        return int("".join(str(_DIGITS.index(c)) for c in text)) if len(text) <= 3 else None
    digit = f"[{_DIGITS[1:]}]"
    match = re.fullmatch(rf"(?:({digit})百零?)?(?:({digit}?)十)?({digit}?)", text)
    if not match:
        return None
    hundreds, tens, ones = match.groups()
    return (100 * _DIGITS.index(hundreds or "零")
            + 10 * (_DIGITS.index(tens or "一") if tens is not None else 0)
            + _DIGITS.index(ones or "零"))


def _padded(value: str) -> str:
    if value[0].isascii() and value[0].isdigit():
        integer, dot, decimal = value.partition(".")
        return f"{int(integer):02d}{dot}{decimal}"
    if value.isascii():
        roman = value.upper()
        if not re.fullmatch(r"(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})", roman):
            return ""
        values = dict(zip("IVXLCDM", (1, 5, 10, 50, 100, 500, 1000)))
        digits = [values[c] for c in roman]
        number = sum(-a if a < b else a for a, b in zip(digits, digits[1:] + [0]))
    else:
        number = _chinese_number(value)
    return f"{number:02d}" if number is not None else ""


def parse_volume_name(title: str) -> VolumeName:
    """Prefer an explicit span or unit; leave conflicting and non-volume numbers intact."""
    text = " ".join(normalize("NFKC", export_title(title)).split())
    text = _TOTAL_NOTE.sub(" ", text).strip()
    unknown = VolumeName(title)
    if not text or _NOT_VOLUME.search(text):
        return unknown

    number = ""
    span = None
    implicit = False
    if match := _RANGE.search(text):
        first, last = (_padded(value) for value in match.groups() if value)
        if not first or not last or Decimal(first) >= Decimal(last):
            return VolumeName(title, conflict="卷号范围无效或顺序颠倒")
        span = (first, last)
    elif match := _VOLUME.search(text):
        number = _padded(match[1] or match[2])
        if not number:
            return unknown
    elif _NON_VOLUME_NUMBER.search(text):
        return unknown
    elif match := _BARE_NUMBER.search(text) or _LEADING_NUMBER.match(text):
        number = _padded(match[1])
        if match.re is _BARE_NUMBER:
            implicit = match[1] != text
        else:
            implicit = text[match.end(1)].isspace()
    else:
        return unknown

    start, end = match.span(1) if match.re in (_BARE_NUMBER, _LEADING_NUMBER) else match.span()
    before, after = text[:start], text[end:]
    if _VOLUME.search(before) or _VOLUME.search(after):
        return VolumeName(title, conflict="标题同时包含多个卷号，无法确定单卷或合集")
    if re.search(rf"[0-9]{_JOIN}$", before) or re.match(rf"{_JOIN}(?:第\s*)?{_NUMBER}", after, re.I):
        return VolumeName(title, conflict="卷号范围不明确")
    if _NON_VOLUME_NUMBER.fullmatch(after.strip()):
        return unknown
    rest = f"{before} {after}"
    series = " ".join(re.sub(r"\s+", "", s) for s in _SERIES.findall(rest))
    qualifiers = {}
    for token in _QUALIFIER.finditer(rest):
        key = token.lastgroup
        value = token[key]
        if key in qualifiers and qualifiers[key] != value:
            if key == "edition":
                qualifiers[key] += " " + value
                continue
            return VolumeName(title, conflict="同一卷出现不同的分册或合集标记")
        qualifiers[key] = value
    return VolumeName(title, number, span, series, implicit=implicit and not (series or qualifiers), **qualifiers)


def volume_number(title: str) -> str:
    """Only a single volume has a number. Ranges still have a display name."""
    return parse_volume_name(title).number
