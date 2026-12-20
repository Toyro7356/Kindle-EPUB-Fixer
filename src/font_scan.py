import os
import re
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import quote, unquote
import lxml.etree as etree
from .constants import NS_OPF, NS_XHTML
from .epub_io import book_path, find_opf, opf_dir
from .opf_metadata import get_effective_book_language
from .text_io import read_text_file, write_text_file
from .utils import LogCallback, _default_log, write_xhtml_doc
from .font_matching import (
    FontScanResult,
    _GENERIC_FONT_KEYWORDS,
    _FONT_SIZE_PATTERN,
    _normalize_font_name,
    _is_builtin_or_generic_font,
)


def _strip_css_comments(css_content: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css_content, flags=re.DOTALL)


def _split_font_family_list(value: str) -> List[str]:
    items: List[str] = []
    current: List[str] = []
    quote: Optional[str] = None
    depth = 0

    for char in value:
        if quote:
            if char == quote:
                quote = None
            else:
                current.append(char)
            continue

        if char in {"'", '"'}:
            quote = char
            continue
        if char == "(":
            depth += 1
            current.append(char)
            continue
        if char == ")":
            depth = max(depth - 1, 0)
            current.append(char)
            continue
        if char == "," and depth == 0:
            token = "".join(current).strip()
            if token:
                items.append(token)
            current = []
            continue
        current.append(char)

    token = "".join(current).strip()
    if token:
        items.append(token)

    families: List[str] = []
    for token in items:
        stripped = re.sub(r"\s*!important\s*$", "", token.strip(), flags=re.IGNORECASE).strip().strip("\"'")
        normalized = _normalize_font_name(stripped)
        if not stripped or normalized in _GENERIC_FONT_KEYWORDS:
            continue
        if normalized.startswith("var("):
            continue
        families.append(stripped)
    return families


def _extract_families_from_font_shorthand(value: str) -> Set[str]:
    shorthand = value.strip()
    shorthand = re.sub(r"\s*!important\s*$", "", shorthand, flags=re.IGNORECASE)
    match = _FONT_SIZE_PATTERN.search(shorthand)
    if not match:
        return set()
    trailing = shorthand[match.end() :].strip()
    if not trailing:
        return set()
    return {_normalize_font_name(name) for name in _split_font_family_list(trailing)}


def _extract_css_used_families(css_content: str) -> Set[str]:
    content = _strip_css_comments(css_content)
    used: Set[str] = set()

    for match in re.finditer(r"font-family\s*:\s*([^;}{]+)", content, re.IGNORECASE):
        used.update(_normalize_font_name(name) for name in _split_font_family_list(match.group(1)))

    for match in re.finditer(r"(?<!-)\bfont\s*:\s*([^;}{]+)", content, re.IGNORECASE):
        used.update(_extract_families_from_font_shorthand(match.group(1)))

    return {family for family in used if family}


def _parse_css_font_faces(css_content: str) -> List[Dict[str, Optional[str]]]:
    content = _strip_css_comments(css_content)
    faces: List[Dict[str, Optional[str]]] = []
    for match in re.finditer(r"@font-face\s*\{(.*?)\}", content, re.IGNORECASE | re.DOTALL):
        block = match.group(1)
        family_match = re.search(
            r'font-family\s*:\s*["\']?([^";\']+)["\']?\s*(?:;|$)',
            block,
            re.IGNORECASE,
        )
        src_match = re.search(r"src\s*:\s*([^;]+)(?:;|$)", block, re.IGNORECASE)
        if not family_match:
            continue
        family = _normalize_font_name(family_match.group(1))
        src_url = None
        fmt = None
        if src_match:
            src_decl = src_match.group(1)
            url_match = re.search(
                r'url\s*\(\s*["\']?([^"\')]+)["\']?\s*\)',
                src_decl,
                re.IGNORECASE,
            )
            if url_match:
                src_url = url_match.group(1)
                format_match = re.search(
                    r'format\s*\(\s*["\']?([^"\')]+)["\']?\s*\)',
                    src_decl,
                    re.IGNORECASE,
                )
                fmt = format_match.group(1).lower() if format_match else None
        faces.append({"family": family, "src_url": src_url, "format": fmt})
    return faces


def _resolve_font_asset_path(
    base_dir: Path,
    owner_path: Path,
    src_url: str,
) -> Optional[Path]:
    if src_url.startswith(("http://", "https://", "data:")):
        return None
    src_url = unquote(src_url.split("#", 1)[0])
    try:
        if src_url.startswith("/") and not src_url.startswith("//"):
            return book_path(base_dir, base_dir, src_url[1:])
        return book_path(base_dir, owner_path.parent, src_url)
    except ValueError:
        return None


