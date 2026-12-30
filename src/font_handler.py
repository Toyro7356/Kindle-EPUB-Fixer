import os
from pathlib import Path
from typing import Dict, Optional, Union
from fontTools.ttLib import TTFont
import lxml.etree as etree
from .constants import NS_OPF
from .epub_io import book_path, find_opf, has_protection_metadata, opf_dir
from .text_io import read_text_file, write_text_file
from .utils import LogCallback, _default_log
from .font_matching import (
    _run_fonttools_quietly,
    FontScanResult,
    ResolvedFontPlan,
    ImportedFontSpec,
    SystemFontEntry,
    KINDLE_BUILTIN_FONTS,
    _normalize_font_name,
    writable_font_settings_path,
    user_font_dir,
    clear_font_caches,
    resolve_missing_font_plan,
    resolve_missing_font_specs,
    _coerce_imported_font_spec,
)
from .font_scan import (
    _collect_xhtml_paths,
    scan_fonts,
    sanitize_missing_fonts,
    _remove_obsolete_font_faces,
    _collect_text_characters,
)
from .font_conversion import (
    _unique_path_with_suffix,
    _safe_font_filename,
    _save_sfnt,
    _materialize_imported_font,
    _subset_font,
)
from .font_manifest import (
    _quote_asset_ref,
    _relative_to_base,
    _normalize_asset_href,
    _font_media_type,
    _ensure_manifest_item,
    _ensure_font_stylesheet,
    _rewrite_asset_paths_in_text,
    _rewrite_asset_paths_in_xhtml,
)


def _mislabeled_sfnt(path: Path) -> str | None:
    """Require agreement between the sfnt signature and the actual outline tables."""
    with path.open("rb") as stream:
        magic = stream.read(4)
    if path.suffix.lower() == ".ttf" and magic == b"OTTO":
        suffix = ".otf"
    elif path.suffix.lower() == ".otf" and magic in (b"\0\1\0\0", b"true"):
        suffix = ".ttf"
    else:
        return None
    try:
        with TTFont(path, lazy=True) as font:
            if "head" not in font or "cmap" not in font:
                return None
            if suffix == ".otf" and ("CFF " in font or "CFF2" in font) and "glyf" not in font:
                return suffix
            if suffix == ".ttf" and "glyf" in font and "loca" in font:
                return suffix
    except Exception:
        # Leave corrupt data untouched for the output validator.
        return None
    return None


def _correct_sfnt_paths(root, opf_path, tree, manifest, renamed, log):
    if has_protection_metadata(root) or tree.xpath("//*[@xml:base]"):
        return
    base = Path(opf_dir(opf_path))
    declared = {_normalize_asset_href(item.get("href", ""))
                for item in manifest.findall(f"{{{NS_OPF}}}item")}
    changes = []
    for href in sorted(declared):
        if href in renamed or href.startswith("../") or Path(href).suffix.lower() not in {".ttf", ".otf"}:
            continue
        path = book_path(root, base, href)
        if path.is_file() and (suffix := _mislabeled_sfnt(path)):
            changes.append((href, path, suffix))
    if not changes:
        return
    for page in _collect_xhtml_paths(opf_path, tree):
        try:
            doc = etree.parse(str(page))
        except etree.XMLSyntaxError:
            return
        if doc.xpath("//*[@xml:base] | //*[local-name()='base' and @href]"):
            return
    for href, path, suffix in changes:
        target = _unique_path_with_suffix(path, suffix)
        relative = _relative_to_base(target, base)
        if relative in declared:
            continue
        path.rename(target)
        renamed[href] = relative
        log(f"按字体轮廓修正扩展名 {path.name} -> {target.name}")


