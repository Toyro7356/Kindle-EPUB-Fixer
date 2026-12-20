import re
import shutil
from pathlib import Path
from typing import Optional
from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTCollection, TTFont
from .utils import LogCallback
from .font_matching import (
    _run_fonttools_quietly,
    ImportedFontSpec,
    _normalize_font_name,
    _extract_name_values,
    _candidate_font_names,
)


def _safe_font_filename(value: str) -> str:
    sanitized = re.sub(r"[^\w\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af-]+", "_", value, flags=re.UNICODE)
    sanitized = sanitized.strip("._")
    return sanitized or "imported-font"


def _unique_path_with_suffix(path: Path, suffix: str) -> Path:
    candidate = path.with_suffix(suffix)
    if not candidate.exists() or candidate == path:
        return candidate

    counter = 2
    while True:
        numbered = path.with_name(f"{path.stem}_{counter}{suffix}")
        if not numbered.exists():
            return numbered
        counter += 1


def _pick_collection_font(collection: TTCollection, family: str, preferred_index: Optional[int]) -> TTFont:
    if preferred_index is not None and 0 <= preferred_index < len(collection.fonts):
        return collection.fonts[preferred_index]

    candidates = {_normalize_font_name(name) for name in _candidate_font_names(family)}
    for font in collection.fonts:
        names = {
            _normalize_font_name(name)
            for name in (
                _extract_name_values(font, 1)
                + _extract_name_values(font, 4)
                + _extract_name_values(font, 6)
            )
        }
        if candidates & names:
            return font

    return collection.fonts[0]


def _save_sfnt(font: TTFont, destination: Path) -> Path:
    if "glyf" in font:
        suffix = ".ttf"
    elif "CFF " in font or "CFF2" in font:
        suffix = ".otf"
    else:
        raise ValueError("Unsupported font outlines")
    target = _unique_path_with_suffix(destination, suffix)
    font.flavor = None
    with target.open("xb") as output:
        try:
            _run_fonttools_quietly(font.save, output)
        except Exception:
            output.close()
            target.unlink(missing_ok=True)
            raise
    return target


def _materialize_imported_font(
    spec: ImportedFontSpec,
    family: str,
    fonts_dir: Path,
) -> Path:
    source_path = Path(spec.path)
    if not source_path.exists():
        raise FileNotFoundError(str(source_path))

    suffix = source_path.suffix.lower()
    target_stem = _safe_font_filename(family)
    target_path = fonts_dir / f"{target_stem}{suffix if suffix not in {'.ttc', '.otc', '.woff', '.woff2'} else '.ttf'}"

    counter = 1
    while target_path.exists():
        target_path = fonts_dir / f"{target_stem}_{counter}{target_path.suffix}"
        counter += 1

    if suffix in {".ttc", ".otc"}:
        with _run_fonttools_quietly(TTCollection, str(source_path)) as collection:
            return _save_sfnt(_pick_collection_font(collection, family, spec.font_number), target_path)

    if suffix in {".woff", ".woff2"}:
        with _run_fonttools_quietly(TTFont, str(source_path)) as font:
            return _save_sfnt(font, target_path)

    shutil.copy2(str(source_path), str(target_path))
    return target_path


def _subset_font(font_path: Path, text: str, log: LogCallback) -> None:
    if font_path.exists() and font_path.stat().st_size > 50 * 1024 and text:
        try:
            font = _run_fonttools_quietly(TTFont, str(font_path))
            options = Options()
            options.hinting = False
            options.desubroutinize = True
            subsetter = Subsetter(options=options)
            subsetter.populate(text=text)
            _run_fonttools_quietly(subsetter.subset, font)
            tmp_path = font_path.with_suffix(".subset" + font_path.suffix)
            _run_fonttools_quietly(font.save, str(tmp_path))
            tmp_path.replace(font_path)
            log(f"字体子集化: {font_path.name}")
        except Exception as exc:
            log(f"[Warning] 字体子集化失败 {font_path.name}: {exc}")
