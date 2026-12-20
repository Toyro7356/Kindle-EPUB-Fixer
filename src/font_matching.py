import io
import json
import os
import re
import sys
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from .task_context import font_cache, font_directories
from pathlib import Path
from typing import Dict, Iterable, List, NamedTuple, Optional, Set, Tuple, Union
from fontTools.ttLib import TTCollection, TTFont


def _run_fonttools_quietly(fn, *args, **kwargs):
    sink = io.StringIO()
    with redirect_stdout(sink), redirect_stderr(sink):
        return fn(*args, **kwargs)


class FontScanResult(NamedTuple):
    embedded: Dict[str, Dict]
    missing: Set[str]
    css_files: List[Path]
    used_families: Set[str]


class ResolvedFontPlan(NamedTuple):
    imported: Dict[str, "ImportedFontSpec"]
    builtin_fallbacks: Dict[str, Tuple[str, ...]]
    unresolved: Set[str]


@dataclass(frozen=True)
class ImportedFontSpec:
    path: str
    font_number: Optional[int] = None
    source: str = "manual"


@dataclass(frozen=True)
class SystemFontEntry:
    path: str
    family_name: str
    full_name: str
    postscript_name: str
    font_number: Optional[int] = None


KINDLE_BUILTIN_FONTS = {
    "bookerly",
    "amazon ember",
    "ember",
    "baskerville",
    "caecilia",
    "caecilia condensed",
    "futura",
    "georgia",
    "helvetica",
    "palatino",
    "times new roman",
    "times",
    "arial",
    "courier",
    "courier new",
    "comic sans",
    "comic sans ms",
    "trebuchet ms",
    "verdana",
    "garamond",
    "lucida",
    "optima",
    "athelas",
    "iowan old style",
    "serif",
    "sans-serif",
    "sans serif",
    "monospace",
    "cursive",
    "fantasy",
    "default",
    "initial",
    "inherit",
    "none",
    "stsong",
    "stkai",
    "styuan",
    "stsongtc",
    "stkaititc",
    "styuantc",
    "tbmincho",
    "tbgothic",
    "amztsukumincho",
}


_GENERIC_FONT_KEYWORDS = {
    "serif",
    "sans-serif",
    "sans serif",
    "monospace",
    "cursive",
    "fantasy",
    "default",
    "initial",
    "inherit",
    "none",
    "unset",
    "revert",
    "revert-layer",
    "-webkit-standard",
}


_STYLE_SUFFIX_PATTERN = re.compile(
    r"(?i)[\s_-]+(regular|book|roman|normal|medium|semibold|demibold|bold|heavy|black|light|italic|oblique)$"
)

_FONT_SIZE_PATTERN = re.compile(
    r"(?ix)"
    r"(?:^|[\s(])"
    r"(?:xx-small|x-small|small|medium|large|x-large|xx-large|smaller|larger|"
    r"\d*\.?\d+(?:px|pt|pc|in|cm|mm|q|em|rem|ex|ch|vh|vw|vmin|vmax|%))"
    r"(?:\s*/\s*[^ ,;]+)?"
)

