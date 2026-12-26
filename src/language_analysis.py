"""Decide whether the reading-order text supports a single CJK language."""

import re
from dataclasses import dataclass, replace

import lxml.etree as etree

from .opf_metadata import language_elements
from .recognition import Recognition


XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"

# 简体/繁体差异字（在另一种文体中几乎不会出现）
_SC_DIFF_CHARS = set(
    "这来个为从见说时会长们与门书后过对让应该问听写点爱电话里么"
    "国兴卫习产买亏云亚仓儿党兰关养军农决冻净击处务协厂厅历压参"
    "发变台叶吓启员园场坏块坚坛垫壳壶备复头夹夺奖奥妆妇妈妩姗孙"
    "学宝实宠审宫宽宾对寻导寿将尔尝层属岗岛峡币帅师帐帧帮常干并"
    "广庄庆库应废开异弃张弥弯弹强归当录彦彻征径忆忏志忧念总怼怃"
    "怅恳恶恼悬悫悦悮悯惊惨惩惫惭惮惯愤愿憔"
)
_TC_DIFF_CHARS = set(
    "這來個為從見說時會長們與門書後過對讓應該問聽寫點愛電話裡麼"
    "國興衛習產買虧雲亞倉兒黨蘭關養軍農決凍淨擊處務協廠廳歷壓參"
    "發變臺葉嚇啟員園場壞塊堅壇墊殼壺備復頭夾奪獎奧妝婦媽嫵姍孫"
    "學寶實寵審宮寬賓對尋導壽將爾嘗層屬崗島峽幣帥師帳幀幫常幹並"
    "廣莊慶庫應廢開異棄張彌彎彈強歸當錄彥徹徵徑憶懺誌憂唸總懟憮"
    "悵懇惡惱懸慤悅悞憫驚慘懲憊慚憚慣憤願憭"
)


_KANA = re.compile(r"[ぁ-ゖァ-ヺｦ-ﾝ]+")
_HANGUL = re.compile(r"[\uac00-\ud7a3\u1100-\u11ff\u3130-\u318f]+")
_HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
_LETTER = re.compile(r"[^\W\d_]+")
_SIMPLIFIED = re.compile("[" + "".join(sorted(_SC_DIFF_CHARS - _TC_DIFF_CHARS)) + "]")
_TRADITIONAL = re.compile("[" + "".join(sorted(_TC_DIFF_CHARS - _SC_DIFF_CHARS)) + "]")


def family(tag: str) -> str:
    return tag.strip().lower().replace("_", "-").split("-", 1)[0]


@dataclass(frozen=True)
class LanguageDecision:
    target: str = ""
    reason: str = ""
    replace_pages: frozenset[str] = frozenset()
    recognition: Recognition = Recognition("low", "未取得正文样本")

    @property
    def allow_direction_change(self) -> bool:
        return family(self.target) in {"zh", "ko"}


@dataclass(frozen=True)
class ScriptCounts:
    han: int
    kana: int
    hangul: int
    other: int
    simplified: int
    traditional: int

    @classmethod
    def from_text(cls, text: str) -> "ScriptCounts":
        # Count runs, so a long chapter does not allocate one string per letter.
        han = sum(map(len, _HAN.findall(text)))
        kana = sum(map(len, _KANA.findall(text)))
        hangul = sum(map(len, _HANGUL.findall(text)))
        other = max(0, sum(map(len, _LETTER.findall(text))) - han - kana - hangul)
        return cls(han, kana, hangul, other, len(_SIMPLIFIED.findall(text)), len(_TRADITIONAL.findall(text)))

    def __add__(self, other: "ScriptCounts") -> "ScriptCounts":
        return ScriptCounts(self.han + other.han, self.kana + other.kana, self.hangul + other.hangul,
                            self.other + other.other, self.simplified + other.simplified,
                            self.traditional + other.traditional)

    @property
    def letters(self) -> int:
        return self.han + self.kana + self.hangul + self.other

    def language(self) -> str:
        # Han is shared. Require a substantial local share of kana/Hangul, and
        # leave a gap between the thresholds for quotations and continuous prose.
        total = self.letters
        if total < 10:
            return ""
        if self.other >= total * 0.8:
            return "other"
        if self.kana >= 10 and self.kana >= total * 0.25 and self.hangul < total * 0.08:
            if self.simplified >= max(10, total * 0.09):
                return "mixed"
            return "ja"
        if self.hangul >= 10 and self.hangul >= total * 0.6 and self.kana < total * 0.08 and self.han < total * 0.25:
            return "ko"
        if self.han >= 10 and self.han >= total * 0.7 and self.kana + self.hangul <= total * 0.1:
            if self.traditional > max(2, self.simplified * 2):
                return "zh-TW"
            if self.simplified > max(2, self.traditional * 2):
                return "zh-CN"
            return "zh"
        return "mixed"