def _collect_css_scan(
    css_content: str,
    owner_path: Path,
    base_dir: Path,
    embedded: Dict[str, Dict],
    broken_faces: Set[str],
    used_families: Set[str],
) -> None:
    used_families.update(_extract_css_used_families(css_content))

    for face in _parse_css_font_faces(css_content):
        family = face["family"] or ""
        if not family:
            continue

        src_url = face["src_url"]
        if not src_url:
            if not _is_builtin_or_generic_font(family):
                broken_faces.add(family)
            continue

        resolved = _resolve_font_asset_path(base_dir, owner_path, src_url)
        if resolved is None or not resolved.exists():
            if not _is_builtin_or_generic_font(family):
                broken_faces.add(family)
            continue

        fmt = face["format"]
        if not fmt:
            suffix = resolved.suffix.lower()
            if suffix == ".woff2":
                fmt = "woff2"
            elif suffix == ".woff":
                fmt = "woff"
            elif suffix in {".ttf", ".otf"}:
                fmt = suffix.lstrip(".")

        embedded[family] = {
            "path": resolved,
            "format": fmt,
            "css_path": owner_path,
            "src_url": src_url,
        }


def _collect_xhtml_paths(opf_path: str, tree=None) -> List[Path]:
    if tree is None:
        tree = etree.parse(opf_path)
    base_dir = Path(opf_dir(opf_path))
    items = tree.xpath(
        "//opf:manifest/opf:item[@media-type='application/xhtml+xml' or @media-type='text/html']",
        namespaces={"opf": NS_OPF},
    )

    paths: List[Path] = []
    for item in items:
        href = item.get("href")
        if not href:
            continue
        path = (base_dir / href.replace("/", os.sep)).resolve()
        if path.exists():
            paths.append(path)
    return paths


def scan_fonts(temp_dir: str, *, _package=None) -> FontScanResult:
    base_dir = Path(temp_dir).resolve()
    opf_path, tree = _package if _package is not None else (find_opf(temp_dir), None)
    css_files = list(base_dir.rglob("*.css"))
    embedded: Dict[str, Dict] = {}
    broken_faces: Set[str] = set()
    used_families: Set[str] = set()

    for css_path in css_files:
        css_content = read_text_file(css_path)
        _collect_css_scan(css_content, css_path, base_dir, embedded, broken_faces, used_families)

    for xhtml_path in _collect_xhtml_paths(opf_path, tree):
        try:
            doc = etree.parse(str(xhtml_path))
        except etree.XMLSyntaxError:
            continue

        for style_elem in doc.findall(f".//{{{NS_XHTML}}}style"):
            css_text = style_elem.text or ""
            _collect_css_scan(css_text, xhtml_path, base_dir, embedded, broken_faces, used_families)

        for elem in doc.xpath("//*[@style]"):
            style = elem.get("style") or ""
            used_families.update(_extract_css_used_families(style))

    missing = {
        family
        for family in (used_families | broken_faces)
        if family not in embedded and (family in broken_faces or not _is_builtin_or_generic_font(family))
    }
    used_families = {family for family in used_families if not _is_builtin_or_generic_font(family)}

    return FontScanResult(
        embedded=embedded,
        missing=missing,
        css_files=css_files,
        used_families=used_families,
    )


def _fallback_font_family(language: str) -> str:
    if language.startswith("zh"):
        return "serif"
    if language.startswith("ja"):
        return "TBMincho, serif"
    if language.startswith("ko"):
        return "serif"
    return "serif"


def _sanitize_css_font_family(
    css_content: str,
    missing: Set[str],
    fallback: str,
    replacements: Optional[Dict[str, Tuple[str, ...]]] = None,
) -> str:
    replacements = replacements or {}

    def _replace_decl(match: re.Match[str]) -> str:
        prefix = match.group(1)
        values = match.group(2)
        kept: List[str] = []
        seen: Set[str] = set()
        for part in _split_font_family_list(values):
            normalized = _normalize_font_name(part)
            if normalized not in missing:
                if normalized not in seen:
                    kept.append(part if part.startswith(("'", '"')) else part)
                    seen.add(normalized)
                continue
            for replacement in replacements.get(normalized, ()):
                replacement_normalized = _normalize_font_name(replacement)
                if replacement_normalized in seen:
                    continue
                kept.append(replacement)
                seen.add(replacement_normalized)
        if kept:
            return prefix + ", ".join(kept)
        return prefix + fallback

    pattern = re.compile(r"(font-family\s*:\s*)([^;}\n]+?)(?=[;}\n]|$)", re.IGNORECASE)
    return pattern.sub(_replace_decl, css_content)


