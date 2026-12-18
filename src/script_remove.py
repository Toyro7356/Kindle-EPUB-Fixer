import posixpath
import re
from pathlib import Path
from urllib.parse import unquote

import lxml.etree as etree

from .constants import NS_OPF, NS_XHTML
from .epub_io import opf_dir
from .utils import write_xhtml_doc


def _local_path(reference: str) -> str:
    path = unquote(re.split(r"[?#]", reference, maxsplit=1)[0]).replace("\\", "/")
    if ":" in path or path.startswith("/") or "\0" in path:
        return ""
    return posixpath.normpath(path) if path else ""


def _is_helper_file(path: Path, item_id: str, include_kobo: bool) -> bool:
    name = path.name.lower()
    if re.fullmatch(r"_{8,}(?:_\d+)?", path.stem):
        name = item_id.lower()
    if name in {"notereplace.js", "torich-1.0.js"} or (include_kobo and name == "kobo.js"):
        return True
    if not path.is_file() or path.stat().st_size > 256 * 1024:
        return False
    content = path.read_bytes()
    if not content.removeprefix(b"\xef\xbb\xbf").strip():
        return True
    if name == "script.js":
        return all(marker in content for marker in (
            b"document.onreadystatechange", b"querySelectorAll", b"webkitAnimationend", b"change",
        ))
    return name.startswith("jquery-") and b"jquery" in content[:256].lower()


def _is_edge_image_fallback(script: etree._Element) -> bool:
    code = (script.text or "").strip()
    return (
        code.startswith('if(navigator.userAgent.toLowerCase().match("edge")){')
        and code.endswith("}}}")
        and code.count("{") == 4
        and "document.onreadystatechange" in code
        and "change-image-show" in code
    )


def _remove_element(element: etree._Element) -> None:
    parent = element.getparent()
    previous = element.getprevious()
    if element.tail:
        if previous is None:
            parent.text = (parent.text or "") + element.tail
        else:
            previous.tail = (previous.tail or "") + element.tail
    parent.remove(element)


def remove_known_helper_scripts(opf_path: str, *, include_kobo: bool = False) -> int:
    base_dir = Path(opf_dir(opf_path))
    tree = etree.parse(opf_path)
    manifest = tree.getroot().find(f"{{{NS_OPF}}}manifest")
    if manifest is None:
        return 0
    items = manifest.findall(f"{{{NS_OPF}}}item")
    helpers = set()
    for item in items:
        href = _local_path(item.get("href", ""))
        if not href or href.startswith("../"):
            continue
        if "javascript" not in item.get("media-type", "").lower() and not href.lower().endswith(".js"):
            continue
        if _is_helper_file(base_dir / href, item.get("id", ""), include_kobo):
            helpers.add(href)

    changed = 0
    updated_manifest = False
    script_tag = f"{{{NS_XHTML}}}script"
    for item in items:
        href = _local_path(item.get("href", ""))
        if href in helpers:
            manifest.remove(item)
            updated_manifest = True
            changed += 1
            continue
        if item.get("media-type") != "application/xhtml+xml" or not href:
            continue
        path = base_dir / href
        if not path.is_file():
            continue
        try:
            doc = etree.parse(str(path))
        except etree.XMLSyntaxError:
            continue
        root = doc.getroot()
        modified = False
        for script in list(root.iter(script_tag)):
            source = script.get("src")
            if source:
                local = _local_path(source)
                if not local:
                    continue
                resolved = posixpath.normpath(posixpath.join(posixpath.dirname(href), local))
                is_navigation = "nav" in item.get("properties", "").split() or path.name.lower() in {
                    "navigation-documents.xhtml", "navigation-toc.xhtml", "toc.xhtml", "toc.html", "toc.htm",
                }
                name = posixpath.basename(local).lower()
                kobo = name == "kobo.js" and (include_kobo or is_navigation)
                missing_note_helper = (
                    name == "notereplace.js" and not resolved.startswith("../")
                    and not (base_dir / resolved).is_file()
                )
                if resolved not in helpers and not kobo and not missing_note_helper:
                    continue
            elif not _is_edge_image_fallback(script):
                continue
            _remove_element(script)
            modified = True
        if not modified:
            continue
        write_xhtml_doc(doc, path)
        changed += 1
        props = item.get("properties", "").split()
        if "scripted" in props and not root.xpath("//*[local-name()='script'] | //@*[starts-with(name(), 'on')]"):
            props.remove("scripted")
            if props:
                item.set("properties", " ".join(props))
            else:
                item.attrib.pop("properties", None)
            updated_manifest = True

    for href in helpers:
        path = base_dir / href
        if path.is_file():
            path.unlink()
            changed += 1
    if updated_manifest:
        tree.write(opf_path, encoding="utf-8", xml_declaration=True)
    return changed
