"""In-process entry points for Android. Calls run serially off the UI thread."""

from dataclasses import asdict
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from fontTools.ttLib import TTCollection, TTFont

from src.core import process_epub
from src.font_handler import clear_font_caches
from src.novel_build import NovelBuildOptions, build_novel_epubs, select_readable_chapters
from src.novel_source import NovelReadOptions
from src.source_registry import create_novel_source
from src.sources.esjzone.client import HOSTS as ESJ_HOSTS
from src.sources.lightnovel import HOSTS as LIGHT_HOSTS
from src.sources.masiro.client import HOSTS as MASIRO_HOSTS
from src.sources.transport import https_host, source_opener

HOSTS = {"esjzone": ESJ_HOSTS, "masiro": MASIRO_HOSTS, "lightnovel": LIGHT_HOSTS}
ASSET_HOSTS = {"esjzone": {"i.meee.com.tw"}}


class Stopped(BaseException):
    pass


class Progress:
    def __init__(self, callback):
        self.callback = callback

    def check(self):
        if self.callback.stopped():
            raise Stopped()

    def __call__(self, text):
        self.check()
        line = str(text).strip()
        line = re.sub(r"https?://\S+", "[链接]", line)
        if re.search(r"cookie|security[_-]?key|authorization|csrf|token=", line, re.I):
            return
        if line:
            self.callback.report(line[:400])


def _font_name(path):
    collection = path.suffix.lower() in (".ttc", ".otc")
    font = TTCollection(path, lazy=True) if collection else TTFont(path, lazy=True)
    try:
        face = font.fonts[0] if collection else font
        name = face["name"].getBestFamilyName()
        if not name:
            raise ValueError("无法读取字体名称")
        return name
    finally:
        font.close()


def _catalog(volumes, posts):
    return {
        "volumes": [{
            "id": volume.id, "title": volume.title, "count": volume.chapter_count,
            "first": volume.first_chapter_title, "detection": volume.front_matter_detection,
        } for volume in volumes],
        "resources": None if posts is None else [asdict(post) for post in posts],
    }


def _options(request):
    start, end = request.get("start"), request.get("end")
    if any(value is not None and (type(value) is not int or value <= 0) for value in (start, end)):
        raise ValueError("章节序号应为正整数")
    if start and end and end < start:
        raise ValueError("结束章节不能早于起始章节")
    volumes = tuple(request.get("volumes", ()))
    overrides = request.get("overrides", {})
    if not set(overrides).issubset(volumes) or any(type(value) is not bool for value in overrides.values()):
        raise ValueError("卷首设置与选卷不一致")
    return NovelReadOptions(
        chapter_start=start, chapter_end=end, volume_ids=volumes,
        front_matter_overrides=overrides,
        chapter_workers=2 if request["source"] == "masiro" else 3,
        slow_chapter_workers=1,
    )


def _quote(source, url, options, split, resources):
    if source.source_id == "lightnovel":
        return asdict(source.preview_purchase(url, options, split=split, resource_ids=resources))
    if source.source_id != "masiro" or resources:
        raise ValueError("当前书源不支持解锁")
    info = source.reader.fetch_book_info(url)
    chapters = select_readable_chapters(info.chapters, options)
    return asdict(source.reader.purchase_plan(chapters, info.account_balance))