_COMMON_FONT_ALIAS_TARGETS = {
    "zhuque fangsong (technical preview)": ("Zhuque Fangsong (technical preview)", "朱雀仿宋（预览测试版）"),
    "朱雀仿宋（预览测试版）": ("Zhuque Fangsong (technical preview)", "朱雀仿宋（预览测试版）"),
    "booksming": ("宋体", "SimSun", "MingLiU", "PMingLiU"),
    "bookskai": ("STKai", "楷体", "KaiTi", "DFKai-SB"),
    "dfkai-sb": ("STKai", "DFKai-SB", "KaiTi", "楷体"),
    "booksheiti": ("黑体", "SimHei", "Microsoft YaHei"),
    "stsong": ("serif", "宋体", "Songti SC"),
    "stsongtc": ("serif", "Songti TC", "MingLiU"),
    "stkai": ("STKai", "楷体", "KaiTi", "DFKai-SB"),
    "stkaiti": ("STKai", "楷体", "KaiTi", "DFKai-SB"),
    "stkaititc": ("STKai", "DFKai-SB", "標楷體"),
    "styuan": ("STYuan", "sans-serif"),
    "styuantc": ("STYuanTC", "sans-serif"),
    "stheiti": ("sans-serif", "黑体", "Heiti SC", "Microsoft YaHei"),
    "stheititc": ("sans-serif", "微軟正黑體", "Microsoft JhengHei", "Heiti TC"),
    "heiti sc": ("sans-serif", "黑体", "Microsoft YaHei"),
    "songti sc": ("serif", "宋体", "SimSun"),
    "songti tc": ("serif", "STSongTC", "MingLiU", "PMingLiU"),
    "kai": ("STKai", "serif", "KaiTi", "楷体"),
    "kaiti sc": ("STKai", "楷体", "KaiTi"),
    "kaiti tc": ("STKaitiTC", "STKai", "DFKai-SB", "標楷體"),
    "fangsong": ("Zhuque Fangsong (technical preview)", "朱雀仿宋（预览测试版）", "仿宋", "FangSong", "仿宋_GB2312"),
    "fangsong sc": ("Zhuque Fangsong (technical preview)", "朱雀仿宋（预览测试版）", "仿宋", "FangSong"),
    "biaukai": ("標楷體", "DFKai-SB", "KaiTi"),
    "標楷體": ("DFKai-SB", "KaiTi", "PMingLiU"),
    "yahei": ("sans-serif", "微软雅黑", "Microsoft YaHei", "黑体", "SimHei"),
    "fang-song": ("Zhuque Fangsong (technical preview)", "朱雀仿宋（预览测试版）", "仿宋", "FangSong", "仿宋_GB2312"),
    "ssa": ("Tempus Sans ITC", "TempusSansITC"),
    "emoji": ("Segoe UI Emoji", "Apple Color Emoji", "Noto Color Emoji", "Segoe UI Symbol"),
    "sym": ("Segoe UI Symbol", "Symbol", "Arial Unicode MS"),
    "zifu": ("Segoe UI Symbol", "Symbol", "Arial Unicode MS"),
    "lucida grande": ("Segoe UI", "Arial", "Helvetica"),
    "serif-ja": ("Yu Mincho", "游明朝", "MS Mincho", "MingLiU", "PMingLiU", "SimSun"),
    "serif-jp": ("Yu Mincho", "游明朝", "MS Mincho", "MingLiU", "PMingLiU", "SimSun"),
    "serif-ja-v": ("Yu Mincho", "游明朝", "MS Mincho", "MingLiU", "PMingLiU", "SimSun"),
    "serif-tw": ("serif", "STSongTC", "MingLiU", "PMingLiU", "Songti TC", "SimSun"),
    "sans-serif-ja": ("Yu Gothic", "游ゴシック", "Meiryo", "MS Gothic", "Microsoft YaHei", "SimHei"),
    "sans-serif-jp": ("Yu Gothic", "游ゴシック", "Meiryo", "MS Gothic", "Microsoft YaHei", "SimHei"),
    "sans-serif-ja-v": ("Yu Gothic", "游ゴシック", "Meiryo", "MS Gothic", "Microsoft YaHei", "SimHei"),
    "sans-serif-tw": ("sans-serif", "Microsoft JhengHei", "JhengHei", "Microsoft YaHei", "SimHei"),
    "dk-songti": ("宋体", "SimSun", "Songti SC"),
    "dk-heiti": ("黑体", "SimHei", "微软雅黑", "Microsoft YaHei"),
    "dk-kaiti": ("楷体", "KaiTi", "楷体_GB2312"),
    "dk-fangsong": ("Zhuque Fangsong (technical preview)", "朱雀仿宋（预览测试版）", "仿宋", "FangSong", "仿宋_GB2312"),
    "dk-xiaobiaosong": ("serif", "STSong", "宋体", "Songti SC"),
    "dk-symbol": ("Segoe UI Symbol", "Symbol", "Arial Unicode MS"),
    "sthupo": ("STHupo", "华文琥珀"),
    "方正兰亭黑": ("微软雅黑", "Microsoft YaHei", "黑体", "SimHei"),
    "方正兰亭宋": ("宋体", "SimSun", "仿宋", "FangSong"),
    "方正书宋": ("宋体", "SimSun", "仿宋", "FangSong"),
    "方正黑体": ("黑体", "SimHei", "微软雅黑", "Microsoft YaHei"),
    "方正楷体": ("楷体", "KaiTi", "楷体_GB2312"),
    "方正仿宋": ("Zhuque Fangsong (technical preview)", "朱雀仿宋（预览测试版）", "仿宋", "FangSong", "仿宋_GB2312"),
    "华文黑体": ("黑体", "SimHei", "微软雅黑", "Microsoft YaHei"),
    "华文宋体": ("宋体", "SimSun", "Songti SC"),
    "华文楷体": ("楷体", "KaiTi", "楷体_GB2312"),
    "华文仿宋": ("Zhuque Fangsong (technical preview)", "朱雀仿宋（预览测试版）", "仿宋", "FangSong", "仿宋_GB2312"),
    "微软雅黑": ("sans-serif", "微软雅黑", "Microsoft YaHei", "黑体", "SimHei"),
    "宋体": ("serif", "宋体", "SimSun", "Songti SC"),
    "黑体": ("sans-serif", "黑体", "SimHei", "微软雅黑", "Microsoft YaHei"),
    "simsun": ("serif", "宋体", "SimSun", "Songti SC"),
    "simhei": ("sans-serif", "黑体", "SimHei", "Microsoft YaHei"),
    "楷体": ("STKai", "楷体", "KaiTi", "楷体_GB2312"),
    "仿宋": ("Zhuque Fangsong (technical preview)", "朱雀仿宋（预览测试版）", "仿宋", "FangSong", "仿宋_GB2312"),
    "幼圆": ("STYuan", "YouYuan", "sans-serif"),
    "youyuan": ("STYuan", "YouYuan", "sans-serif"),
    "細明體": ("serif", "MingLiU", "PMingLiU", "Songti TC"),
    "新細明體": ("serif", "PMingLiU", "MingLiU"),
    "微軟正黑體": ("sans-serif", "Microsoft JhengHei", "JhengHei", "PingFang TC"),
    "游明朝": ("TBMincho", "AMZTsukuMincho", "serif", "Yu Mincho", "游明朝", "MS Mincho"),
    "游ゴシック": ("TBGothic", "sans-serif", "Yu Gothic", "游ゴシック", "MS Gothic", "Meiryo"),
    "明朝": ("TBMincho", "AMZTsukuMincho", "serif", "Yu Mincho", "游明朝", "MS Mincho"),
    "ゴシック": ("TBGothic", "sans-serif", "Yu Gothic", "游ゴシック", "MS Gothic", "Meiryo"),
    "맑은 고딕": ("Malgun Gothic", "Dotum", "Gulim"),
}


