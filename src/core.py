"""
Kindle EPUB Fixer - Core Engine

Conservative EPUB repair focused on preserving the author's intended layout.
"""

import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Dict, Literal, Optional, Union

from .book_profile import BookProfile, detect_book_profile
from .book_type import detect_book_type
from .comic_fix import sanitize_comic_for_kindle
from .content_analysis import ContentAnalysis, analyze_content
from .css_sanitize import downgrade_risky_css_for_kindle
from .epub_io import find_opf, has_protection_metadata, repack_epub, unpack_epub
from .task_context import work_root
from .epub_validator import ValidationIssue, report_validation, validate_epub
from .font_handler import FontScanResult, ImportedFontSpec, handle_fonts
from .footnote_fix import fix_footnotes_for_kindle
from .html_fix import clean_html_meta, fix_cover_image_references, fix_html_structure, fix_self_closing_tags
from .image_fix import convert_webp_images, update_html_css_webp_refs, update_opf_webp_refs
from .language_fix import fix_language_tags
from .ncx_fix import fix_ncx_parent_navpoints
from .opf_sanitize import fix_spine_direction_for_novel, remove_stale_encryption_xml, sanitize_opf_for_kindle
from .resource_fix import repair_local_asset_references
from .script_remove import remove_known_helper_scripts
from .svg_fix import convert_svg_pages_to_img, remove_stale_svg_properties
from .utils import LogCallback, _default_log
from .vertical_fix import fix_vertical_writing_mode

DirectionMode = Literal["auto", "preserve", "horizontal"]


@dataclass(frozen=True)
class ProcessingPlan:
    book_type: str
    preserve_layout: bool
    has_kobo_markers: bool
    run_novel_compat_repairs: bool
    run_reflow_repairs: bool
    add_rtl_hint: bool


def _temporary_work_dir():
    temp_root = work_root()
    temp_root.mkdir(parents=True, exist_ok=True)
    # Leave room for the publisher's own paths on Windows without long-path support.
    return tempfile.TemporaryDirectory(prefix="kf-", dir=temp_root, ignore_cleanup_errors=True)


def resolve_output_path(epub_path: str, output_path: Optional[str] = None) -> str:
    if output_path:
        candidate = Path(output_path)
        if candidate.exists() and candidate.is_dir():
            return str((candidate / Path(epub_path).name).resolve())
        return str(candidate.resolve())

    input_path = Path(epub_path).resolve()
    output_dir = input_path.parent / "转换后"
    output_dir.mkdir(exist_ok=True)
    return str((output_dir / input_path.name).resolve())


def _apply_safe_repairs(
    temp_dir: str,
    opf_path: str,
    plan: ProcessingPlan,
    content: ContentAnalysis,
    log: LogCallback,
) -> None:
    book_type = plan.book_type
    preserve_layout = plan.preserve_layout
    mapping = convert_webp_images(opf_path)
    if mapping:
        log(f"Converted {len(mapping)} WebP images")
        update_opf_webp_refs(opf_path, mapping)
        update_html_css_webp_refs(opf_path, mapping)

    if remove_stale_encryption_xml(temp_dir):
        log("Removed stale encryption metadata with missing encrypted resources")

    fixed_count = fix_html_structure(opf_path)
    if fixed_count:
        log(f"Fixed HTML structure in {fixed_count} documents")

    helper_cleanup = remove_known_helper_scripts(
        opf_path, include_kobo=plan.has_kobo_markers and not preserve_layout
    )
    if helper_cleanup:
        log(f"Removed {helper_cleanup} known helper script artifacts")

    sc_fixed = fix_self_closing_tags(opf_path)
    if sc_fixed:
        log(f"Fixed self-closing tags in {sc_fixed} documents")

    clean_html_meta(opf_path)

    # Kindle chooses its CJK/Latin font set from language metadata.
    # Keep this repair in the always-safe stage so preserve-layout books
    # do not accidentally stay on the wrong font family bucket.
    if content.language.reason:
        log(f"Kept original language metadata: {content.language.reason}")
    elif fix_language_tags(opf_path, content.language):
        log("Updated language metadata from book content")

    resource_fixed = repair_local_asset_references(
        opf_path, reflow=plan.run_reflow_repairs and not has_protection_metadata(Path(temp_dir)), log=log,
    )
    if resource_fixed:
        log(f"Repaired {resource_fixed} unambiguous local resource references")

    cover_fixed = fix_cover_image_references(opf_path, Path(temp_dir).resolve())
    if cover_fixed:
        log(f"Fixed broken cover image references in {cover_fixed} documents")

    ncx_fixed = fix_ncx_parent_navpoints(opf_path)
    if ncx_fixed:
        log(f"Fixed {ncx_fixed} NCX parent navPoints for Kindle navigation")

    if book_type == "comic":
        if preserve_layout:
            log("Detected comic-like layout; applying conservative Kindle comic enrichment")
        comic_fixed = sanitize_comic_for_kindle(opf_path, preserve_layout=preserve_layout)
        if comic_fixed:
            log(f"Applied {comic_fixed} comic compatibility adjustments")

    sanitize_opf_for_kindle(opf_path, book_type, preserve_layout=preserve_layout, add_rtl_hint=plan.add_rtl_hint)
    log("Sanitized OPF metadata conservatively")


