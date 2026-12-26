"""In-process entry points for Android. Calls run serially off the UI thread."""

from dataclasses import asdict
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from fontTools.ttLib import TTCollection, TTFont

from src import source_service
from src.task_context import TaskConfig
from src.tasks import RepairRequest, run_task
from src.novel_catalog import NovelCatalog
from src.novel_source import NovelReadOptions
from src.source_registry import create_novel_source
from src.sources.esjzone.client import HOSTS as ESJ_HOSTS
from src.sources.lightnovel import HOSTS as LIGHT_HOSTS
from src.sources.masiro.client import HOSTS as MASIRO_HOSTS
from src.sources.transport import https_host, NetworkPolicy

HOSTS = {"esjzone": ESJ_HOSTS, "masiro": MASIRO_HOSTS, "lightnovel": LIGHT_HOSTS}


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


def _catalog(preview):
    # Preserve the field names used by Android versions predating the shared catalog.
    for row in preview["volumes"]:
        row.update(count=row["chapter_count"], first=row["first_chapter_title"],
                   detection=row["front_matter_detection"])
    preview["resources"] = preview.pop("resource_posts", None)
    return preview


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
    labels = request.get("volume_titles", {})
    title = request.get("title", "")
    if not isinstance(title, str) or not isinstance(labels, dict) or any(
        not isinstance(label, str) or key not in volumes for key, label in labels.items()
    ):
        raise ValueError("书名或卷名设置与选卷不一致")
    return NovelReadOptions(
        title_override=title, volume_title_overrides=labels,
        chapter_start=start, chapter_end=end, volume_ids=volumes,
        front_matter_overrides=overrides,
        chapter_workers=2 if request["source"] == "masiro" else 3,
        slow_chapter_workers=1,
    )


def _task(request, directory, log, cookie, config):
    def on_progress(event):
        if event.phase == "log":
            log(event.message)

    result = run_task(request, progress=on_progress, stopped=log.callback.stopped, config=config)
    if result.status == "cancelled":
        raise Stopped()
    if result.status == "failed":
        raise ValueError(result.errors[0])
    response = {"outputs": [str(Path(path).resolve().relative_to(directory)) for path in result.outputs]}
    if result.status == "partial" or result.warnings or result.skipped_chapters:
        response["status"] = result.status
        for key in ("missing_chapters", "skipped_chapters", "warnings", "errors"):
            response[key] = [_safe_message(value, cookie) for value in getattr(result, key)]
    return response


def _safe_message(value, cookie):
    if (cookie and cookie in value) or re.search(r"cookie|security[_-]?key|csrf|authorization|token=", value, re.I):
        return "登录状态不可用，请重新登录"
    return re.sub(r"https?://\S+", "[链接]", value)[:400]


def _run(request, cookie, agent, log):
    operation = request["operation"]
    config = TaskConfig(request["work"], (request["fonts"],) if request.get("fonts") else ())
    if operation == "font":
        return {"name": _font_name(Path(request["path"]))}
    if operation == "repair":
        output = Path(request["output"]) / "book.epub"
        log("正在分析书籍结构")
        return _task(RepairRequest(request["input"], str(output)), output.parent.resolve(), log, cookie, config)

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
    if key != "lightnovel" and (resources or options.front_matter_overrides):
        raise ValueError("只有轻之国度支持卷首设置和资源帖")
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
        network=NetworkPolicy(virtual_dns=True, check_active=log.check),
        approved_count=approved["chapter_count"] if approved else None,
        auto_purchase=approved is not None,
        max_purchase_cost=approved["total_cost"] if approved else None,
    )
    if operation == "session":
        return {"logged_in": source.client.verify_session()}
    if operation == "search":
        return {"results": source_service.search(source, request["keyword"], request.get("page", 1))}
    if operation == "catalog":
        return _catalog(source_service.catalog(source, url, volumes=key == "lightnovel"))
    if operation == "quote":
        return source_service.quote(source, url, options, split, resources)
    if approved is not None:
        source_service.confirm(source, url, options, approved, split, resources)
        log.check()
    if operation == "unlock":
        entries, posts = source.unlock_resources(url, resources)
        return _catalog({**NovelCatalog("", entries).preview(),
                         "resource_posts": [asdict(post) for post in posts or ()]})
    if operation != "convert":
        raise ValueError("无效的操作")
    directory = Path(request["output"]).resolve()
    task = source_service.export_request(source, url, options, directory=str(directory), split=split)
    return _task(task, directory, log, cookie, config)


def execute(payload, cookie, agent, callback):
    request = json.loads(payload)
    log = Progress(callback)
    try:
        log.check()
        response = _run(request, cookie, agent, log)
        log.check()
    except Stopped:
        response = {"cancelled": True}
    except Exception as error:
        response = {"error": _safe_message(str(error), cookie) or "处理失败，请检查文件或书源"}
    return json.dumps(response, ensure_ascii=False)
