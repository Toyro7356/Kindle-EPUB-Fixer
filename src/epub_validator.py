"""
Standalone EPUB validation for processed output.
"""

import posixpath
import re
import zipfile
from pathlib import Path
from typing import Dict, List, Set, Tuple
from urllib.parse import unquote
from xml.etree import ElementTree as ET

from .text_io import _detect_declared_encoding


def _parse_xml_safe(data: bytes) -> ET.Element:
    return ET.fromstring(data)


def _document_text(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    return data.decode(_detect_declared_encoding(data) or "utf-8-sig")


def _find_opf_path(zf: zipfile.ZipFile) -> str:
    container = zf.read("META-INF/container.xml")
    root = _parse_xml_safe(container)
    for rf in root.iter():
        if rf.tag.endswith("rootfile"):
            full_path = rf.get("full-path")
            if full_path:
                return full_path
    raise ValueError("container.xml did not contain a rootfile")


def _zip_path_exists(names: Set[str], path: str) -> bool:
    candidates = {
        path,
        path.lstrip("/"),
        unquote(path),
        unquote(path).lstrip("/"),
    }
    return any(candidate in names for candidate in candidates)


class EpubValidationError(Exception):
    def __init__(self, errors: List[str]) -> None:
        self.errors = errors
        super().__init__("\n".join(errors))


class ValidationIssue(str):
    def __new__(cls, message: str, category: str = "structure", severity: str = "error"):
        instance = super().__new__(cls, message)
        instance.category = category
        instance.severity = severity
        return instance


def report_validation(issues, log):
    if not issues:
        log("Output EPUB validation passed")
    for issue in issues:
        level = getattr(issue, "severity", "error").title()
        log(f"[Validation {level}] {issue}")


def _resolve(owner: str, href: str) -> str:
    path = unquote(href.split("#", 1)[0].split("?", 1)[0])
    return posixpath.normpath(posixpath.join(posixpath.dirname(owner), path)).lstrip("/")


_FONT_TYPES = {
    ".ttf": (b"\0\1\0\0", b"true"), ".otf": (b"OTTO",),
    ".woff": (b"wOFF",), ".woff2": (b"wOF2",), ".ttc": (b"ttcf",), ".otc": (b"ttcf",),
}


def validate_epub(epub_path: str, book_type: str = "", *, expected_chapters=None) -> List[str]:
    issues = _validate(epub_path, book_type, expected_chapters)
    return [issue if isinstance(issue, ValidationIssue) else ValidationIssue(issue) for issue in issues]


def _validate(epub_path, book_type, expected_chapters):
    errors: List[str] = []
    warnings: List[str] = []

    try:
        with zipfile.ZipFile(epub_path, "r") as zf:
            names = set(zf.namelist())
            if "META-INF/container.xml" not in names:
                errors.append("Missing META-INF/container.xml")
                return errors

            try:
                opf_path = _find_opf_path(zf)
            except ValueError as exc:
                errors.append(str(exc))
                return errors

            if opf_path not in names:
                errors.append(f"Missing OPF file: {opf_path}")
                return errors

            try:
                opf_root = _parse_xml_safe(zf.read(opf_path))
            except ET.ParseError as exc:
                errors.append(f"Failed to parse OPF: {exc}")
                return errors

            manifest: Dict[str, Dict[str, str]] = {}
            manifest_ids: Set[str] = set()
            xhtml_items: List[Tuple[str, str]] = []
            css_items: List[Tuple[str, str]] = []
            script_items: List[str] = []

            rendition_layout = ""
            amazon_meta: Dict[str, str] = {}

            for elem in opf_root.iter():
                tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag

                if tag == "item":
                    item_id = elem.get("id")
                    href = elem.get("href")
                    media_type = elem.get("media-type") or ""
                    if not item_id:
                        errors.append("Manifest item missing id")
                        continue
                    if item_id in manifest_ids:
                        errors.append(f"Duplicate manifest id: {item_id}")
                    manifest_ids.add(item_id)
                    if href and media_type == "application/xhtml+xml":
                        xhtml_items.append((item_id, href))
                    elif href and (media_type == "text/css" or href.lower().endswith(".css")):
                        css_items.append((item_id, href))
                    elif href and ("javascript" in media_type or href.lower().endswith(".js")):
                        script_items.append(href)
                    manifest[item_id] = {"href": href or "", "media-type": media_type}

                elif tag == "meta":
                    prop = elem.get("property") or ""
                    name = elem.get("name") or ""
                    if prop == "rendition:layout":
                        rendition_layout = (elem.text or "").strip().lower()
                    if name:
                        amazon_meta[name] = elem.get("content") or ""

            declared = {_resolve(opf_path, item["href"]) for item in manifest.values() if item["href"]}
            for item_id, info in manifest.items():
                href = info["href"]
                if not href:
                    errors.append(ValidationIssue(f"Manifest item missing href: {item_id}", "missing"))
                    continue
                resolved = _resolve(opf_path, href)
                if not _zip_path_exists(names, resolved):
                    errors.append(ValidationIssue(f"Manifest target missing: {href} (id={item_id})", "missing"))
                    continue
                suffix = posixpath.splitext(resolved)[1].lower()
                if suffix in _FONT_TYPES and resolved in names:
                    with zf.open(resolved) as stream:
                        signature = stream.read(4)
                    media = info["media-type"]
                    wrong_media = media in {"font/ttf", "font/otf", "font/woff", "font/woff2"} and media != "font/" + suffix[1:]
                    if signature not in _FONT_TYPES[suffix] or wrong_media:
                        errors.append(ValidationIssue(f"Font format mismatch: {href} ({media})", "format"))

            spine = None
            for elem in opf_root.iter():
                tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
                if tag == "spine":
                    spine = elem
                    break

            expected = {}
            if expected_chapters is not None:
                expected = {f"chapter-{number:04d}": title for number, title in enumerate(expected_chapters, 1)}
                ids = [ref.get("idref") for ref in spine] if spine is not None else []
                for identifier, title in expected.items():
                    if identifier not in ids:
                        errors.append(ValidationIssue(f"Chapter missing from spine: {identifier} {title}", "missing"))
            if spine is None:
                errors.append("OPF is missing a spine element")
            else:
                for itemref in spine:
                    tag = itemref.tag.split("}")[-1] if "}" in itemref.tag else itemref.tag
                    if tag != "itemref":
                        continue
                    idref = itemref.get("idref")
                    if not idref:
                        errors.append("Spine itemref missing idref")
                        continue
                    if idref not in manifest:
                        errors.append(f"Spine references missing manifest id: {idref}")

            xhtml_without_viewport: List[str] = []
            xhtml_with_script: List[str] = []
            xhtml_missing_structure: List[str] = []
            webp_in_zip: List[str] = []

            def check_reference(owner_href, owner, ref):
                ref = ref.strip()
                if not ref or ref.startswith(("#", "//")) or re.match(r"^[a-z][a-z0-9+.-]*:", ref, re.I):
                    return
                target = _resolve(owner, ref)
                if not _zip_path_exists(names, target):
                    errors.append(ValidationIssue(f"Resource missing: {owner_href} -> {ref}", "missing"))
                elif target not in declared:
                    errors.append(ValidationIssue(f"Resource undeclared: {owner_href} -> {ref}", "undeclared"))

            def scan_css(owner_href, owner, css):
                css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
                pattern = r'''(?:url\(\s*|@import\s+(?=["']))(?:"([^"]*)"|'([^']*)'|([^'")\s]+))'''
                for match in re.finditer(pattern, css, re.I):
                    check_reference(owner_href, owner, match[1] or match[2] or match[3] or "")

            for identifier, href in xhtml_items:
                resolved = _resolve(opf_path, href)
                if not _zip_path_exists(names, resolved):
                    continue
                try:
                    raw_bytes = zf.read(resolved if resolved in names else unquote(resolved))
                    content = _document_text(raw_bytes)
                    page = _parse_xml_safe(raw_bytes)
                except (ET.ParseError, LookupError, ValueError, OSError, zipfile.BadZipFile) as exc:
                    errors.append(f"Failed to parse XHTML {href}: {exc}")
                    continue

                if "viewport" not in content.lower():
                    xhtml_without_viewport.append(href)

                if "<script" in content.lower():
                    xhtml_with_script.append(href)

                if book_type == "novel":
                    lowered_content = content.lower()
                    if (
                        "<!doctype" not in lowered_content
                        or "<html" not in lowered_content
                        or "<head" not in lowered_content
                        or "<body" not in lowered_content
                    ):
                        xhtml_missing_structure.append(href)

                for node in page.iter():
                    tag = node.tag.split("}")[-1].lower()
                    if tag == "style":
                        scan_css(href, resolved, node.text or "")
                    if node.get("style"):
                        scan_css(href, resolved, node.get("style"))
                    for key, ref in node.attrib.items():
                        attr = key.split("}")[-1]
                        if attr in {"src", "poster"} or (attr == "href" and tag in {"image", "use", "link"}):
                            check_reference(href, resolved, ref)
                if identifier in expected:
                    body = page.find("{*}body")
                    if body is not None:
                        heading = body.find("{*}h1")
                        if heading is not None:
                            body.text = (body.text or "") + (heading.tail or "")
                            body.remove(heading)
                    if body is None or not (
                        "".join(body.itertext()).strip()
                        or any(node.tag.split("}")[-1] in {"img", "svg", "video", "audio"} for node in body.iter())
                    ):
                        errors.append(ValidationIssue(f"Empty chapter: {href} {expected[identifier]}", "missing"))

            for _, href in css_items:
                resolved = _resolve(opf_path, href)
                if not _zip_path_exists(names, resolved):
                    continue
                try:
                    content = _document_text(zf.read(resolved if resolved in names else unquote(resolved)))
                except (LookupError, ValueError, OSError, zipfile.BadZipFile) as exc:
                    errors.append(ValidationIssue(f"Failed to read CSS {href}: {exc}", "format"))
                    continue
                scan_css(href, resolved, content)

            for name in sorted(names):
                lowered = name.lower()
                if lowered.endswith(".webp"):
                    webp_in_zip.append(name)
                if lowered.endswith(".js") and name not in script_items:
                    script_items.append(name)

            if webp_in_zip:
                warnings.append(f"Found {len(webp_in_zip)} WebP files in ZIP: {webp_in_zip[:3]}")
            if xhtml_with_script:
                warnings.append(f"Found {len(xhtml_with_script)} XHTML files still containing scripts: {xhtml_with_script[:3]}")
            if xhtml_missing_structure:
                errors.append(
                    f"Found {len(xhtml_missing_structure)} generated XHTML files missing doctype/html/head/body: {xhtml_missing_structure[:3]}"
                )
            if script_items:
                warnings.append(f"Found {len(script_items)} JavaScript files: {script_items[:3]}")

            if book_type == "comic":
                explicit_layout_metas = ["fixed-layout", "book-type"]
                has_explicit_comic_layout = rendition_layout == "pre-paginated" or any(
                    name in amazon_meta for name in explicit_layout_metas
                )
                meaningful_missing_viewport = [
                    href
                    for href in xhtml_without_viewport
                    if Path(href).name.lower()
                    not in {"navigation-documents.xhtml", "navigation-toc.xhtml", "toc.xhtml", "toc.html", "toc.htm", "titlepage.xhtml"}
                ]

                if has_explicit_comic_layout and rendition_layout != "pre-paginated":
                    errors.append(
                        f"Comic metadata is inconsistent: rendition:layout should be pre-paginated (current={rendition_layout or 'missing'})"
                    )

                if has_explicit_comic_layout:
                    if meaningful_missing_viewport:
                        errors.append(
                            f"Comic has {len(meaningful_missing_viewport)} pages without viewport: {meaningful_missing_viewport[:3]}"
                        )

            if "mimetype" in names:
                mimetype_info = zf.getinfo("mimetype")
                if mimetype_info.compress_type != zipfile.ZIP_STORED:
                    warnings.append("mimetype should be stored without compression")
            else:
                warnings.append("Missing mimetype file")

    except zipfile.BadZipFile:
        errors.append("File is not a valid ZIP/EPUB")
    except Exception as exc:
        errors.append(f"Validation raised an exception: {exc}")

    return errors + [ValidationIssue(message, "compatibility", "warning") for message in warnings]


def validate_and_raise(epub_path: str, book_type: str = "") -> None:
    issues = validate_epub(epub_path, book_type)
    if issues:
        raise EpubValidationError(issues)