def _apply_reflow_repairs(
    temp_dir: str,
    opf_path: str,
    profile_preserve_layout: bool,
    log: LogCallback,
) -> None:
    if profile_preserve_layout:
        return

    css_sanitized = downgrade_risky_css_for_kindle(opf_path)
    if css_sanitized:
        log(f"Downgraded risky CSS transforms in {css_sanitized} documents")

    svg_converted = convert_svg_pages_to_img(opf_path)
    if svg_converted:
        log(f"Converted {svg_converted} simple SVG wrapper pages to img")

    ff_fixed = fix_footnotes_for_kindle(opf_path)
    if ff_fixed:
        log(f"Normalized footnotes in {ff_fixed} documents")

    stale_removed = remove_stale_svg_properties(opf_path)
    if stale_removed:
        log(f"Removed {stale_removed} stale svg manifest properties")


def _apply_novel_compat_repairs(opf_path: str, profile: BookProfile, log: LogCallback) -> None:
    if fix_spine_direction_for_novel(opf_path, profile):
        log("Adjusted non-Japanese spine progression from rtl to ltr")

    wm_fixed = fix_vertical_writing_mode(opf_path, profile)
    if wm_fixed:
        log(f"Downgraded vertical writing in {wm_fixed} locations")


def _apply_font_repairs(
    temp_dir: str,
    opf_path: str,
    preserve_layout: bool,
    log: LogCallback,
    imported_fonts: Optional[Dict[str, Union[str, ImportedFontSpec]]],
    font_scan: Optional[FontScanResult],
) -> None:
    handle_fonts(
        temp_dir,
        log,
        imported_fonts,
        font_scan=font_scan,
        sanitize_missing=(not preserve_layout),
        _opf_path=opf_path,
    )


def _build_processing_plan(book_type: str, profile: BookProfile, mode: DirectionMode = "auto",
                           protected_package: bool = False) -> ProcessingPlan:
    if mode not in ("auto", "preserve", "horizontal"):
        raise ValueError("未知的书写方向处理模式")
    novel = book_type == "novel" and not protected_package
    candidate = novel and profile.kindle_vertical_candidate
    # A fixed insert can protect layout without making the surrounding prose fixed.
    explicit_horizontal = (mode == "horizontal" and candidate
                           and (not profile.writing_declarations
                                or (profile.writing_declarations == 1 and profile.kindle_rtl_hint)))
    return ProcessingPlan(
        book_type=book_type,
        preserve_layout=profile.preserve_layout,
        has_kobo_markers=profile.has_kobo_adobe_markers,
        run_novel_compat_repairs=(novel and mode != "preserve"
                                  and (profile.allow_direction_change or explicit_horizontal)),
        run_reflow_repairs=(not profile.preserve_layout),
        add_rtl_hint=(candidate and mode != "horizontal" and not profile.writing_declarations),
    )