_ROLE_PROFILE = {
    "body-serif": ("serif", "STSong", "Bookerly", "Palatino"),
    "body-sans": ("sans-serif", "Helvetica", "Amazon Ember", "Arial"),
    "body-kai": ("STKai", "serif"),
    "toc-title": ("sans-serif", "Helvetica", "Amazon Ember", "Futura"),
    "toc-item-bold": ("sans-serif", "Helvetica", "Amazon Ember", "Arial"),
    "toc-item-light": ("serif", "STSong", "Bookerly", "Palatino"),
    "heading-bold": ("sans-serif", "Helvetica", "Amazon Ember", "Futura"),
    "heading-medium": ("serif", "STSong", "Bookerly", "Palatino"),
    "heading-light": ("STKai", "serif"),
    "emphasis": ("STKai", "serif"),
    "note": ("serif", "STSong", "Bookerly", "Caecilia"),
    "symbol": ("Arial", "Helvetica", "sans-serif"),
    "emoji": ("sans-serif",),
    "illustration": ("sans-serif", "Helvetica", "Amazon Ember", "Arial"),
    "number-serif": ("serif", "Bookerly", "Baskerville", "Georgia"),
    "number-sans": ("sans-serif", "Helvetica", "Amazon Ember", "Arial"),
    "japanese-serif": ("TBMincho", "AMZTsukuMincho", "serif"),
    "japanese-sans": ("TBGothic", "sans-serif"),
}


