from dataclasses import dataclass, field

import lxml.etree as etree

from .constants import NS_OPF
from .content_analysis import ContentAnalysis, analyze_content
from .opf_metadata import get_declared_languages_from_root
from .recognition import Recognition
from .writing_mode import VerticalStyles, vertical_meta, writing_meta


@dataclass
class BookProfile:
    layout_mode: str = "reflowable"
    page_count: int = 0
    has_fixed_layout_metadata: bool = False
    has_viewport_pages: bool = False
    has_svg_pages: bool = False
    has_javascript: bool = False
    has_vertical_writing: bool = False
    has_rtl_progression: bool = False
    has_kobo_adobe_markers: bool = False
    is_probably_illustrated_layout: bool = False
    svg_page_ratio: float = 0.0
    viewport_page_ratio: float = 0.0
    image_like_page_ratio: float = 0.0
    notes: list[str] = field(default_factory=list)
    fixed_viewport_page_ratio: float = 0.0
    comic_like_svg_page_ratio: float = 0.0
    vertical_styles: VerticalStyles = VerticalStyles()
    allow_direction_change: bool = False
    declared_reflowable: bool = False
    vertical_metadata: bool = False
    traditional_rtl: bool = False
    writing_declarations: int = 0
    kindle_rtl_hint: bool = False

    @property
    def kindle_vertical_candidate(self) -> bool:
        return (self.traditional_rtl and self.layout_mode == "reflowable"
                and self.vertical_styles.predominantly_vertical_rl)

    @property
    def recognition(self) -> Recognition:
        basis = []
        if self.declared_reflowable:
            basis.append("OPF 声明可重排")
        if self.has_fixed_layout_metadata:
            basis.append("OPF 或阅读顺序声明固定版式")
        basis.extend((f"共 {self.page_count} 页", f"固定宽高 {self.fixed_viewport_page_ratio:.0%}",
                      f"图片主导 {self.image_like_page_ratio:.0%}", f"低文字 SVG {self.comic_like_svg_page_ratio:.0%}"))
        if self.viewport_page_ratio > self.fixed_viewport_page_ratio:
            basis.append("忽略未同时指定宽高的视口")
        conflicts = ()
        if self.declared_reflowable and self.fixed_or_illustrated:
            conflicts = ("可重排声明与固定版式或图片页证据并存，保护原布局",)
        strong = self.declared_reflowable or self.has_fixed_layout_metadata or (
            self.fixed_viewport_page_ratio >= 0.8 and self.image_like_page_ratio >= 0.8)
        confidence = "low" if not self.page_count or conflicts else ("high" if strong else "medium")
        return Recognition(confidence, "，".join(basis), conflicts)

    def writing_recognition(self, convert: bool, add_hint: bool = False) -> Recognition:
        basis = []
        if self.vertical_metadata:
            basis.append("OPF 竖排声明")
        if self.vertical_styles.pages:
            basis.append(f"{len(self.vertical_styles.pages)} 个页面含竖排样式")
        if self.vertical_styles.stylesheets:
            basis.append(f"{len(self.vertical_styles.stylesheets)} 份引用样式表含竖排声明")
        if self.has_rtl_progression:
            basis.append("从右向左翻页")
        if self.traditional_rtl and self.vertical_styles.prose_chars:
            styles = self.vertical_styles
            basis.append(f"可重排正文中匹配竖排的字符占 {styles.vertical_rl_chars / styles.prose_chars:.0%}")
        if add_hint:
            basis.append("补充 Kindle 翻页提示 horizontal-rl")
        elif self.kindle_rtl_hint and self.writing_declarations == 1 and not convert:
            basis.append("保留已有 Kindle 翻页提示")
        elif self.kindle_vertical_candidate and self.writing_declarations and not convert:
            basis.append("请核对已有书写方向声明，未自动覆盖")
        elif self.traditional_rtl and self.has_vertical_writing and not convert:
            basis.append("请核对正文方向或书籍保护信息，未补充翻页提示")
        if self.has_vertical_writing:
            basis.append("执行横排兼容转换" if convert else "保留原书写方向")
        else:
            basis.append("未找到竖排声明")
        return Recognition("high" if self.vertical_metadata else "medium", "，".join(basis))

    @property
    def fixed_or_illustrated(self) -> bool:
        return (
            self.layout_mode == "pre-paginated"
            or self.has_fixed_layout_metadata
            or self.fixed_viewport_page_ratio >= 0.15
            or self.comic_like_svg_page_ratio >= 0.35
            or self.image_like_page_ratio >= 0.75
            or self.is_probably_illustrated_layout
        )

    @property
    def preserve_layout(self) -> bool:
        return self.fixed_or_illustrated or self.has_vertical_writing


