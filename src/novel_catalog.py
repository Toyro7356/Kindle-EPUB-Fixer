"""Passive directory, naming and export planning shared by the CLI, Android and PWA."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace
from decimal import Decimal

from .novel_naming import VolumeName, export_title, parse_book_title, parse_volume_name
from .novel_source import NovelBook, NovelChapter, NovelReadOptions
from .recognition import Recognition


@dataclass(frozen=True)
class Folder:
    id: str
    title: str
    parent_id: str = ""
    basis: str = "书源文件夹"


@dataclass(frozen=True)
class CatalogChapter:
    title: str
    url: str
    cost: int = 0
    is_volume: bool = False
    id: str = ""
    volume_id: str = ""
    is_first_in_volume: bool = False
    parent_id: str = ""
    folders: tuple[Folder, ...] = ()
    conflict: str = ""


@dataclass(frozen=True)
class NovelVolume:
    id: str
    title: str
    chapter_count: int
    cover_url: str = ""
    description: str = ""
    first_chapter_title: str = ""
    front_matter_detection: str = "unknown"
    parent_id: str = ""
    ancestors: tuple[Folder, ...] = ()
    basis: str = "书源卷目录"
    ungrouped: bool = False

    def export_label(self, *, single: bool) -> str:
        return parse_volume_name(self.title).export_label(single=single)

    def full_label(self, label: str) -> str:
        return " ".join([*(item.title for item in self.ancestors), label]) if label else ""


def catalog_volume_names(volumes: list[NovelVolume]) -> dict[str, VolumeName]:
    """Use the full catalog even when the user exports just one volume."""
    names = {v.id: parse_volume_name(v.title) for v in volumes}
    numbers = Counter((v.parent_id, Decimal(names[v.id].number)) for v in volumes if names[v.id].number)
    for volume in volumes:
        name = names[volume.id]
        if name.implicit:
            number = Decimal(name.number)
            # An adjacent volume in a different series is not corroborating evidence.
            parent = volume.parent_id
            if numbers[parent, number] == 1 and not (numbers[parent, number - 1] or numbers[parent, number + 1]):
                names[volume.id] = VolumeName(name.original, conflict="孤立数字缺少相邻卷号佐证")
    return names


def _base_labels(volumes, names):
    return {v.id: names[v.id].export_label(single=len(volumes) == 1 and not v.ancestors) for v in volumes}


def volume_labels(volumes: list[NovelVolume], selected: list[NovelVolume],
                  overrides: dict[str, str]) -> dict[str, str]:
    """Resolve editions in catalog order, only disambiguating selected duplicates."""
    unknown = overrides.keys() - {volume.id for volume in selected}
    if unknown:
        raise ValueError("卷名设置包含未选择的卷：" + "、".join(sorted(unknown)))
    bases = _base_labels(volumes, catalog_volume_names(volumes))
    bases.update({key: value.strip() for key, value in overrides.items()})
    return _disambiguate(selected, bases)


def _disambiguate(selected: list[NovelVolume], bases: dict[str, str]) -> dict[str, str]:
    reserved = {v.full_label(bases[v.id]).casefold() for v in selected}
    labels = {}
    next_suffix = {}
    for volume in selected:
        base = bases[volume.id]
        if not base and len(selected) > 1:
            raise ValueError("同时选择多卷时，卷名不能为空。")
        label = base
        key = volume.full_label(base).casefold()
        if key in next_suffix:
            number = next_suffix[key]
            while f"{key} ({number})" in reserved:
                number += 1
            next_suffix[key] = number + 1
            label = f"{base} ({number})"
            reserved.add(f"{key} ({number})")
        else:
            next_suffix[key] = 2
        labels[volume.id] = label
    return labels


def _title_recognition(title: str, basis: str, conflicts: tuple[str, ...]) -> Recognition:
    parsed = parse_book_title(title)
    if parsed.status_tags:
        basis += "，移除首尾状态 " + "、".join(parsed.status_tags)
    if parsed.conflicting_status:
        conflicts = (*conflicts, "完结和连载或停更标记并存，请确认书名")
    if not title or title == "ESJZone Book":
        return Recognition("low", "未找到书名，使用占位名", ("请填写书名",))
    return Recognition("medium" if conflicts else "high", basis, conflicts)


def _volume_recognition(volume: NovelVolume, name: VolumeName, duplicate: bool) -> Recognition:
    conflicts = []
    if duplicate:
        conflicts.append("建议卷名重复，同时导出会自动追加序号")
    if volume.ungrouped:
        return Recognition("low", volume.basis, ("合并时这些章节保留在目录顶层",))
    if not name.display_name:
        if name.conflict:
            conflicts.append(name.conflict)
        elif any(ch.isdigit() for ch in volume.title):
            conflicts.append("数字可能是总数、章节或其他信息")
        return Recognition("low", volume.basis + "，未确认卷号", tuple(conflicts))
    basis = "卷号范围" if name.span else ("相邻或重复卷号佐证" if name.implicit else "卷号")
    tags = [key for key, value in (("系列", name.series), ("分册", name.part), ("版本", name.edition),
                                  ("合集", name.collection)) if value]
    return Recognition("medium" if name.implicit or duplicate else "high",
                       volume.basis + "，识别到" + "、".join([basis, *tags]), tuple(conflicts))


def front_matter_recognition(detection: str) -> Recognition:
    return {
        "title": Recognition("high", "首章标题符合卷首格式"),
        "summary": Recognition("medium", "首章含独立简介段落，未标明封面的插图不替换站点封面"),
        "none": Recognition("medium", "未检出卷首标题或简介，按正文处理"),
    }.get(detection, Recognition("low", "未能核实首章内容，请核对卷首开关"))


@dataclass(frozen=True)
class NovelCatalog:
    title: str
    volumes: list[NovelVolume]
    chapters: tuple[CatalogChapter, ...] = ()
    title_basis: str = "书源详情页书名"
    title_conflicts: tuple[str, ...] = ()

    @classmethod
    def from_info(cls, info, chapters=None) -> NovelCatalog:
        """Only named folders become volumes. Keep every readable chapter in source order."""
        entries = [ref for ref in (info.chapters if chapters is None else chapters) if not ref.is_volume]
        counts = Counter(ref.volume_id for ref in entries)
        volumes = []
        if any(counts):
            seen = set()
            for index, ref in enumerate(entries):
                key = ref.volume_id or "_ungrouped"
                first = key not in seen
                entries[index] = replace(ref, volume_id=key, is_first_in_volume=first)
                if not first:
                    continue
                seen.add(key)
                if ref.folders:
                    folder = ref.folders[-1]
                    volumes.append(NovelVolume(key, folder.title, counts[key], first_chapter_title=ref.title,
                                               parent_id=folder.parent_id, ancestors=ref.folders[:-1], basis=folder.basis))
                else:
                    volumes.append(NovelVolume(key, "未分卷章节", counts[""], first_chapter_title=ref.title,
                                               basis="部分章节没有可靠的父卷名", ungrouped=True))
        return cls(info.title, volumes, tuple(entries), info.title_basis, info.title_conflicts)

    def preview(self, *, title_override: str = "", include_urls: bool = False,
                front_matter: bool = False) -> dict:
        recognition = _title_recognition(self.title, self.title_basis, self.title_conflicts)
        names = catalog_volume_names(self.volumes)
        bases = _base_labels(self.volumes, names)
        counts = Counter(v.full_label(bases[v.id]).casefold() for v in self.volumes)
        labels = _disambiguate(self.volumes, bases)
        volumes = []
        for volume in self.volumes:
            name, label = names[volume.id], bases[volume.id]
            evidence = _volume_recognition(volume, name, counts[volume.full_label(label).casefold()] > 1)
            item = {
                "id": volume.id, "title": volume.title, "parent_id": volume.parent_id,
                "ancestors": [asdict(parent) for parent in volume.ancestors],
                "chapter_count": volume.chapter_count, "first_chapter_title": volume.first_chapter_title,
                "front_matter_detection": volume.front_matter_detection, "ungrouped": volume.ungrouped,
                "export_label": label, "resolved_label": labels[volume.id], "number_detected": bool(name.display_name),
                "name": asdict(name), "recognition": evidence.payload(),
            }
            if front_matter:
                item["front_matter_recognition"] = front_matter_recognition(volume.front_matter_detection).payload()
            volumes.append(item)
        chapters = []
        for ref in self.chapters:
            row = {"title": ref.title, "cost": ref.cost}
            if include_urls:
                row["url"] = ref.url
            if self.volumes or ref.parent_id:
                row.update(id=ref.id, volume_id=ref.volume_id, parent_id=ref.parent_id)
            chapters.append(row)
        conflicts = list(dict.fromkeys(ref.conflict for ref in self.chapters if ref.conflict))
        if not volumes and chapters:
            conflicts.append("没有可靠的卷标题，保留平铺目录")
        return {
            "original_title": self.title, "title": export_title(self.title, title_override),
            "suggested_title": export_title(self.title), "recognition": recognition.payload(),
            "conflicts": conflicts, "volumes": volumes, "chapters": chapters,
            "chapter_count": len(chapters) or sum(v.chapter_count for v in self.volumes),
        }

    def selected_volumes(self, options: NovelReadOptions) -> list[NovelVolume]:
        ids = {v.id for v in self.volumes}
        if len(ids) != len(self.volumes) or "" in ids:
            raise ValueError("书源卷标识缺失或重复，请重新读取目录。")
        requested = set(options.volume_ids)
        if requested - ids:
            raise ValueError("找不到所选卷，请重新读取卷目录：" + "、".join(sorted(requested - ids)))
        if options.front_matter_overrides.keys() - (requested or ids):
            raise ValueError("卷首设置包含未选择的卷。")
        return [v for v in self.volumes if not requested or v.id in requested]

    def plan(self, options: NovelReadOptions, split: bool = False) -> list[BookPart]:
        selected = self.selected_volumes(options)
        if split and not selected:
            raise ValueError("没有可靠的分卷目录，请按章节导出。")
        labels = volume_labels(self.volumes, selected, options.volume_title_overrides)
        title = export_title(self.title, options.title_override)
        by_volume = defaultdict(list)
        refs = []
        for ref in self.chapters:
            if not self.volumes or ref.volume_id in labels:
                refs.append(ref)
                by_volume[ref.volume_id].append(ref)
        groups = [[v] for v in selected] if split else [selected]
        parts = []
        for group in groups:
            entries = select_readable_chapters(by_volume[group[0].id] if split else refs, options)
            parts.append(BookPart(title, group, labels, entries, len(self.volumes)))
        return parts


def select_readable_chapters(
    chapters: list[CatalogChapter],
    options: NovelReadOptions,
) -> list[CatalogChapter]:
    selected = [chapter for chapter in chapters if not chapter.is_volume]
    if options.chapter_start is not None or options.chapter_end is not None:
        start = max(1, options.chapter_start or 1)
        end = options.chapter_end or len(selected)
        if end < start:
            raise RuntimeError("Invalid chapter range: end is before start")
        selected = selected[start - 1 : end]
    elif options.max_chapters is not None:
        selected = selected[: max(0, options.max_chapters)]

    if not selected:
        raise RuntimeError("No readable chapters matched the requested range")
    return selected


@dataclass(frozen=True)
class BookPart:
    title: str
    volumes: list[NovelVolume]
    labels: dict[str, str]
    chapters: list[CatalogChapter]
    total_volumes: int

    def apply(self, book: NovelBook) -> NovelBook:
        """Insert headings after fetching so failed chapters never leave empty navigation."""
        identifier = book.identifier
        label = ""
        chapters = book.chapters
        if len(self.volumes) == 1:
            volume = self.volumes[0]
            label = volume.full_label(self.labels[volume.id])
            if self.total_volumes > 1:
                identifier = f"{book.source_url}#volume-{volume.id}"
        elif self.volumes:
            if len(self.volumes) != self.total_volumes:
                identifier = f"{book.source_url}#volumes-" + "-".join(v.id for v in self.volumes)
            chapters = self._sections(chapters)
        return replace(book, title=f"{self.title} {label}" if label else self.title,
                       volume_label=label, identifier=identifier, chapters=chapters)

    def _sections(self, chapters: list[NovelChapter]) -> list[NovelChapter]:
        paths = {}
        for volume in self.volumes:
            parents = tuple((item.id, self.labels.get(item.id, item.title)) for item in volume.ancestors)
            label = self.labels[volume.id]
            paths[volume.id] = () if volume.ungrouped and label == volume.title else (*parents, (volume.id, label))
        previous = ()
        result = []
        for chapter in chapters:
            path = paths[chapter.volume_id]
            for depth, (_, heading) in enumerate(path):
                if path[:depth + 1] != previous[:depth + 1]:
                    result.append(NovelChapter(heading, is_volume=True, nav_depth=depth))
            result.append(replace(chapter, nav_depth=len(path)))
            previous = path
        return result