def _run(request, cookie, agent, log):
    operation = request["operation"]
    if operation == "font":
        return {"name": _font_name(Path(request["path"]))}
    if operation == "repair":
        output = Path(request["output"]) / "book.epub"
        log("正在分析书籍结构")
        process_epub(request["input"], str(output), log, strict_package=True, check_active=log.check)
        return {"outputs": [output.name]}

    key = request["source"]
    url = request.get("url", "").strip()
    if operation not in ("search", "session"):
        if https_host(url) not in HOSTS[key] or urlsplit(url).fragment:
            raise ValueError("请使用当前书源的 HTTPS 详情页地址")
    if operation == "session" and key != "lightnovel":
        raise ValueError("该书源请在网页登录页确认登录状态")
    if operation == "search" and key != "esjzone":
        raise ValueError("请使用当前书源的详情页地址")

    options = _options(request)
    split = bool(request.get("split"))
    resources = tuple(request.get("resources", ()))
    if key != "lightnovel" and (resources or split or options.volume_ids):
        raise ValueError("只有轻之国度支持选卷和资源帖")
    approved = request.get("approval")
    if approved is not None:
        if operation not in ("convert", "unlock") or key == "esjzone" or not cookie:
            raise ValueError("请登录并重新确认费用")
        if any(type(approved.get(field)) is not int or approved[field] <= 0
               for field in ("total_cost", "chapter_count")):
            raise ValueError("解锁金额无效，请重新报价")
    if (operation == "unlock" and (not resources or approved is None)
            or (operation == "convert" and resources)):
        raise ValueError("请选择资源并确认解锁费用")
    source = create_novel_source(
        key, cookie=cookie, user_agent=agent, log=log,
        auto_purchase=approved is not None,
        max_purchase_cost=approved["total_cost"] if approved else None,
    )
    client = source.client if key == "lightnovel" else source.reader.client
    client._opener = source_opener(virtual_hosts=HOSTS[key] | ASSET_HOSTS.get(key, set()))
    client._budget.check_active = log.check
    if operation == "session":
        return {"logged_in": client.verify_session()}
    if operation == "search":
        results = source.search(request["keyword"].strip(), page=max(1, request.get("page", 1)))
        return {"results": [asdict(entry) for entry in results]}
    if operation == "catalog":
        if key == "lightnovel":
            volumes, posts = source.inspect_catalog(url)
            if not volumes and posts is None:
                raise ValueError("未找到可读取的分卷，请检查详情页地址、站点状态或登录权限")
            return _catalog(volumes, posts)
        info = source.reader.fetch_book_info(url)
        if not any(not chapter.is_volume for chapter in info.chapters):
            raise ValueError("未找到可读取的章节，请检查详情页地址、站点状态或登录权限")
        return {"title": info.title, "author": info.author, "description": info.description,
                "chapters": [{"title": entry.title, "cost": getattr(entry, "cost", 0)}
                             for entry in info.chapters if not entry.is_volume]}
    if operation == "quote" or approved is not None:
        quote = _quote(source, url, options, split, resources)
        if operation == "quote":
            return quote
        if (any(quote[field] != approved[field] for field in ("total_cost", "chapter_count"))
                or not quote.get("logged_in", True)):
            raise ValueError("报价或登录状态已变化，请重新确认")
        log.check()
    if operation == "unlock":
        return _catalog(*source.unlock_resources(url, resources))
    if operation != "convert":
        raise ValueError("无效的操作")
    directory = Path(request["output"]).resolve()
    outputs = build_novel_epubs(source, NovelBuildOptions(
        book_url=url, output_dir=str(directory), split_volumes=split, **asdict(options)
    ), log)
    return {"outputs": [str(Path(result).resolve().relative_to(directory)) for result in outputs]}


def execute(payload, cookie, agent, callback):
    request = json.loads(payload)
    os.environ["KINDLE_EPUB_FIXER_TEMP_DIR"] = request["work"]
    if "fonts" in request and os.environ.get("KINDLE_EPUB_FIXER_FONT_DIRS") != request["fonts"]:
        os.environ["KINDLE_EPUB_FIXER_FONT_DIRS"] = request["fonts"]
        clear_font_caches()
    if request["operation"] == "repair":
        clear_font_caches()
    log = Progress(callback)
    try:
        log.check()
        response = _run(request, cookie, agent, log)
        log.check()
    except Stopped:
        response = {"cancelled": True}
    except Exception as error:
        message = str(error)
        if (cookie and cookie in message) or re.search(r"cookie|security[_-]?key|csrf|authorization|token=", message, re.I):
            message = "登录状态不可用，请重新登录"
        message = re.sub(r"https?://\S+", "[链接]", message)
        response = {"error": message[:400] or "处理失败，请检查文件或书源"}
    return json.dumps(response, ensure_ascii=False)
