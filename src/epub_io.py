import ntpath
import os
import posixpath
import re
import shutil
import zipfile
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote, unquote

import lxml.etree as etree

from .constants import NSMAP
from .text_io import read_text_file, write_text_file


MAX_ENTRIES = 20_000
MAX_ENTRY_BYTES = 256 * 1024**2
MAX_BOOK_BYTES = 2 * 1024**3
FREE_SPACE_RESERVE = 128 * 1024**2


def has_protection_metadata(root: Path) -> bool:
    return any((root / "META-INF" / name).is_file() for name in ("encryption.xml", "signatures.xml"))


def book_path(root: Path, base: Path, reference: str) -> Path:
    """Keep raw filesystem references and their URI-decoded forms in this book."""
    root = root.resolve()
    raw = reference.replace("\\", "/")
    if os.sep != "\\" and raw != reference:
        raise ValueError("EPUB 文件引用包含反斜杠")
    for name in {raw, unquote(raw).replace("\\", "/")}:
        if not name or name.startswith("/") or ":" in name or "\0" in name:
            raise ValueError("EPUB 包含不安全的文件引用")
        # Reject escapes before resolve() can touch an external directory or network share.
        parts = list(base.relative_to(root).parts)
        for part in name.split("/"):
            if part in ("", "."):
                continue
            if part == "..":
                if not parts:
                    raise ValueError("EPUB 文件引用超出解压目录")
                parts.pop()
            elif ntpath.isreserved(part):
                raise ValueError("EPUB 文件引用包含无效路径")
            else:
                parts.append(part)
        if not (base / name).resolve().is_relative_to(root):
            raise ValueError("EPUB 文件引用超出解压目录")
    return (base / raw).resolve()


_INVALID_ZIP_PATH_CHARS = re.compile(r'[<>:"\\|?*\x00-\x1f]')
_REFERENCE_TEXT_SUFFIXES = {
    ".css",
    ".html",
    ".htm",
    ".ncx",
    ".opf",
    ".svg",
    ".xhtml",
    ".xml",
}


def _quote_zip_path(path: str) -> str:
    return "/".join(quote(segment, safe="-._~") for segment in path.split("/"))


def _sanitize_zip_segment(segment: str) -> str:
    if segment in {"", ".", ".."}:
        return "_"

    sanitized = _INVALID_ZIP_PATH_CHARS.sub("_", segment).rstrip(" .")
    if not sanitized:
        sanitized = "_"

    if ntpath.isreserved(sanitized):
        sanitized = f"_{sanitized}"
    return sanitized


def _sanitize_zip_name(name: str) -> str:
    normalized = name.replace("\\", "/")
    is_dir = normalized.endswith("/")
    parts = [
        _sanitize_zip_segment(part)
        for part in normalized.split("/")
        if part not in {"", "."}
    ]
    if not parts:
        return normalized

    sanitized = "/".join(parts)
    if is_dir:
        sanitized += "/"
    return sanitized


def _dedupe_zip_name(name: str, used_names: set[str]) -> str:
    if name.endswith("/"):
        used_names.add(name.rstrip("/").lower())
        return name

    parent, filename = posixpath.split(name)
    stem, ext = posixpath.splitext(filename)
    candidate = name
    counter = 2
    while candidate.lower() in used_names:
        candidate_name = f"{stem}_{counter}{ext}"
        candidate = f"{parent}/{candidate_name}" if parent else candidate_name
        counter += 1

    used_names.add(candidate.lower())
    return candidate


