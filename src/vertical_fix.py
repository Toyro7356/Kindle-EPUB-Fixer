"""Kindle direction compatibility for novels with unambiguous language and layout."""

from pathlib import Path

import lxml.etree as etree

from .book_profile import BookProfile, detect_book_profile
from .constants import NS_OPF
from .text_io import read_text_file, write_text_file
from .utils import write_xhtml_doc
from .writing_mode import horizontal_css, is_css, vertical_meta


def fix_vertical_writing_mode(opf_path: str, profile: BookProfile | None = None) -> int:
    """Use the same style locations as analysis, re-reading only changed resources."""
    profile = profile or detect_book_profile(opf_path)
    if not profile.allow_direction_change or not profile.has_vertical_writing:
        return 0
    styles = profile.vertical_styles

    base_dir = Path(opf_path).parent
    tree = etree.parse(opf_path)
    metadata = tree.getroot().find(f"{{{NS_OPF}}}metadata")
    changed = 0
    if metadata is not None:
        for meta in metadata.findall(f"{{{NS_OPF}}}meta"):
            if vertical_meta(meta) or (profile.kindle_rtl_hint
                                      and meta.get("name", "").lower().strip() == "primary-writing-mode"
                                      and meta.get("content", "").lower().strip() == "horizontal-rl"):
                metadata.remove(meta)
                changed += 1
        if changed:
            tree.write(opf_path, encoding="utf-8", xml_declaration=True)

    for href in styles.stylesheets:
        path = base_dir / href
        original = read_text_file(path)
        updated = horizontal_css(original)
        if original != updated:
            write_text_file(path, updated)
            changed += 1

    for href in styles.pages:
        path = base_dir / href
        doc = etree.parse(str(path))
        modified = False
        for elem in doc.getroot().iter():
            if inline := elem.get("style"):
                updated = horizontal_css(inline)
                if updated != inline:
                    elem.set("style", updated)
                    modified = True
        for style in doc.iter("{*}style"):
            if not is_css(style):
                continue
            if style.text and (updated := horizontal_css(style.text)) != style.text:
                style.text = updated
                modified = True
        if modified:
            write_xhtml_doc(doc, path)
            changed += 1
    return changed