def _normalize_font_name(value: str) -> str:
    normalized = value.strip().strip("\"'").replace("\u3000", " ")
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized.lower()


def _font_settings_path() -> Path:
    for fonts_root in _font_roots():
        candidate = fonts_root / "font-settings.json"
        if candidate.exists():
            return candidate
    return _font_roots()[0] / "font-settings.json"


def writable_font_settings_path() -> Path:
    return _font_roots()[0] / "font-settings.json"


def user_font_dir() -> Path:
    return _font_roots()[0] / "user"


def clear_font_caches() -> None:
    _load_font_settings.cache_clear()
    _load_system_font_index.cache_clear()


@font_cache
def _load_font_settings() -> Dict[str, object]:
    default_settings: Dict[str, object] = {
        "family_aliases": {},
    }

    config_path = _font_settings_path()
    if not config_path.exists():
        return default_settings

    try:
        loaded = json.loads(config_path.read_text(encoding="utf-8"))
    except Exception:
        return default_settings

    if not isinstance(loaded, dict):
        return default_settings

    family_aliases = loaded.get("family_aliases")
    if isinstance(family_aliases, dict):
        normalized_aliases: Dict[str, List[str]] = {}
        for family, values in family_aliases.items():
            if not isinstance(family, str):
                continue
            if isinstance(values, str):
                normalized_aliases[_normalize_font_name(family)] = [values]
                continue
            if isinstance(values, list):
                normalized_aliases[_normalize_font_name(family)] = [value for value in values if isinstance(value, str)]
        default_settings["family_aliases"] = normalized_aliases

    return default_settings


def _active_role_profile() -> Dict[str, Tuple[str, ...]]:
    return _ROLE_PROFILE


def _configured_family_aliases(family: str) -> Tuple[str, ...]:
    settings = _load_font_settings()
    family_aliases = settings.get("family_aliases", {})
    if not isinstance(family_aliases, dict):
        return ()
    values = family_aliases.get(_normalize_font_name(family), ())
    if not isinstance(values, list):
        return ()
    return tuple(value for value in values if isinstance(value, str) and value.strip())


def _role_alias_targets(family: str) -> Tuple[str, ...]:
    normalized = _normalize_font_name(family)
    profile = _active_role_profile()

    if normalized in {"main", "cnepub", "booksming", "dk-songti"}:
        return profile["body-serif"]
    if normalized in {"mes", "sum", "cont", "title", "title1", "title2", "toc", "art", "zc", "ml", "booksheiti", "dk-heiti"}:
        return profile["toc-title"]
    if normalized in {"ctt1"}:
        return profile["toc-item-bold"]
    if normalized in {"ctt2"}:
        return profile["toc-item-light"]
    if normalized in {"ch1"}:
        return profile["heading-bold"]
    if normalized in {"ch2"}:
        return profile["heading-medium"]
    if normalized in {"ch3"}:
        return profile["heading-light"]
    if normalized in {"int", "bookskai", "dk-kaiti", "biaukai", "標楷體", "xinyalan"}:
        return profile["emphasis"]
    if normalized in {"note"}:
        return profile["note"]
    if normalized in {"emoji"}:
        return profile["emoji"]
    if normalized in {"sym", "zifu", "dk-symbol"}:
        return profile["symbol"]
    if normalized in {"num"}:
        return profile["number-serif"]
    if normalized in {"x-num"}:
        return profile["number-sans"]
    if normalized in {"serif-ja", "serif-jp", "serif-ja-v"}:
        return profile["japanese-serif"]
    if normalized in {"sans-serif-ja", "sans-serif-jp", "sans-serif-ja-v", "hiraginokaku", "jp"}:
        return profile["japanese-sans"]
    if normalized.startswith("illus"):
        return profile["illustration"]
    if re.fullmatch(r"zt\d+", normalized):
        return profile["heading-medium"]
    if normalized.startswith("message") or normalized in {"messagetff"}:
        return profile["body-sans"]

    return ()


