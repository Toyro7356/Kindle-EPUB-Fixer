"""Run sequential local jobs in a browser worker."""

import json
from binascii import crc32
from dataclasses import asdict
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo

from src.epub_io import MAX_BOOK_BYTES, MAX_ENTRIES, MAX_ENTRY_BYTES, resource_compression
from src.local_book import local_book
from src.novel_epub import EpubConversionOptions, KindleNovelEpubConverter
from src.task_context import task_scope
from src.tasks import RepairRequest, TaskConfig, TaskResult, run_task


def preflight(path):
    with ZipFile(path) as archive:
        entries = archive.infolist()
        if (len(entries) > min(MAX_ENTRIES, 4096)
                or sum(len(item.filename.encode("utf-8")) for item in entries) > 4 * 1024**2
                or any(item.file_size > min(MAX_ENTRY_BYTES, 48 * 1024**2) for item in entries)
                or sum(item.file_size for item in entries) > min(MAX_BOOK_BYTES, 128 * 1024**2)):
            raise ValueError("压缩包条目过多或解压后过大，请改用客户端。")


def _entry_name(raw):
    path = raw.replace("\\", "/")
    parts = path.split("/")
    if path.startswith("/") or ".." in parts or ":" in path or "\0" in path or len(parts) > 65:
        raise ValueError("EPUB 压缩包内的路径无效。")
    return "/".join(part for part in parts if part not in ("", "."))


def repair_container(path, output):
    """Copy entry payloads verbatim. The regular repair passes can rewrite book resources."""
    preflight(path)
    seen = {"mimetype"}
    duplicates = 0
    remaining = min(MAX_BOOK_BYTES, 128 * 1024**2)
    with ZipFile(path) as source, ZipFile(output, "w") as target:
        target.writestr("mimetype", b"application/epub+zip", compress_type=ZIP_STORED)
        for entry in source.infolist():
            name = _entry_name(entry.orig_filename)
            if (not name or entry.is_dir() or name == "mimetype" or name.startswith("__MACOSX/")
                    or name.rsplit("/", 1)[-1] == ".DS_Store"):
                continue
            if name in seen:
                duplicates += 1
                continue
            if entry.flag_bits & 1:
                raise ValueError("无法处理加密的 ZIP 条目。")
            seen.add(name)
            limit = min(MAX_ENTRY_BYTES, 48 * 1024**2)
            info = ZipInfo(name)
            info.compress_type = resource_compression(Path(name))
            with source.open(entry) as reader, target.open(info, "w") as writer:
                while chunk := reader.read(128 * 1024):
                    remaining -= len(chunk)
                    limit -= len(chunk)
                    if min(limit, remaining) < 0:
                        raise ValueError("解压后内容过大，请改用客户端。")
                    writer.write(chunk)

    with ZipFile(output) as book:
        if "META-INF/container.xml" not in seen:
            raise ValueError("缺少 META-INF/container.xml，无法定位书籍清单。")
        container = ET.fromstring(book.read("META-INF/container.xml"))
        packages = [node.get("full-path") for node in container.findall(".//{*}rootfile")]
        if not packages or not all(name in seen for name in packages):
            raise ValueError("无法找到容器指定的 OPF 书籍清单。")
        for name in packages:
            if ET.fromstring(book.read(name)).tag.rsplit("}", 1)[-1] != "package":
                raise ValueError("OPF 书籍清单格式无效。")
    return [f"已忽略 {duplicates} 个重复条目，保留首次出现的内容。"] if duplicates else []


def output_crc():
    checksum = 0
    with open("/book/output.epub", "rb") as book:
        while chunk := book.read(128 * 1024):
            checksum = crc32(chunk, checksum)
    return checksum


def repair(notify, container_only=False):
    def progress(event):
        if event.phase == "output":
            notify("校验结束，正在准备下载")
        elif event.phase == "log" and event.message.startswith("Detected book type"):
            notify("正在修复版式、资源与字体")

    path = Path("/input/input.epub")
    output = "/book/output.epub"
    try:
        if container_only:
            notify("正在整理 EPUB 容器并核对清单")
            warnings = repair_container(path, output)
            result = TaskResult(status="success", outputs=[output], warnings=warnings)
            return json.dumps(asdict(result), ensure_ascii=False)
        preflight(path)
    except BadZipFile:
        return json.dumps(asdict(TaskResult(errors=["无法打开 EPUB 压缩包，请检查文件是否损坏或下载不完整。"])))
    except ET.ParseError:
        return json.dumps(asdict(TaskResult(errors=["容器或 OPF 书籍清单的 XML 格式无效。"])))
    except (ValueError, NotImplementedError) as error:
        return json.dumps(asdict(TaskResult(errors=[str(error)])))
    result = run_task(
        RepairRequest(str(path), output),
        config=TaskConfig(work_dir="/book", font_dirs=()),
        progress=progress,
    )
    return json.dumps(asdict(result), ensure_ascii=False)


def compose(payload, notify):
    options = json.loads(payload)
    result = TaskResult()
    filename = ""

    def validated(issues):
        for issue in issues:
            target = result.warnings if getattr(issue, "severity", "error") == "warning" else result.errors
            target.append(str(issue))

    try:
        notify("正在整理本地章节和图片")
        images = {name: Path(f"/input/{index}").read_bytes() for index, name in enumerate(options["images"])}
        cover = Path("/input/cover").read_bytes() if options["cover"] else None
        book = local_book(options["title"], options["author"], options["text"], cover, images,
                          volume_syntax=options.get("volumeSyntax", False), volume_label=options.get("volumeLabel", ""))
        if options.get("fonts"):
            from webpage import apply_fonts
            book = apply_fonts(book, options["fonts"])
        notify("正在生成目录并校验 EPUB")
        with task_scope(TaskConfig(work_dir="/book", font_dirs=())):
            writer = KindleNovelEpubConverter(on_validation=validated)
            filename = writer.resolve_output_path(book, EpubConversionOptions(output_dir="/book")).name
            output = writer.convert(book, EpubConversionOptions(output_path="/book/output.epub"))
        result.outputs.append(output)
        result.status = "partial" if result.errors else "success"
    except (ValueError, OSError) as error:
        result.errors.append(str(error))
    return json.dumps({**asdict(result), "filename": filename}, ensure_ascii=False)