def _build_safe_name_mapping(infos: list[zipfile.ZipInfo]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    used_names: set[str] = set()

    for info in infos:
        original = info.filename.replace("\\", "/")
        candidate = _sanitize_zip_name(original)
        safe_name = _dedupe_zip_name(candidate, used_names)
        mapping[original] = safe_name

    return mapping


def _reference_variants(original: str) -> set[str]:
    variants = {original, _quote_zip_path(original)}
    if not original.startswith("."):
        variants.add(f"./{original}")
        variants.add(f"./{_quote_zip_path(original)}")
    return variants


def _rewrite_mapped_references(temp_dir: str, mapping: dict[str, str], remaining: int) -> None:
    changed_targets = {
        original: safe
        for original, safe in mapping.items()
        if original != safe and not original.endswith("/")
    }
    if not changed_targets:
        return

    text_entries = [
        (original, safe)
        for original, safe in mapping.items()
        if not safe.endswith("/") and Path(safe).suffix.lower() in _REFERENCE_TEXT_SUFFIXES
    ]
    temp_root = Path(temp_dir)

    for current_original, current_safe in text_entries:
        file_path = temp_root / current_safe.replace("/", os.sep)
        if not file_path.exists():
            continue

        current_original_dir = posixpath.dirname(current_original) or "."
        current_safe_dir = posixpath.dirname(current_safe) or "."
        replacements: set[tuple[str, str]] = set()

        for target_original, target_safe in changed_targets.items():
            original_rel = posixpath.relpath(target_original, current_original_dir)
            safe_rel = posixpath.relpath(target_safe, current_safe_dir)
            safe_ref = _quote_zip_path(safe_rel)
            for variant in _reference_variants(original_rel):
                replacements.add((variant, safe_ref))

        content = read_text_file(file_path)
        updated = content
        limit = min(MAX_ENTRY_BYTES, file_path.stat().st_size + remaining)
        for old, new in sorted(replacements, key=lambda pair: len(pair[0]), reverse=True):
            if old != new:
                if len(new) > len(old) and len(updated) + updated.count(old) * (len(new) - len(old)) > limit:
                    raise ValueError("EPUB 引用重写后超出安全大小限制")
                updated = updated.replace(old, new)

        if updated != content:
            size = len(updated.encode("utf-8"))
            if size > limit:
                raise ValueError("EPUB 引用重写后超出安全大小限制")
            remaining -= size - file_path.stat().st_size
            write_text_file(file_path, updated)


def unpack_epub(epub_path: str, temp_dir: str, check_active: Callable[[], None] | None = None) -> None:
    with zipfile.ZipFile(epub_path, "r") as zf:
        infos = zf.infolist()
        temp_root = Path(temp_dir).resolve()
        remaining = min(MAX_BOOK_BYTES, shutil.disk_usage(temp_root).free - FREE_SPACE_RESERVE)
        if (len(infos) > MAX_ENTRIES or any(i.file_size > MAX_ENTRY_BYTES for i in infos)
                or sum(i.file_size for i in infos) > remaining):
            raise ValueError("EPUB 解压后超出安全限制或磁盘空间不足")
        unique = {}
        for info in infos:
            name = info.filename.replace("\\", "/")
            segments = [segment for segment in name.split("/") if segment not in (".", "")]
            if not segments or segments[0] == "__MACOSX" or segments[-1] == ".DS_Store":
                continue
            unique.setdefault("/".join(segments), info)
        infos = list(unique.values())
        mapping = _build_safe_name_mapping(infos)
        directories = set()
        for name in mapping.values():
            if name.count("/") > 64:
                raise ValueError("EPUB 目录层级过深")
            directories.update(Path(name).parents)
            if len(directories) > MAX_ENTRIES:
                raise ValueError("EPUB 目录数量超出安全限制")

        for info in infos:
            if check_active:
                check_active()
            original = info.filename.replace("\\", "/")
            safe_name = mapping[original]
            if not safe_name.strip("/."):
                continue
            target_path = temp_root / safe_name.replace("/", os.sep)
            if info.is_dir() or safe_name.endswith("/"):
                target_path.mkdir(parents=True, exist_ok=True)
                continue

            target_path.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as source, target_path.open("wb") as target:
                entry_remaining = MAX_ENTRY_BYTES
                while chunk := source.read(64 * 1024):
                    if check_active:
                        check_active()
                    remaining -= len(chunk)
                    entry_remaining -= len(chunk)
                    if min(remaining, entry_remaining) < 0:
                        raise ValueError("EPUB 解压后超出安全限制")
                    target.write(chunk)

        _rewrite_mapped_references(temp_dir, mapping, remaining)


def resource_compression(path: Path) -> int:
    if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".woff", ".woff2"}:
        return zipfile.ZIP_STORED
    return zipfile.ZIP_DEFLATED


def repack_epub(temp_dir: str, output_path: str, check_active: Callable[[], None] | None = None) -> None:
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", b"application/epub+zip", compress_type=zipfile.ZIP_STORED)
        for root, dirs, files in os.walk(temp_dir):
            dirs[:] = [d for d in dirs if d != "__MACOSX"]
            for file in files:
                abs_path = Path(root) / file
                arcname = str(abs_path.relative_to(temp_dir)).replace(os.sep, "/")
                if arcname == "mimetype" or file == ".DS_Store":
                    continue
                compression = resource_compression(abs_path)
                if check_active is None:
                    zf.write(str(abs_path), arcname, compress_type=compression)
                    continue
                check_active()
                info = zipfile.ZipInfo.from_file(abs_path, arcname)
                info.compress_type = compression
                with abs_path.open("rb") as original, zf.open(info, "w") as target:
                    while chunk := original.read(128 * 1024):
                        check_active()
                        target.write(chunk)


def find_opf(temp_dir: str) -> str:
    root = Path(temp_dir).resolve()
    container_path = book_path(root, root, "META-INF/container.xml")
    if not container_path.exists():
        raise FileNotFoundError("META-INF/container.xml does not exist")
    tree = etree.parse(str(container_path))
    for rf in tree.xpath("//container:rootfiles/container:rootfile", namespaces=NSMAP):
        full_path = rf.get("full-path")
        if full_path:
            package = book_path(root, root, full_path)
            # The repair passes consume the same manifest, including nested manifests.
            # Validate before analysis, recursive cleanup or any reference-based I/O.
            for item in etree.parse(str(package)).xpath("//opf:item", namespaces=NSMAP):
                href = item.get("href")  # Includes default attributes supplied by a DTD.
                if href:
                    book_path(root, package.parent, href)
            return str(package)
    raise FileNotFoundError("No rootfile entry found in container.xml")


def opf_dir(opf_path: str) -> str:
    return str(Path(opf_path).parent)
