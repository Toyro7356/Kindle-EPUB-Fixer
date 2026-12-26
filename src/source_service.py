"""Client-neutral operations on a single task's source adapter."""

from dataclasses import asdict

from .novel_build import NovelBuildOptions
from .novel_catalog import NovelCatalog
from .novel_source import NovelReadOptions
from .tasks import ConversionRequest


def search(source, keyword, page=1):
    if not keyword.strip():
        raise ValueError("请输入搜索条件")
    return [asdict(result) for result in source.search(keyword.strip(), page=max(1, page))]


def catalog(source, url, *, volumes=False, title_override=""):
    if volumes or source.source_id == "lightnovel":
        entries, posts = source.inspect_catalog(url, with_title=True)
        if isinstance(entries, list):
            entries = NovelCatalog("", entries)
        if not entries.volumes and posts is None:
            raise ValueError("未找到可读取的分卷，请检查详情页地址、站点状态或登录权限")
        return {**entries.preview(title_override=title_override, front_matter=posts is None),
                "resource_posts": None if posts is None else [asdict(post) for post in posts]}
    info = source.reader.fetch_book_info(url)
    if not any(not chapter.is_volume for chapter in info.chapters):
        raise ValueError("未找到可读取的章节，请检查详情页地址、站点状态或登录权限")
    return {**NovelCatalog.from_info(info).preview(title_override=title_override),
            "author": info.author, "description": info.description, "resource_posts": None}


def quote(source, url, options, split=False, resources=()):
    if source.source_id == "lightnovel":
        return asdict(source.preview_purchase(url, options, split=split, resource_ids=tuple(resources)))
    if source.source_id != "masiro" or resources:
        raise ValueError("当前书源不支持解锁")
    info = source.reader.fetch_book_info(url)
    parts = NovelCatalog.from_info(info).plan(options, split)
    chapters = [ref for part in parts for ref in part.chapters]
    return asdict(source.reader.purchase_plan(chapters, info.account_balance))


def confirm(source, url, options, approval, split=False, resources=()):
    if not isinstance(approval, dict) or any(
        type(approval.get(key)) is not int or approval[key] < 0 for key in ("total_cost", "chapter_count")
    ):
        raise ValueError("请先确认本次解锁金额")
    current = quote(source, url, options, split, resources)
    if not current.get("logged_in", True) or any(
        current[key] != approval[key] for key in ("chapter_count", "total_cost")
    ):
        raise ValueError("报价或登录状态已变化，请重新确认费用")
    return current


def export_request(source, url, options: NovelReadOptions, *, output=None, directory=None, split=False):
    if options.front_matter_overrides and source.source_id != "lightnovel":
        raise ValueError("仅轻之国度支持卷首设置")
    return ConversionRequest(source, NovelBuildOptions(
        book_url=url, output_dir=directory, output_path=output, split_volumes=split, **asdict(options)
    ))