def _is_builtin_or_generic_font(family: str) -> bool:
    normalized = _normalize_font_name(family)
    return normalized in KINDLE_BUILTIN_FONTS or normalized in _GENERIC_FONT_KEYWORDS


def _iter_system_font_paths() -> Iterable[Path]:
    seen: Set[str] = set()
    candidates = [
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts",
    ]

    for directory in candidates:
        if not directory.exists():
            continue
        for suffix in ("*.ttf", "*.otf", "*.ttc", "*.otc"):
            for path in directory.glob(suffix):
                key = str(path.resolve()).lower()
                if key in seen:
                    continue
                seen.add(key)
                yield path.resolve()


def _application_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _resource_roots() -> List[Path]:
    roots: List[Path] = []
    seen: Set[str] = set()

    def _push(path: Path) -> None:
        resolved = path.resolve()
        key = str(resolved).lower()
        if key in seen:
            return
        seen.add(key)
        roots.append(resolved)

    if getattr(sys, "frozen", False):
        _push(Path(sys.executable).resolve().parent)
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            _push(Path(meipass))
    else:
        _push(Path(__file__).resolve().parent.parent)

    return roots


def _font_roots() -> List[Path]:
    roots: List[Path] = []
    seen: Set[str] = set()

    def _push(path: Path) -> None:
        try:
            resolved = path.resolve()
        except OSError:
            return
        key = str(resolved).lower()
        if key in seen:
            return
        seen.add(key)
        roots.append(resolved)

    for value in font_directories():
        value = value.strip()
        if value:
            _push(Path(value))

    for root in _resource_roots():
        _push(root / "fonts")

    return roots


def _iter_bundled_font_paths() -> Iterable[Path]:
    seen: Set[str] = set()
    candidates: List[Path] = []
    for fonts_root in _font_roots():
        candidates.extend([fonts_root, fonts_root / "common", fonts_root / "user"])

    for directory in candidates:
        if not directory.exists():
            continue
        for suffix in ("*.ttf", "*.otf", "*.ttc", "*.otc", "*.woff", "*.woff2"):
            for path in directory.rglob(suffix):
                key = str(path.resolve()).lower()
                if key in seen:
                    continue
                seen.add(key)
                yield path.resolve()


def _detect_font_source(path: str) -> str:
    resolved = Path(path).resolve()
    for fonts_root in _font_roots():
        try:
            resolved.relative_to(fonts_root.resolve())
            return "bundled"
        except ValueError:
            continue
    return "system"


def _looks_like_font_path(value: str) -> bool:
    normalized = value.strip().replace("\\", "/")
    return normalized.lower().endswith((".ttf", ".otf", ".ttc", ".otc", ".woff", ".woff2")) or "/" in normalized


def _resolve_configured_font_path(value: str) -> Optional[Path]:
    candidate = Path(value)
    if candidate.is_absolute():
        return candidate.resolve() if candidate.exists() else None

    for fonts_root in _font_roots():
        resolved_root = fonts_root.resolve()
        relative_candidate = (resolved_root / candidate).resolve()
        try:
            relative_candidate.relative_to(resolved_root)
        except ValueError:
            continue
        if relative_candidate.exists():
            return relative_candidate
    return None


def _extract_name_values(font: TTFont, name_id: int) -> List[str]:
    try:
        name_table = font["name"]
    except Exception:
        return []

    values: List[str] = []
    seen: Set[str] = set()
    for record in name_table.names:
        if record.nameID != name_id:
            continue
        try:
            value = str(record.toUnicode()).strip()
        except Exception:
            continue
        if not value:
            continue
        normalized = _normalize_font_name(value)
        if normalized in seen:
            continue
        seen.add(normalized)
        values.append(value)
    return values


