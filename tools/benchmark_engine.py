"""Offline repair, conversion and startup benchmarks. Run from the repository root."""

import argparse
from contextlib import ExitStack
import ctypes
import io
import json
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
CASES = ("novel", "long-fonts", "comic", "web-100", "web-500", "web-1000", "illustrated")


def peak_rss():
    if sys.platform == "win32":
        values = (ctypes.c_size_t * 10)()
        values[0] = ctypes.sizeof(values)
        handle = ctypes.c_void_p(-1)
        if not ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(values), ctypes.sizeof(values)):
            raise ctypes.WinError()
        return values[1]
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)


def jpeg_samples(count):
    from PIL import Image
    generator = random.Random(20261219)
    for index in range(count):
        output = io.BytesIO()
        Image.frombytes("RGB", (1024, 1024), generator.randbytes(3 * 1024**2)).save(output, "JPEG", quality=90)
        yield output.getvalue()


def generated_book(case):
    from src.novel_source import NovelAsset, NovelBook, NovelChapter
    assets, chapters, rules = [], [], []
    if case == "long-fonts":
        from fontTools import subset
        from fontTools.ttLib import TTFont
        with TTFont(ROOT / "fonts/common/ZhuqueFangsong-Regular.ttf") as font:
            subsetter = subset.Subsetter()
            subsetter.populate(text="中文章节离线测试" + "".join(chr(0x4E00 + index) for index in range(1800)))
            subsetter.subset(font)
            buffer = io.BytesIO()
            font.save(buffer)
        for index in range(3):
            name = f"Sample{index}"
            assets.append(NovelAsset(name, name + ".ttf", buffer.getvalue(), "font/ttf", kind="font"))
            rules.append(f'@font-face {{font-family: {name}; src: url("asset:{name}");}}')
    if case in ("illustrated", "comic"):
        for index, data in enumerate(jpeg_samples(40 if case == "illustrated" else 8)):
            name = f"art{index}"
            assets.append(NovelAsset(name, name + ".jpg", data, "image/jpeg"))
            chapters.append(NovelChapter(name, f'<p><img src="asset:{name}" alt=""/></p>'))
    else:
        for index in range(120 if rules else 24):
            style = f' style="font-family: Sample{index % 3}"' if rules else ""
            chapters.append(NovelChapter(f"章节{index}", f'<p{style}>' + "中文章节离线测试" * 400 + "</p>", head_css=tuple(rules)))
    return NovelBook("离线样本", "测试", "", chapters=chapters, assets=assets,
                     cover=assets[0] if case == "illustrated" else None, identifier="urn:offline:" + case)


def stage_timer(stack, owner, name, stages):
    original = getattr(owner, name)

    def measured(*args, **kwargs):
        start = time.perf_counter()
        try:
            return original(*args, **kwargs)
        finally:
            stages[name] = stages.get(name, 0) + time.perf_counter() - start

    stack.enter_context(patch.object(owner, name, measured))


def count_operations(stack):
    from collections import Counter
    from fontTools.ttLib import TTFont
    from lxml import etree
    from src import core, font_handler, font_scan, epub_validator

    counts = Counter()

    def measure(owner, name, label):
        original = getattr(owner, name)

        def counted(*args, **kwargs):
            key = label
            if name == "parse":
                key = Path(str(args[0])).suffix.lower() + "_parse"
            counts[key] += 1
            return original(*args, **kwargs)

        stack.enter_context(patch.object(owner, name, counted))

    for owner in (core, font_handler, font_scan):
        if hasattr(owner, "find_opf"):
            measure(owner, "find_opf", "find_opf")
    measure(font_handler, "scan_fonts", "font_scan")
    measure(font_handler, "_collect_text_characters", "characters")
    measure(epub_validator, "_zip_path_exists", "zip_lookup")
    measure(etree, "parse", "xml")
    measure(TTFont, "save", "font_save")
    measure(ZipFile, "namelist", "zip_namelist")
    return counts