def _remove_font_face_blocks(css_content: str, families: Set[str]) -> Tuple[str, int]:
    normalized_families = {_normalize_font_name(family) for family in families}
    removed = 0

    def _replace_face(match: re.Match[str]) -> str:
        nonlocal removed
        block = match.group(0)
        family_match = re.search(
            r"font-family\s*:\s*[\"']?([^;\"']+)[\"']?\s*;",
            block,
            re.IGNORECASE,
        )
        if family_match and _normalize_font_name(family_match.group(1)) in normalized_families:
            removed += 1
            return ""
        return block

    content = re.sub(
        r"@font-face\s*\{[^{}]*\}",
        _replace_face,
        css_content,
        flags=re.IGNORECASE | re.DOTALL,
    )
    return content, removed


def sanitize_missing_fonts(
    temp_dir: str,
    missing: Set[str],
    log: LogCallback = _default_log,
    font_scan: Optional[FontScanResult] = None,
    replacements: Optional[Dict[str, Tuple[str, ...]]] = None,
) -> None:
    if not missing:
        return

    opf_path = find_opf(temp_dir)
    language = get_effective_book_language(opf_path)
    fallback = _fallback_font_family(language)
    css_files = list(font_scan.css_files) if font_scan is not None else list(scan_fonts(temp_dir).css_files)

    removed_faces = 0
    replaced_css = 0

    for css_path in css_files:
        content = read_text_file(css_path)
        updated, removed = _remove_font_face_blocks(content, missing)
        updated = _sanitize_css_font_family(updated, missing, fallback, replacements=replacements)
        if updated != content:
            write_text_file(css_path, updated)
            replaced_css += 1
        removed_faces += removed

    if removed_faces:
        log(f"已移除 {removed_faces} 个缺失字体的 @font-face 声明")
    if replaced_css:
        log(f"已在 {replaced_css} 个样式表中替换缺失字体为回退字体")

    replaced_html = 0
    for xhtml_path in _collect_xhtml_paths(opf_path):
        try:
            doc = etree.parse(str(xhtml_path))
        except etree.XMLSyntaxError:
            continue

        changed = False

        for style_elem in doc.findall(f".//{{{NS_XHTML}}}style"):
            original = style_elem.text or ""
            updated, _ = _remove_font_face_blocks(original, missing)
            updated = _sanitize_css_font_family(updated, missing, fallback, replacements=replacements)
            if updated != original:
                style_elem.text = updated
                changed = True

        for elem in doc.xpath("//*[@style]"):
            style = elem.get("style") or ""
            if not style or "font-family" not in style.lower():
                continue
            new_style = _sanitize_css_font_family(style, missing, fallback, replacements=replacements)
            if new_style != style:
                elem.set("style", new_style)
                changed = True

        if changed:
            write_xhtml_doc(doc, xhtml_path)
            replaced_html += 1

    if replaced_html:
        log(f"已在 {replaced_html} 个 HTML 文件中替换缺失字体为回退字体")


def _remove_obsolete_font_faces(
    opf_path: str,
    families: Set[str],
    css_files: List[Path],
    log: LogCallback = _default_log,
) -> None:
    if not families:
        return

    removed_faces = 0

    for css_path in css_files:
        content = read_text_file(css_path)
        updated, removed = _remove_font_face_blocks(content, families)
        if updated != content:
            write_text_file(css_path, updated)
            removed_faces += removed

    for xhtml_path in _collect_xhtml_paths(opf_path):
        try:
            doc = etree.parse(str(xhtml_path))
        except etree.XMLSyntaxError:
            continue

        changed = False
        for style_elem in doc.findall(f".//{{{NS_XHTML}}}style"):
            css_text = style_elem.text or ""
            updated, removed = _remove_font_face_blocks(css_text, families)
            if updated != css_text:
                style_elem.text = updated
                removed_faces += removed
                changed = True

        if changed:
            write_xhtml_doc(doc, xhtml_path)

    if removed_faces:
        log(f"已移除 {removed_faces} 个已补全字体的旧 @font-face 声明")


def _collect_text_characters(opf_path: str) -> str:
    chars: Set[str] = set()
    for xhtml_path in _collect_xhtml_paths(opf_path):
        try:
            doc = etree.parse(str(xhtml_path))
        except etree.XMLSyntaxError:
            continue
        chars.update("".join(doc.getroot().itertext()))

    chars.update(chr(i) for i in range(32, 127))
    chars.update("\n\r\t")
    return "".join(chars)