def process_files(
    temp_dir: str,
    log: LogCallback = _default_log,
    imported_fonts: Optional[Dict[str, Union[str, ImportedFontSpec]]] = None,
    profile: Optional[BookProfile] = None,
    font_scan: Optional[FontScanResult] = None,
    content_analysis: Optional[ContentAnalysis] = None,
    strict_package: bool = False,
    direction_mode: DirectionMode = "auto",
) -> str:
    try:
        opf_path = find_opf(temp_dir)
    except FileNotFoundError as exc:
        if strict_package:
            raise ValueError("EPUB 缺少容器或 OPF 书籍清单") from exc
        log(f"[Warning] Unable to locate OPF: {exc}")
        return "unknown"

    content = content_analysis or analyze_content(opf_path)
    book_type = detect_book_type(opf_path, content)
    profile = profile or detect_book_profile(opf_path, content)
    protected = has_protection_metadata(Path(temp_dir))
    plan = _build_processing_plan(book_type, profile, direction_mode, protected)

    log(f"Detected book type: {plan.book_type}")
    log(f"Detected layout mode: {profile.layout_mode}")
    layout = "固定版式" if profile.layout_mode == "pre-paginated" else "可重排"
    log(f"[识别] {layout} · {profile.recognition.summary}")
    if profile.has_vertical_writing or profile.has_rtl_progression:
        direction = profile.writing_recognition(plan.run_novel_compat_repairs, plan.add_rtl_hint)
        log(f"[识别] 书写方向 · {direction.summary}")
    log(f"[识别] 语言 {content.language.target or '沿用原标签'} · {content.language.recognition.summary}")
    if plan.preserve_layout:
        log("Layout-sensitive structure detected; using preserve-layout repair mode")
    if plan.has_kobo_markers:
        log("Adobe Adept / Kobo markers detected")

    _apply_safe_repairs(temp_dir, opf_path, plan, content, log)
    if plan.run_novel_compat_repairs:
        _apply_novel_compat_repairs(opf_path, replace(profile, allow_direction_change=True), log)
    elif profile.has_vertical_writing or profile.has_rtl_progression:
        log("Preserved original writing mode and reading direction")
    _apply_font_repairs(
        temp_dir,
        opf_path,
        plan.preserve_layout,
        log,
        imported_fonts,
        font_scan,
    )
    if plan.run_reflow_repairs:
        _apply_reflow_repairs(
            temp_dir,
            opf_path,
            plan.preserve_layout,
            log,
        )
    return plan.book_type


def process_epub(
    epub_path: str,
    output_path: Optional[str] = None,
    log: LogCallback = _default_log,
    imported_fonts: Optional[Dict[str, Union[str, ImportedFontSpec]]] = None,
    *,
    strict_package: bool = False,
    direction_mode: DirectionMode = "auto",
    check_active: Callable[[], None] | None = None,
    on_validation: Callable[[list[str]], None] | None = None,
) -> str:
    epub_path = os.path.abspath(epub_path)
    resolved_output_path = resolve_output_path(epub_path, output_path)

    with _temporary_work_dir() as temp_dir:
        unpack_epub(epub_path, temp_dir, check_active)
        book_type = process_files(temp_dir, log, imported_fonts, strict_package=strict_package,
                                  direction_mode=direction_mode)
        repack_epub(temp_dir, resolved_output_path, check_active)

    if check_active:
        check_active()
    try:
        issues = validate_epub(resolved_output_path, book_type)
    except Exception as exc:
        issues = [ValidationIssue(f"Validation raised an exception: {exc}")]
    if on_validation:
        on_validation(issues)
    report_validation(issues, log)

    return resolved_output_path