@font_cache
def _load_system_font_index() -> Dict[str, Tuple[SystemFontEntry, ...]]:
    index: Dict[str, List[SystemFontEntry]] = {}

    def _register_name(name: str, entry: SystemFontEntry) -> None:
        normalized = _normalize_font_name(name)
        if not normalized:
            return
        bucket = index.setdefault(normalized, [])
        if entry not in bucket:
            bucket.append(entry)

    for font_path in [*_iter_bundled_font_paths(), *_iter_system_font_paths()]:
        suffix = font_path.suffix.lower()
        try:
            if suffix in {".ttc", ".otc"}:
                collection = _run_fonttools_quietly(TTCollection, str(font_path))
                for font_number, font in enumerate(collection.fonts):
                    families = _extract_name_values(font, 1)
                    full_names = _extract_name_values(font, 4)
                    postscript_names = _extract_name_values(font, 6)
                    family_name = families[0] if families else (full_names[0] if full_names else font_path.stem)
                    full_name = full_names[0] if full_names else family_name
                    postscript_name = postscript_names[0] if postscript_names else full_name
                    entry = SystemFontEntry(
                        path=str(font_path),
                        family_name=family_name,
                        full_name=full_name,
                        postscript_name=postscript_name,
                        font_number=font_number,
                    )
                    for name in [family_name, full_name, postscript_name, *families, *full_names, *postscript_names]:
                        _register_name(name, entry)
            else:
                font = _run_fonttools_quietly(TTFont, str(font_path))
                families = _extract_name_values(font, 1)
                full_names = _extract_name_values(font, 4)
                postscript_names = _extract_name_values(font, 6)
                family_name = families[0] if families else (full_names[0] if full_names else font_path.stem)
                full_name = full_names[0] if full_names else family_name
                postscript_name = postscript_names[0] if postscript_names else full_name
                entry = SystemFontEntry(
                    path=str(font_path),
                    family_name=family_name,
                    full_name=full_name,
                    postscript_name=postscript_name,
                    font_number=None,
                )
                for name in [family_name, full_name, postscript_name, *families, *full_names, *postscript_names]:
                    _register_name(name, entry)
        except Exception:
            continue

    return {key: tuple(value) for key, value in index.items()}


def _system_entry_sort_key(entry: SystemFontEntry) -> Tuple[int, int, int, str]:
    suffix = Path(entry.path).suffix.lower()
    return (
        0 if entry.font_number is None else 1,
        0 if suffix == ".ttf" else 1,
        0 if suffix == ".otf" else 1,
        entry.path.lower(),
    )


def _candidate_font_names(family: str) -> List[str]:
    raw = family.strip().strip("\"'")
    if not raw:
        return []

    candidates: List[str] = []
    seen: Set[str] = set()

    def _push(value: str) -> None:
        normalized = _normalize_font_name(value)
        if not normalized or normalized in seen:
            return
        seen.add(normalized)
        candidates.append(value)

    for value in _configured_family_aliases(raw):
        if value.strip():
            _push(value.strip())

    for alias in _COMMON_FONT_ALIAS_TARGETS.get(_normalize_font_name(raw), ()):
        _push(alias)

    _push(raw)
    _push(raw.replace("_", " "))
    _push(raw.replace("-", " "))

    base_variants = list(candidates)
    for value in base_variants:
        stripped = _STYLE_SUFFIX_PATTERN.sub("", value).strip()
        if stripped:
            _push(stripped)

    for value in list(candidates):
        for alias in _COMMON_FONT_ALIAS_TARGETS.get(_normalize_font_name(value), ()):
            _push(alias)

    for alias in _role_alias_targets(raw):
        _push(alias)

    return candidates