_NON_PROSE = {"rt", "rp", "script", "style", "q", "blockquote"}
_LANGUAGE_BLOCKS = {"article", "section", "div", "p", "li", "aside", "main", "pre", "td"}


def _language_text(body: etree._Element, text: str, language: str) -> tuple[str, set[str]]:
    """Keep block-language evidence distinct from inline quotations and ruby readings."""
    block_tags: set[str] = set()
    if not body.xpath("boolean(.//*[@lang or @xml:lang])") and next(
            body.iter(*(f"{{*}}{name}" for name in _NON_PROSE)), None) is None:
        return text, block_tags

    def prose(node):
        if node.text:
            yield node.text
        for child in node:
            if isinstance(child.tag, str) and (kind := etree.QName(child).localname) not in _NON_PROSE:
                tag = child.get(XML_LANG) or child.get("lang")
                if tag and kind in _LANGUAGE_BLOCKS:
                    block_tags.add(tag.strip())
                if not tag or not language or family(tag) == language:
                    yield from prose(child)
            if child.tail:
                yield child.tail

    return "".join(prose(body)), block_tags


class LanguageAnalysis:
    """Count each chapter once. Only retain enough evidence to decide and apply a repair."""

    def __init__(self, package: etree._Element):
        self.declared = [(node.text or "").strip() for node in language_elements(package)]
        self.tags: set[str] = set()
        self.totals = ScriptCounts(0, 0, 0, 0, 0, 0)
        self.chapters: dict[str, str] = {}
        self.ambiguous_letters = 0

    def add(self, href: str, root: etree._Element, body: etree._Element, text: str) -> None:
        tags = [element.get(attr, "").strip() for element in (body, root) for attr in (XML_LANG, "lang")]
        language = next((family(tag) for tag in tags if tag), "")
        prose, block_tags = _language_text(body, text, language)
        sample = ScriptCounts.from_text(prose)
        if not sample.letters and not block_tags:
            return
        self.tags.update(block_tags)
        self.tags.update(tag for tag in tags if tag)
        self.totals += sample
        if sample.letters < 20:
            return
        detected = sample.language()
        if detected in {"mixed", "other"}:
            # A short imprint among thousands of letters is not a second language.
            self.ambiguous_letters += sample.letters
            return
        if detected in {"ja", "ko"} and sample.han >= 40:
            # A substantial standalone Chinese passage can be hidden by a longer translation.
            for paragraph in body.iter("{*}p"):
                if paragraph.get(XML_LANG) or paragraph.get("lang"):
                    continue
                passage = "".join(paragraph.itertext())
                if len(passage) >= 40 and not _KANA.search(passage) and not _HANGUL.search(passage):
                    if ScriptCounts.from_text(passage).language() in {"zh-CN", "zh-TW"}:
                        detected = "mixed"
                        break
        self.chapters[href] = detected

    def decide(self) -> LanguageDecision:
        decision = self._decide()
        counts = self.totals
        basis = (f"正文共 {counts.letters} 个文字字符，汉字 {counts.han}、假名 {counts.kana}、"
                 f"韩文 {counts.hangul}，参与逐章判断 {len(self.chapters)} 章")
        if counts.simplified or counts.traditional:
            basis += f"，简体特征字 {counts.simplified}、繁体特征字 {counts.traditional}"
        reasons = {
            "mixed language declarations": "存在多种语言声明",
            "mixed chapter text": "正文包含不同语种或混排段落",
            "conflicting chapter language": "章节语言与书籍声明不一致",
            "mixed Chinese scripts": "各章简繁体证据不一致",
            "insufficient evidence to replace declared language": "正文证据不足以改写原语言声明",
        }
        if decision.reason == "insufficient CJK evidence":
            evidence = Recognition("low", basis + "，中日韩文字样本不足，保留原标签")
        elif decision.reason:
            evidence = Recognition("low", basis, (reasons[decision.reason] + "，保留原标签",))
        else:
            original = (self.declared[0] if self.declared else "") or (next(iter(self.tags)) if len(self.tags) == 1 else "")
            original = original.lower().replace("_", "-")
            conflicts = ()
            if not original or original == "und":
                basis += "，根据正文补充语言"
            elif original == "zh" and decision.target in {"zh-CN", "zh-TW"}:
                basis += "，根据简繁体特征细化 zh 标签"
            elif original != decision.target.lower().replace("_", "-"):
                conflicts = ("正文判断与原语言标签不同，按正文修正匹配页面",)
            confidence = "high" if counts.letters >= 80 and not conflicts else "medium"
            evidence = Recognition(confidence, basis, conflicts)
        return replace(decision, recognition=evidence)

    def _decide(self) -> LanguageDecision:
        declared = self.declared[0] if self.declared else ""
        tags = {family(tag) for tag in self.tags}
        if len(self.declared) > 1 or len(tags) > 1 or family(declared) == "mul":
            return LanguageDecision(reason="mixed language declarations")
        totals = self.totals
        detected = totals.language()
        primary = family(detected)
        if not detected or detected == "other":
            return LanguageDecision(reason="insufficient CJK evidence")
        if (detected == "mixed" or any(family(tag) != primary for tag in self.chapters.values())
                or self.ambiguous_letters > totals.letters * 0.02):
            return LanguageDecision(reason="mixed chapter text")
        original = declared or (next(iter(self.tags)) if len(self.tags) == 1 else "")
        if tags and primary not in tags and family(declared) not in tags:
            return LanguageDecision(reason="conflicting chapter language")
        if family(original) == primary:
            # Keep script/region subtags such as zh-Hant-HK and ja-JP.
            if primary == "zh" and original.lower() in {"zh", "zh-cn", "zh-tw"} and detected != "zh":
                variants = {tag.lower() for tag in self.tags} - {"zh"}
                if len(variants) > 1 or set(self.chapters.values()) - {"zh", detected}:
                    return LanguageDecision(reason="mixed Chinese scripts")
                # Do not overwrite a regional tag based on a handful of Han characters.
                strong = (totals.han >= 1000 and max(totals.simplified, totals.traditional)
                          > 10 * max(5, min(totals.simplified, totals.traditional)))
                if strong and original.lower() != detected.lower() and variants <= {"zh-cn", "zh-tw"}:
                    return LanguageDecision(detected, replace_pages=frozenset(
                        href for href, tag in self.chapters.items() if tag == detected
                    ))
            return LanguageDecision(original)
        if original and family(original) != "und":
            # An existing declaration needs stronger contrary evidence than a missing one.
            if (totals.letters < 80 or detected == "zh" or
                    (primary == "ja" and totals.kana < totals.letters * 0.4)):
                return LanguageDecision(reason="insufficient evidence to replace declared language")
        return LanguageDecision(detected, replace_pages=frozenset(self.chapters))