def run_case(case, folder, local=None):
    from src import core, novel_epub
    from src.epub_validator import validate_epub
    from src.novel_epub import EpubConversionOptions, KindleNovelEpubConverter
    from src.novel_source import NovelReadOptions
    from src.sources.esjzone import EsjzoneClient, EsjzoneSource

    stages = {}
    output = folder / "output.epub"
    source = local or folder / "source.epub"
    converter = KindleNovelEpubConverter(lambda message: None)
    options = EpubConversionOptions(output_path=str(output))
    mode = "repair"
    if case.startswith("web-"):
        mode = "web"
        count = int(case.split("-")[1])
        links = "".join(f'<a href="/forum/1/{number}.html">章节{number}</a>' for number in range(count))
        catalog = f'<div id="chapterList">{links}</div>'.encode()
        page = ('<div class="forum-content"><p>' + "中文章节离线测试" * 400 + "</p></div>").encode()
        client = EsjzoneClient()
        client.get_bytes = lambda url, **kwargs: catalog if "/detail/" in url else page
        reader = EsjzoneSource(client, lambda message: None)
        inputs = {"chapters": count, "characters_per_chapter": 3200, "bytes": len(catalog) + len(page) * count}
    elif case == "illustrated":
        mode = "convert"
        book = generated_book(case)
        inputs = {"chapters": len(book.chapters), "images": len(book.assets), "bytes": sum(len(asset.data) for asset in book.assets)}
    else:
        if local is None:
            converter.convert(generated_book(case), EpubConversionOptions(output_path=str(source)))
        with ZipFile(source) as archive:
            suffixes = [Path(name).suffix.lower() for name in archive.namelist()]
            inputs = {"bytes": source.stat().st_size, "xhtml": suffixes.count(".xhtml"),
                      "fonts": sum(ext in {".ttf", ".otf", ".woff", ".woff2"} for ext in suffixes),
                      "images": sum(ext in {".jpg", ".jpeg", ".gif", ".png", ".webp"} for ext in suffixes)}
    with ExitStack() as stack:
        operations = count_operations(stack)
        for name in ("unpack_epub", "_apply_safe_repairs", "_apply_font_repairs", "_apply_reflow_repairs",
                     "_apply_novel_compat_repairs", "repack_epub", "validate_epub"):
            stage_timer(stack, core, name, stages)
        stage_timer(stack, novel_epub, "validate_epub", stages)
        for name in ("_write_epub_tree", "_zip_epub"):
            stage_timer(stack, converter, name, stages)
        start = time.perf_counter()
        if mode == "repair":
            core.process_epub(str(source), str(output), lambda message: None, strict_package=True)
        else:
            if mode == "web":
                book = reader.read("https://www.esjzone.cc/detail/1.html", NovelReadOptions())
                stages["read"] = time.perf_counter() - start
                if len(book.chapters) != count:
                    raise RuntimeError("Unexpected offline chapter count")
            converter.convert(book, options)
        duration = time.perf_counter() - start
    peak = peak_rss()
    issues = validate_epub(str(output))
    return {"input": inputs, "operations": dict(operations), "seconds": duration, "stages_seconds": stages, "peak_process_rss_bytes": peak,
            "output_bytes": output.stat().st_size, "errors": sum(issue.severity == "error" for issue in issues),
            "warnings": sum(issue.severity == "warning" for issue in issues)}


def run_round(case, local=None):
    start = time.perf_counter()
    args = [sys.executable, str(Path(__file__).resolve()), "--worker", case]
    result = subprocess.run(args, cwd=ROOT, input=str(local or ""), text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(f"Failed offline case {case}" if local else result.stderr[-1200:])
    row = json.loads(result.stdout)
    row["whole_process_seconds"] = time.perf_counter() - start
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, action="append")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--samples", type=Path)
    parser.add_argument("--report", type=Path, default=ROOT / "build/benchmark.json")
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        local = sys.stdin.read()
        with tempfile.TemporaryDirectory() as work:
            print(json.dumps(run_case(args.worker, Path(work), Path(local) if local else None)))
        return
    if args.rounds < 1:
        parser.error("rounds must be positive")
    cases = {case: None for case in (args.case or CASES)}
    if args.samples:
        from tools.audit_samples import collect_epubs
        for index, sample in enumerate(collect_epubs(args.samples.resolve()), 1):
            cases[f"local-{index}"] = sample
    versions = []
    for _ in range(5):
        start = time.perf_counter()
        subprocess.run([sys.executable, "main_backend.py", "--version"], cwd=ROOT, capture_output=True, check=True)
        versions.append(time.perf_counter() - start)
    from importlib.metadata import version
    report = {"commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
              "dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT)),
              "python": platform.python_version(), "platform": platform.platform(), "cpu": platform.processor(),
              "dependencies": {name: version(name) for name in ("Pillow", "fonttools", "lxml", "brotli")},
              "startup_seconds": versions, "startup_median": statistics.median(versions), "cases": {}}
    for case, local in cases.items():
        rounds = [run_round(case, local) for _ in range(args.rounds)]
        median = statistics.median(row["seconds"] for row in rounds)
        report["cases"][case] = {"median_seconds": median, "rounds": rounds}
        print(f"{case}: {median:.3f}s", flush=True)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    if any(row["errors"] for case in report["cases"].values() for row in case["rounds"]):
        raise SystemExit("Validation errors in benchmark output")


if __name__ == "__main__":
    main()