def _resolve_system_font_entry(family: str) -> Optional[SystemFontEntry]:
    index = _load_system_font_index()

    for candidate in _candidate_font_names(family):
        if _looks_like_font_path(candidate):
            continue
        entries = index.get(_normalize_font_name(candidate))
        if entries:
            return sorted(entries, key=_system_entry_sort_key)[0]

    for candidate in _candidate_font_names(family):
        if _looks_like_font_path(candidate):
            continue
        normalized = _normalize_font_name(candidate)
        if not normalized:
            continue
        fuzzy_matches: List[SystemFontEntry] = []
        for name, entries in index.items():
            if normalized in name or name in normalized:
                fuzzy_matches.extend(entries)
        if fuzzy_matches:
            unique_matches = sorted(set(fuzzy_matches), key=_system_entry_sort_key)
            return unique_matches[0]

    return None


def resolve_missing_font_plan(
    missing_families: Set[str],
) -> ResolvedFontPlan:
    imported: Dict[str, ImportedFontSpec] = {}
    builtin_fallbacks: Dict[str, Tuple[str, ...]] = {}
    unresolved: Set[str] = set()

    for family in sorted(missing_families):
        explicit_aliases = list(_configured_family_aliases(family))
        builtin_candidates: List[str] = []
        seen_builtin: Set[str] = set()

        def _add_builtin_candidate(value: str) -> None:
            normalized = _normalize_font_name(value)
            if normalized in seen_builtin:
                return
            seen_builtin.add(normalized)
            builtin_candidates.append(value)

        if explicit_aliases:
            explicit_resolved = False
            for alias in explicit_aliases:
                if _looks_like_font_path(alias):
                    font_path = _resolve_configured_font_path(alias)
                    if font_path is None:
                        continue
                    imported[family] = ImportedFontSpec(path=str(font_path), source=_detect_font_source(str(font_path)))
                    explicit_resolved = True
                    break

                normalized = _normalize_font_name(alias)
                if normalized in KINDLE_BUILTIN_FONTS or normalized in _GENERIC_FONT_KEYWORDS:
                    _add_builtin_candidate(alias)
                    continue

                entry = _resolve_system_font_entry(alias)
                if entry is None:
                    continue
                imported[family] = ImportedFontSpec(
                    path=entry.path,
                    font_number=entry.font_number,
                    source=_detect_font_source(entry.path),
                )
                explicit_resolved = True
                break

            if explicit_resolved:
                continue
            if builtin_candidates:
                builtin_fallbacks[family] = tuple(builtin_candidates)
                continue

        for candidate in _candidate_font_names(family):
            normalized = _normalize_font_name(candidate)
            if normalized in KINDLE_BUILTIN_FONTS or normalized in _GENERIC_FONT_KEYWORDS:
                _add_builtin_candidate(candidate)
        if builtin_candidates:
            builtin_fallbacks[family] = tuple(dict.fromkeys(builtin_candidates))
            continue

        resolved = False
        for candidate in _candidate_font_names(family):
            normalized = _normalize_font_name(candidate)
            if normalized in KINDLE_BUILTIN_FONTS or normalized in _GENERIC_FONT_KEYWORDS:
                _add_builtin_candidate(candidate)
                continue

            entry = _resolve_system_font_entry(candidate)
            if entry is None:
                continue
            imported[family] = ImportedFontSpec(
                path=entry.path,
                font_number=entry.font_number,
                source=_detect_font_source(entry.path),
            )
            resolved = True
            break

        if resolved:
            continue
        if builtin_candidates:
            builtin_fallbacks[family] = tuple(dict.fromkeys(builtin_candidates))
            continue
        unresolved.add(family)

    return ResolvedFontPlan(imported=imported, builtin_fallbacks=builtin_fallbacks, unresolved=unresolved)


def resolve_missing_font_specs(
    missing_families: Set[str],
) -> Tuple[Dict[str, ImportedFontSpec], Set[str]]:
    plan = resolve_missing_font_plan(missing_families)
    return plan.imported, plan.unresolved


def _coerce_imported_font_spec(value: Union[str, ImportedFontSpec]) -> ImportedFontSpec:
    if isinstance(value, ImportedFontSpec):
        return value
    return ImportedFontSpec(path=str(value))