def handle_fonts(
    temp_dir: str,
    log: LogCallback = _default_log,
    imported_fonts: Optional[Dict[str, Union[str, ImportedFontSpec]]] = None,
    font_scan: Optional[FontScanResult] = None,
    sanitize_missing: bool = True,
    *,
    _opf_path: Optional[str] = None,
) -> None:
    provided_fonts = {
        _normalize_font_name(family): _coerce_imported_font_spec(spec)
        for family, spec in (imported_fonts or {}).items()
    }

    root = Path(temp_dir).resolve()
    opf_path = _opf_path or find_opf(temp_dir)
    if not Path(opf_path).resolve().is_relative_to(root):
        raise ValueError("OPF outside book directory")
    base_dir = Path(opf_dir(opf_path))
    tree = etree.parse(opf_path)
    manifest = tree.getroot().find(f"{{{NS_OPF}}}manifest")

    for item in tree.iter(f"{{{NS_OPF}}}item"):
        if item.get("href"):
            book_path(root, base_dir, item.get("href"))
    scan = font_scan if font_scan is not None else scan_fonts(temp_dir, _package=(opf_path, tree))
    embedded = {family: dict(info) for family, info in scan.embedded.items()}
    missing = set(scan.missing)
    css_files = list(scan.css_files)

    auto_plan = resolve_missing_font_plan(missing - set(provided_fonts))
    import_plan = dict(auto_plan.imported)
    import_plan.update(provided_fonts)
    builtin_fallbacks = dict(auto_plan.builtin_fallbacks)

    if auto_plan.imported:
        log(f"已自动匹配 {len(auto_plan.imported)} 个缺失字体到可导入字体库")
    if auto_plan.builtin_fallbacks:
        log(f"已为 {len(auto_plan.builtin_fallbacks)} 个缺失字体分配 Kindle 回落字体")
    if auto_plan.unresolved and not provided_fonts:
        log(f"[Warning] 仍有 {len(auto_plan.unresolved)} 个字体未能自动匹配")

    imported_assets: Dict[str, Path] = {}

    if import_plan and missing:
        if manifest is None:
            raise ValueError("Cannot import fonts without an OPF manifest")
        fonts_dir = base_dir / "Fonts"
        fonts_dir.mkdir(exist_ok=True)

        for family in sorted(missing):
            spec = import_plan.get(family)
            if spec is None:
                continue
            try:
                target_path = _materialize_imported_font(spec, family, fonts_dir)
            except Exception as exc:
                log(f"[Warning] 导入字体失败 {family}: {exc}")
                continue

            href = os.path.relpath(target_path, base_dir).replace(os.sep, "/")
            _ensure_manifest_item(manifest, href, _font_media_type(target_path), f"font-{_safe_font_filename(family)}")

            embedded[family] = {
                "path": target_path,
                "format": target_path.suffix.lower().lstrip("."),
                "css_path": None,
                "src_url": os.path.relpath(target_path, base_dir).replace(os.sep, "/"),
            }
            imported_assets[family] = target_path
            missing.discard(family)
            if spec.source == "system":
                source_label = "系统字体"
            elif spec.source == "bundled":
                source_label = "预置字体库"
            else:
                source_label = "外部字体"
            log(f"已导入缺失字体 {family} -> {target_path.name} ({source_label})")

    if imported_assets:
        _remove_obsolete_font_faces(opf_path, set(imported_assets), css_files, log)
        stylesheet_path = _ensure_font_stylesheet(opf_path, manifest, imported_assets)
        if stylesheet_path not in css_files:
            css_files.append(stylesheet_path)

    if missing and sanitize_missing:
        sanitize_missing_fonts(temp_dir, missing, log, font_scan=scan, replacements=builtin_fallbacks)
        missing.clear()
    elif missing:
        log(f"[Warning] 保留排版模式下保留 {len(missing)} 个未解析字体引用")

    text = None
    processed = set()
    renamed: Dict[str, str] = {}

    for family, info in list(embedded.items()):
        font_path = info["path"]
        if font_path in processed or not font_path.exists():
            continue
        if not font_path.resolve().is_relative_to(root):
            raise ValueError("Font outside book directory")
        processed.add(font_path)

        original_name = font_path.name
        original_rel = _relative_to_base(font_path, base_dir)
        ext = font_path.suffix.lower()
        converted = False

        if ext in {".woff", ".woff2"}:
            try:
                with _run_fonttools_quietly(TTFont, str(font_path)) as font:
                    new_path = _save_sfnt(font, font_path)
                font_path.unlink()
                font_path = new_path
                converted = True
                log(f"字体格式转换: {original_name} -> {font_path.name}")
            except Exception as exc:
                log(f"[Warning] 字体格式转换失败 {original_name}: {exc}")
                continue

        if font_path.stat().st_size > 50 * 1024:
            if text is None:
                text = _collect_text_characters(opf_path)
            _subset_font(font_path, text, log)

        if converted:
            renamed[original_rel] = _relative_to_base(font_path, base_dir)
            embedded[family]["path"] = font_path
            embedded[family]["format"] = font_path.suffix.lower().lstrip(".")

    if manifest is not None and sanitize_missing:
        _correct_sfnt_paths(root, opf_path, tree, manifest, renamed, log)

    if renamed:
        for css_path in css_files:
            content = read_text_file(css_path)
            updated = _rewrite_asset_paths_in_text(content, css_path, base_dir, renamed)
            if updated != content:
                write_text_file(css_path, updated)

        for xhtml_path in _collect_xhtml_paths(opf_path):
            _rewrite_asset_paths_in_xhtml(xhtml_path, base_dir, renamed)

        if manifest is not None:
            for item in manifest.findall(f"{{{NS_OPF}}}item"):
                href = item.get("href")
                if not href:
                    continue
                old_rel = _normalize_asset_href(href)
                if old_rel in renamed:
                    new_href = renamed[old_rel]
                    item.set("href", _quote_asset_ref(new_href))
                    item.set("media-type", _font_media_type(Path(new_href)))

    if imported_assets or renamed:
        for href in [*renamed.values(), *(_relative_to_base(path, base_dir) for path in imported_assets.values())]:
            book_path(root, base_dir, href)
        tree.write(opf_path, encoding="utf-8", xml_declaration=True)
