"""Machine-readable backend used by the native WinUI frontend."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from . import __version__, source_service
from .tasks import RepairRequest, TaskCancelled, TaskResult, run_task
from .novel_source import NovelReadOptions
from .source_registry import create_novel_source
from .sources.lightnovel import LightNovelSource
from .novel_catalog import NovelCatalog
from .sources.transport import NetworkPolicy


def _emit(event: str, **payload: Any) -> None:
    print(json.dumps({"event": event, **payload}, ensure_ascii=True), flush=True)


def _parse_chapter_range(value: str | None) -> tuple[int | None, int | None]:
    if not value:
        return None, None
    text = value.strip()
    if not text:
        return None, None
    match = re.match(r"^(\d+)\s*(?:-|~|～|—|–|至|到)\s*(\d+)\s*(?:话|話|章|章节|章節)?$", text)
    if not match:
        raise ValueError("Chapter range must look like 1-10")
    start = int(match.group(1))
    end = int(match.group(2))
    if start <= 0 or end < start:
        raise ValueError("Chapter range must be positive and ascending")
    return start, end


def _read_optional_text(path: str | None) -> str:
    if not path:
        return ""
    return Path(path).read_text(encoding="utf-8-sig")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Kindle EPUB Fixer backend")
    parser.add_argument("--input", help="Input EPUB path")
    parser.add_argument("--direction-mode", choices=("auto", "preserve", "horizontal"), default="auto",
                        help="Novel writing direction: detect, preserve, or prefer compatible horizontal text")
    parser.add_argument("--output", help="Output EPUB path or output directory")
    parser.add_argument("--output-dir", help="Output directory")
    parser.add_argument("--version", action="store_true", help="Print backend version event")
    parser.add_argument("--novel-source", help="Website novel source id: esjzone, masiro or lightnovel")
    parser.add_argument("--allow-fake-ip", action="store_true",
                        help="Allow sources and external assets to resolve to any IP, including local addresses (Mihomo Fake IP)")
    parser.add_argument("--novel-url", help="Book detail URL to fetch and convert with --novel-source")
    parser.add_argument("--novel-title", default="", help="Use this book title instead of the automatic title")
    parser.add_argument("--novel-preview-title", action="store_true", help="Read the suggested book title without exporting")
    parser.add_argument("--novel-list-volumes", action="store_true", help="Preview the source book, chapters and volumes")
    parser.add_argument("--lightnovel-check-session", action="store_true", help="Check whether LightNovel.fun accepts the supplied Cookie")
    parser.add_argument("--lightnovel-preview", action="store_true", help="Quote the selected LightNovel.fun chapters")
    parser.add_argument("--lightnovel-resource", action="append", default=[], help="Selected EPUB resource post ID")
    parser.add_argument("--lightnovel-unlock-resources", action="store_true", help="Unlock quoted EPUB resource posts")
    parser.add_argument("--novel-volume", action="append", default=[], help="Source volume ID to include (repeatable)")
    parser.add_argument("--novel-volume-title", action="append", default=[], metavar="ID=LABEL",
                        help="Override a selected volume label (repeatable)")
    parser.add_argument("--novel-split-volumes", action="store_true", help="Export one EPUB per selected volume")
    parser.add_argument("--lightnovel-front-matter", action="append", default=[], metavar="VOLUME=on|off",
                        help="Override automatic first-chapter front matter detection (repeatable)")
    parser.add_argument("--novel-search", help="Search a website novel source by keyword")
    parser.add_argument("--novel-page", type=int, default=1, help="Website novel source search page")
    parser.add_argument("--novel-cookie", help="Raw Cookie header value for the website novel source")
    parser.add_argument("--novel-cookie-file", help="Path to a text file containing the website novel source Cookie header")
    parser.add_argument("--novel-user-agent", help="Browser User-Agent paired with the website login Cookie")
    parser.add_argument("--novel-approved-chapters", type=int)
    parser.add_argument("--novel-auto-purchase", action="store_true", help="Allow supported sources to purchase selected chapters")
    parser.add_argument("--novel-max-purchase-cost", type=int, help="Hard coin budget for automatic chapter purchases")
    parser.add_argument("--esjzone-url", help="ESJZone book detail URL to fetch and convert")
    parser.add_argument("--esjzone-search", help="Search ESJZone by keyword and print result events")
    parser.add_argument("--esjzone-page", type=int, default=1, help="ESJZone search page")
    parser.add_argument("--esjzone-cookie", help="Raw ESJZone Cookie header value")
    parser.add_argument("--esjzone-cookie-file", help="Path to a text file containing ESJZone Cookie header value")
    parser.add_argument("--masiro-url", help="Masiro novel detail URL to fetch and convert")
    parser.add_argument("--masiro-cookie", help="Raw Masiro Cookie header value")
    parser.add_argument("--masiro-cookie-file", help="Path to a text file containing Masiro Cookie header value")
    parser.add_argument("--masiro-user-agent", help="Browser User-Agent paired with the Masiro login Cookie")
    parser.add_argument("--masiro-preview", action="store_true", help="Preview selected Masiro chapter purchase cost without buying")
    parser.add_argument("--masiro-auto-purchase", action="store_true", help="Automatically purchase selected Masiro chapters")
    parser.add_argument("--masiro-max-purchase-cost", type=int, help="Hard coin budget for automatic Masiro purchases")
    parser.add_argument("--max-chapters", type=int, help="Limit chapter count for web-novel conversion")
    parser.add_argument("--chapter-range", help="Fetch an inclusive 1-based chapter range, for example 1-10")
    parser.add_argument("--chapter-start", type=int, help="Fetch chapters starting at this 1-based index")
    parser.add_argument("--chapter-end", type=int, help="Fetch chapters through this 1-based index")
    parser.add_argument("--chapter-workers", type=int, default=4, help="Normal website novel chapter worker count")
    parser.add_argument("--slow-chapter-workers", type=int, default=2, help="Slow website novel chapter worker count")
    parser.add_argument("--chapter-timeout", type=float, default=12.0, help="Normal chapter fetch timeout in seconds")
    parser.add_argument("--slow-chapter-timeout", type=float, default=60.0, help="Slow queue chapter fetch timeout in seconds")
    parser.add_argument("--chapter-retries", type=int, default=2, help="Retries before skipping a failed chapter")
    return parser.parse_args()


def _cancel_requested():
    cancel_file = os.environ.get("KINDLE_EPUB_FIXER_CANCEL_FILE")
    return bool(cancel_file and Path(cancel_file).exists())


def _check_active():
    if _cancel_requested():
        raise TaskCancelled()


def _run_request(request) -> None:
    def progress(event):
        if event.phase == "log":
            _emit("log", message=event.message)

    _report(run_task(request, progress=progress, stopped=_cancel_requested))


def _report(result: TaskResult) -> None:
    data = asdict(result)
    data["output"] = result.outputs[0] if result.outputs else ""
    if result.status in ("success", "partial"):
        label = "部分完成" if result.status == "partial" else "完成"
        _emit("progress", status=label, progress=100, output=data["output"])
        _emit("done", **data)
        if result.status == "partial":
            raise SystemExit(3)
    else:
        message = result.errors[0] if result.errors else "已取消"
        _emit("error", message=message, **data)
        raise SystemExit(130 if result.status == "cancelled" else 1)


def main() -> None:
    try:
        _dispatch()
    except (KeyboardInterrupt, TaskCancelled):
        _report(TaskResult(status="cancelled"))


def _dispatch() -> None:
    args = _parse_args()
    if args.version:
        _emit("version", version=__version__)
        return

    _check_active()
    network = NetworkPolicy(
        allow_all_addresses=args.allow_fake_ip,
        check_active=_check_active,
        blocked_address_hint="已拦截非公网地址。若使用 Mihomo 等代理，请在「设置 → 网络」中开启「兼容 Fake IP」后重试。",
    )

    if args.lightnovel_check_session:
        try:
            source = create_novel_source(
                "lightnovel",
                network=network,
                cookie=args.novel_cookie or _read_optional_text(args.novel_cookie_file),
                user_agent=args.novel_user_agent or "",
            )
            _emit("session", logged_in=source.client.verify_session())
            return
        except Exception as exc:
            _emit("error", message=str(exc))
            sys.exit(1)

    if args.novel_search:
        try:
            if not args.novel_source:
                raise ValueError("Missing required argument: --novel-source")
            source = create_novel_source(
                args.novel_source,
                network=network,
                cookie=args.novel_cookie or _read_optional_text(args.novel_cookie_file),
                user_agent=args.novel_user_agent or "",
                auto_purchase=args.novel_auto_purchase,
                max_purchase_cost=args.novel_max_purchase_cost,
            )
            results = source_service.search(source, args.novel_search, args.novel_page)
            _emit(
                "search_results",
                source=source.source_id,
                count=len(results),
                results=results,
            )
            return
        except Exception as exc:
            _emit("error", message=str(exc))
            sys.exit(1)

    if not args.novel_url and args.masiro_url:
        args.novel_source, args.novel_url = "masiro", args.masiro_url
        args.novel_cookie, args.novel_cookie_file = args.masiro_cookie, args.masiro_cookie_file
        args.novel_user_agent = args.masiro_user_agent
        args.novel_auto_purchase, args.novel_max_purchase_cost = args.masiro_auto_purchase, args.masiro_max_purchase_cost
    if not args.novel_url and args.esjzone_url and not args.esjzone_search:
        args.novel_source, args.novel_url = "esjzone", args.esjzone_url
        args.novel_cookie, args.novel_cookie_file = args.esjzone_cookie, args.esjzone_cookie_file

    if (args.novel_url or args.novel_list_volumes or args.novel_volume or args.novel_split_volumes
            or args.lightnovel_front_matter or args.novel_title or args.novel_volume_title or args.novel_preview_title):
        try:
            if not args.novel_source:
                raise ValueError("Missing required argument: --novel-source")
            if not args.novel_url:
                raise ValueError("Missing required argument: --novel-url")
            range_start, range_end = _parse_chapter_range(args.chapter_range)
            chapter_start = args.chapter_start or range_start
            chapter_end = args.chapter_end or range_end
            def log(message: str) -> None:
                _emit("log", message=message)

            source = create_novel_source(
                args.novel_source,
                network=network,
                cookie=args.novel_cookie or _read_optional_text(args.novel_cookie_file),
                user_agent=args.novel_user_agent or "",
                auto_purchase=args.novel_auto_purchase,
                max_purchase_cost=args.novel_max_purchase_cost,
                log=log,
                approved_count=args.novel_approved_chapters if args.novel_auto_purchase else None,
            )
            if (args.lightnovel_preview or args.lightnovel_resource or args.lightnovel_unlock_resources
                    or args.lightnovel_front_matter) and not isinstance(source, LightNovelSource):
                raise ValueError("仅轻之国度支持资源帖和卷首设置。")
            if args.masiro_preview and source.source_id != "masiro":
                raise ValueError("请选择真白萌书源。")
            if args.novel_preview_title:
                if isinstance(source, LightNovelSource):
                    preview = NovelCatalog(source.fetch_title(args.novel_url), []).preview(title_override=args.novel_title)
                else:
                    info = source.reader.fetch_book_info(args.novel_url)
                    preview = NovelCatalog.from_info(info, []).preview(title_override=args.novel_title)
                _emit("novel_title", **preview)
                return
            volume_titles = {}
            for setting in args.novel_volume_title:
                volume, separator, label = setting.partition("=")
                if not volume or not separator or volume in volume_titles:
                    raise ValueError("卷名设置应为 ID=卷名，同一卷只能设置一次。")
                volume_titles[volume] = label.strip()
            front_matter_overrides = {}
            for setting in args.lightnovel_front_matter:
                volume, _, mode = setting.partition("=")
                if not volume or mode not in ("on", "off") or volume in front_matter_overrides:
                    raise ValueError("卷首设置应为 VOLUME=on 或 VOLUME=off，同一卷只能设置一次。")
                front_matter_overrides[volume] = mode == "on"
            selection = NovelReadOptions(
                max_chapters=args.max_chapters, chapter_start=chapter_start, chapter_end=chapter_end,
                chapter_workers=args.chapter_workers, slow_chapter_workers=args.slow_chapter_workers,
                chapter_timeout_seconds=args.chapter_timeout, slow_chapter_timeout_seconds=args.slow_chapter_timeout,
                chapter_retries=args.chapter_retries, volume_ids=tuple(args.novel_volume),
                front_matter_overrides=front_matter_overrides,
                title_override=args.novel_title, volume_title_overrides=volume_titles,
            )
            resources = tuple(args.lightnovel_resource)
            if args.lightnovel_preview or args.masiro_preview:
                _emit("purchase_plan", **source_service.quote(source, args.novel_url, selection,
                                                               args.novel_split_volumes, resources))
                return
            if args.novel_auto_purchase and args.novel_approved_chapters is not None:
                approval = {"chapter_count": args.novel_approved_chapters, "total_cost": args.novel_max_purchase_cost}
                source_service.confirm(source, args.novel_url, selection, approval, args.novel_split_volumes, resources)
                _check_active()
            if args.novel_list_volumes or args.lightnovel_unlock_resources:
                if args.lightnovel_unlock_resources:
                    volumes, resource_posts = source.unlock_resources(args.novel_url, tuple(args.lightnovel_resource))
                    preview = NovelCatalog("", volumes).preview()
                    preview["resource_posts"] = [asdict(post) for post in resource_posts or ()]
                else:
                    preview = source_service.catalog(source, args.novel_url, title_override=args.novel_title)
                _emit("volumes", **preview)
                return

            _emit("progress", status="Reading novel source", progress=5)
            _run_request(source_service.export_request(source, args.novel_url, selection, output=args.output,
                                                       directory=args.output_dir, split=args.novel_split_volumes))
            return
        except Exception as exc:
            _emit("error", message=str(exc))
            sys.exit(1)

    if args.esjzone_search:
        try:
            source = create_novel_source("esjzone", network=network,
                                         cookie=args.esjzone_cookie or _read_optional_text(args.esjzone_cookie_file))
            results = source.search_esjzone(args.esjzone_search, page=args.esjzone_page)
            _emit(
                "search_results",
                source="esjzone",
                count=len(results),
                results=[result.__dict__ for result in results],
            )
            return
        except Exception as exc:
            _emit("error", message=str(exc))
            sys.exit(1)

    if not args.input:
        _emit("error", message="Missing required argument: --input")
        sys.exit(2)

    input_path = Path(args.input).resolve()
    output_target = args.output or args.output_dir
    if args.output_dir:
        Path(args.output_dir).mkdir(parents=True, exist_ok=True)

    if not input_path.exists():
        _emit("error", message=f"Input file does not exist: {input_path}")
        sys.exit(2)

    try:
        _emit("progress", status="分析中", progress=8)

        _run_request(RepairRequest(str(input_path), output_target, direction_mode=args.direction_mode))
    except Exception as exc:
        _emit("error", message=str(exc))
        sys.exit(1)


if __name__ == "__main__":
    main()