def detect_book_profile(opf_path: str, content_analysis: ContentAnalysis | None = None) -> BookProfile:
    tree = etree.parse(opf_path)
    root = tree.getroot()
    profile = BookProfile()
    metadata = root.find(f"{{{NS_OPF}}}metadata")
    manifest = root.find(f"{{{NS_OPF}}}manifest")
    spine = root.find(f"{{{NS_OPF}}}spine")
    analysis = content_analysis or analyze_content(opf_path)
    declared_reflowable = False

    if metadata is not None:
        for meta in metadata.findall(f"{{{NS_OPF}}}meta"):
            prop = (meta.get("property") or "").strip().lower()
            name = (meta.get("name") or "").strip().lower()
            text = (meta.text or "").strip().lower()
            meta_content = (meta.get("content") or "").strip().lower()

            if prop == "rendition:layout" and text == "pre-paginated":
                profile.layout_mode = "pre-paginated"
                profile.has_fixed_layout_metadata = True
            if prop == "rendition:layout" and text == "reflowable":
                declared_reflowable = True
                profile.declared_reflowable = True
            if name == "fixed-layout" and meta_content == "true":
                profile.layout_mode = "pre-paginated"
                profile.has_fixed_layout_metadata = True
            if name == "adept.expected.resource":
                profile.has_kobo_adobe_markers = True
            if vertical_meta(meta):
                profile.has_vertical_writing = True
                profile.vertical_metadata = True
            if writing_meta(meta):
                profile.writing_declarations += 1
                if name == "primary-writing-mode" and meta_content == "horizontal-rl":
                    profile.kindle_rtl_hint = True

    if spine is not None:
        if (spine.get("page-progression-direction") or "").lower() == "rtl":
            profile.has_rtl_progression = True
        if any("rendition:layout-pre-paginated" in item.get("properties", "").lower().split()
               for item in spine.findall(f"{{{NS_OPF}}}itemref")):
            profile.has_fixed_layout_metadata = True
            profile.notes.append("Spine includes fixed-layout pages.")

    if manifest is None:
        return profile

    profile.page_count = analysis.page_count
    profile.viewport_page_ratio = analysis.viewport_page_ratio
    profile.fixed_viewport_page_ratio = analysis.fixed_viewport_page_ratio
    profile.svg_page_ratio = analysis.svg_page_ratio
    profile.comic_like_svg_page_ratio = analysis.comic_like_svg_page_ratio
    profile.image_like_page_ratio = analysis.image_like_page_ratio
    profile.has_viewport_pages = analysis.viewport_pages > 0
    profile.has_svg_pages = analysis.svg_pages > 0
    profile.has_javascript = profile.has_javascript or analysis.has_javascript_markup or analysis.js_manifest_refs > 0
    profile.has_vertical_writing = profile.has_vertical_writing or analysis.has_vertical_writing
    profile.vertical_styles = analysis.vertical_styles
    profile.has_kobo_adobe_markers = profile.has_kobo_adobe_markers or analysis.has_kobo_marker_text

    if profile.layout_mode != "pre-paginated" and not declared_reflowable:
        if profile.fixed_viewport_page_ratio >= 0.8:
            profile.layout_mode = "pre-paginated"
            profile.notes.append("Most content pages declare a fixed width and height.")
        elif profile.image_like_page_ratio >= 0.8:
            profile.layout_mode = "pre-paginated"
            profile.notes.append("Most content pages are image-dominant.")

    profile.is_probably_illustrated_layout = (
        profile.page_count > 0
        and (profile.comic_like_svg_page_ratio >= 0.5 or profile.image_like_page_ratio >= 0.8)
    )

    declared = get_declared_languages_from_root(root)
    target = analysis.language.target.lower().replace("_", "-")
    profile.traditional_rtl = (
        profile.has_rtl_progression and len(declared) == 1
        and declared[0].replace("_", "-") in {"zh", "zh-tw", "zh-hant", "zh-hant-tw"}
        and target in {"zh-tw", "zh-hant", "zh-hant-tw"}
    )
    profile.allow_direction_change = (
        analysis.language.allow_direction_change and not profile.fixed_or_illustrated
        and not profile.kindle_rtl_hint
        and not (profile.traditional_rtl and profile.has_vertical_writing)
    )

    if profile.layout_mode == "pre-paginated":
        profile.notes.append("Layout should be preserved.")
    elif profile.preserve_layout:
        profile.notes.append("Layout-sensitive structure detected.")
    elif profile.has_javascript:
        profile.notes.append("Scripts detected but layout does not look fixed-layout.")

    return profile
