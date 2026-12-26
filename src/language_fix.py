"""Apply conservative language decisions without flattening multilingual markup."""

from pathlib import Path
from urllib.parse import unquote

import lxml.etree as etree

from .constants import NS_DC, NS_OPF
from .content_analysis import analyze_content
from .language_analysis import XML_LANG, LanguageDecision, ScriptCounts, family
from .opf_metadata import language_elements
from .utils import write_xhtml_doc


def _detect_language(text: str) -> str | None:
    language = ScriptCounts.from_text(text).language()
    return language if family(language) in {"zh", "ja", "ko"} else None


def detect_language_from_book(opf_path: str) -> str | None:
    return analyze_content(opf_path).language.target or None


def fix_language_tags(opf_path: str, decision: LanguageDecision | None = None) -> bool:
    decision = decision or analyze_content(opf_path).language
    target = decision.target
    if not target:
        return False

    tree = etree.parse(opf_path)
    root = tree.getroot()
    metadata = root.find(f"{{{NS_OPF}}}metadata")
    declarations = language_elements(root)
    if metadata is None or len(declarations) > 1:
        return False

    changed = False
    element = declarations[0] if declarations else etree.SubElement(metadata, f"{{{NS_DC}}}language")
    original = (element.text or "").strip()
    if original != target:
        element.text = target
        tree.write(opf_path, encoding="utf-8", xml_declaration=True)
        changed = True

    for item in root.findall(f"{{{NS_OPF}}}manifest/{{{NS_OPF}}}item"):
        if item.get("media-type") != "application/xhtml+xml" or not item.get("href"):
            continue
        href = unquote(item.get("href"))
        path = Path(opf_path).parent / href
        try:
            doc = etree.parse(str(path))
        except (OSError, etree.XMLSyntaxError):
            continue
        html = doc.getroot()
        current = {value for key in (XML_LANG, "lang") if (value := html.get(key, "").strip())}
        if len(current) > 1:
            continue
        tag = next(iter(current), target)
        if href in decision.replace_pages and tag.lower() == original.lower():
            tag = target
        elif family(tag) != family(target):
            # Never overwrite a chapter-specific language based on other chapters.
            continue
        if html.get(XML_LANG) != tag or html.get("lang") != tag:
            html.set(XML_LANG, tag)
            html.set("lang", tag)
            write_xhtml_doc(doc, path)
            changed = True
    return changed
