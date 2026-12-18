package com.toyro7356.kindleepubfixer.model

import java.io.File
import java.util.UUID

enum class ThemeMode(val label: String) { SYSTEM("跟随系统"), LIGHT("浅色"), DARK("深色") }

enum class RepairMode(val title: String, val hint: String) {
    FULL("智能修复", "识别小说、漫画和固定版式，修复排版、图片、字体和目录"),
    ZIP("仅修复容器", "整理压缩包和 mimetype，保留正文与样式"),
}

data class Options(
    val portrait: Portrait = Portrait.default,
    val theme: ThemeMode = ThemeMode.SYSTEM,
    val dynamic: Boolean = true,
    val seedRgb: Int = 0x006B5C,
    val mode: RepairMode = RepairMode.FULL,
    val folder: String? = null,
    val folderName: String = "",
    val aliases: Map<String, String> = emptyMap(),
)

enum class EpubStatus(val label: String) {
    WAITING("等待修复"), RUNNING("正在修复"), COMPLETED("已完成"), FAILED("未完成"),
}

data class EpubItem(
    val uri: String,
    val name: String,
    val size: Long = -1L,
    val id: String = UUID.randomUUID().toString(),
    val cached: Boolean = false,
    val status: EpubStatus = EpubStatus.WAITING,
    val details: String = "",
    val resultId: String? = null,
) {
    val pending get() = status == EpubStatus.WAITING || status == EpubStatus.FAILED
}

data class Book(
    val file: File,
    val size: Long,
    val date: Long,
    val source: String,
    val logs: List<String>,
    val saved: String = "",
) {
    val id: String get() = requireNotNull(file.parentFile).name
    val name: String get() = file.name
}

data class ImportedFont(val name: String, val fileName: String)

data class ActivityProgress(
    val title: String,
    val detail: String = "准备中",
    val ratio: Float? = null,
    val stopping: Boolean = false,
)

data class LibraryState(
    val loaded: Boolean = false,
    val items: List<EpubItem> = emptyList(),
    val books: List<Book> = emptyList(),
    val fonts: List<ImportedFont> = emptyList(),
    val options: Options = Options(),
    val progress: ActivityProgress? = null,
    val logs: List<String> = emptyList(),
) {
    val busy: Boolean get() = !loaded || progress != null
    val pending: Int get() = items.count { it.pending }
}
