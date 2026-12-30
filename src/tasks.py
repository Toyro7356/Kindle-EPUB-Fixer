"""Shared, synchronous repair and conversion tasks."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import tempfile
from typing import Callable, Literal

from .core import DirectionMode, process_epub, resolve_output_path
from .font_handler import ImportedFontSpec
from .novel_build import NovelBuildOptions, iter_novel_epubs
from .novel_source import NovelBook, NovelSource
from .task_context import TaskConfig, task_scope


@dataclass(frozen=True)
class RepairRequest:
    input: str
    output: str | None = None
    imported_fonts: dict[str, str | ImportedFontSpec] | None = None
    strict_package: bool = True
    direction_mode: DirectionMode = "auto"


@dataclass(frozen=True)
class ConversionRequest:
    source: NovelSource
    options: NovelBuildOptions


@dataclass(frozen=True)
class Progress:
    phase: Literal["start", "log", "output", "finish"]
    message: str


@dataclass
class TaskResult:
    status: Literal["success", "partial", "failed", "cancelled"] = "failed"
    outputs: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    missing_chapters: list[str] = field(default_factory=list)
    skipped_chapters: list[str] = field(default_factory=list)
    recognition: list[str] = field(default_factory=list)


class TaskCancelled(BaseException):
    """Cooperative cancellation must pass through request retry handlers."""


def run_task(
    request: RepairRequest | ConversionRequest,
    *,
    progress: Callable[[Progress], None] = lambda event: None,
    stopped: Callable[[], bool] = lambda: False,
    config: TaskConfig = TaskConfig(),
) -> TaskResult:
    with task_scope(config):
        return _execute(request, progress, stopped)


def _execute(request, progress, stopped):
    result = TaskResult()

    def check():
        if stopped():
            raise TaskCancelled()

    def log(message):
        if message.startswith("[Warning]"):
            result.warnings.append(message)
        if message.startswith("[识别] "):
            result.recognition.append(message.removeprefix("[识别] "))
        progress(Progress("log", message))

    def validated(issues):
        for issue in issues:
            target = result.warnings if getattr(issue, "severity", "error") == "warning" else result.errors
            target.append(str(issue))

    def record_book(book: NovelBook):
        check()
        result.missing_chapters.extend(book.missing_chapters)
        result.skipped_chapters.extend(book.skipped_chapters)

    def completed(output):
        result.outputs.append(output)
        progress(Progress("output", output))
        check()

    try:
        check()
        progress(Progress("start", "repair" if isinstance(request, RepairRequest) else "convert"))
        if isinstance(request, RepairRequest):
            target = Path(resolve_output_path(request.input, request.output))
            if target.resolve() == Path(request.input).resolve():
                raise ValueError("请选择与输入文件不同的输出位置")
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=target.parent) as work:
                staged = Path(work) / "output.epub"
                process_epub(request.input, str(staged), log, request.imported_fonts,
                             direction_mode=request.direction_mode,
                             strict_package=request.strict_package, check_active=check, on_validation=validated)
                check()
                staged.replace(target)
            completed(str(target))
        elif isinstance(request, ConversionRequest):
            for path in iter_novel_epubs(request.source, request.options, log, on_book=record_book,
                                         on_validation=validated, check_active=check):
                completed(path)
        else:
            raise TypeError("Unsupported task request")
    except TaskCancelled:
        result.status = "cancelled"
    except Exception as error:
        result.errors.append(str(error) or type(error).__name__)
    if result.status != "cancelled":
        if result.outputs:
            result.status = "partial" if result.errors or result.missing_chapters else "success"
        elif not result.errors:
            result.errors.append("没有可输出的书籍")
    progress(Progress("finish", result.status))
    return result
