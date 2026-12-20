"""Adapter for one local job in a disposable browser worker."""

import json
from dataclasses import asdict
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from src.epub_io import MAX_BOOK_BYTES, MAX_ENTRIES, MAX_ENTRY_BYTES
from src.local_book import local_book
from src.novel_epub import EpubConversionOptions, KindleNovelEpubConverter
from src.task_context import task_scope
from src.tasks import RepairRequest, TaskConfig, TaskResult, run_task


def preflight(path):
    with ZipFile(path) as archive:
        entries = archive.infolist()
        if (len(entries) > min(MAX_ENTRIES, 4096)
                or any(item.file_size > min(MAX_ENTRY_BYTES, 48 * 1024**2) for item in entries)
                or sum(item.file_size for item in entries) > min(MAX_BOOK_BYTES, 128 * 1024**2)):
            raise ValueError("压缩包条目过多或解压后过大，请改用客户端。")


def repair(notify):
    def progress(event):
        if event.phase == "output":
            notify("校验结束，正在准备下载")
        elif event.phase == "log" and event.message.startswith("Detected book type"):
            notify("正在修复版式、资源与字体")

    path = Path("/input/input.epub")
    try:
        preflight(path)
    except (ValueError, BadZipFile) as error:
        return json.dumps({"status": "failed", "outputs": [], "warnings": [], "errors": [str(error)]})
    result = run_task(
        RepairRequest(str(path), "/book/output.epub"),
        config=TaskConfig(work_dir="/book", font_dirs=()),
        progress=progress,
    )
    return json.dumps(asdict(result), ensure_ascii=False)


def compose(payload, notify):
    options = json.loads(payload)
    result = TaskResult()

    def validated(issues):
        for issue in issues:
            target = result.warnings if getattr(issue, "severity", "error") == "warning" else result.errors
            target.append(str(issue))

    try:
        notify("正在整理本地章节和图片")
        images = {name: Path(f"/input/{index}").read_bytes() for index, name in enumerate(options["images"])}
        cover = Path("/input/cover").read_bytes() if options["cover"] else None
        book = local_book(options["title"], options["author"], options["text"], cover, images)
        notify("正在生成目录并校验 EPUB")
        with task_scope(TaskConfig(work_dir="/book", font_dirs=())):
            writer = KindleNovelEpubConverter(on_validation=validated)
            output = writer.convert(book, EpubConversionOptions(output_path="/book/output.epub"))
        result.outputs.append(output)
        result.status = "partial" if result.errors else "success"
    except (ValueError, OSError) as error:
        result.errors.append(str(error))
    return json.dumps(asdict(result), ensure_ascii=False)
