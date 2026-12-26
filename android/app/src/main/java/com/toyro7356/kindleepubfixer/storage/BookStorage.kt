package com.toyro7356.kindleepubfixer.storage

import android.content.Intent
import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import android.util.AtomicFile
import androidx.core.net.toUri
import androidx.documentfile.provider.DocumentFile
import com.toyro7356.kindleepubfixer.model.Book
import com.toyro7356.kindleepubfixer.model.EpubItem
import com.toyro7356.kindleepubfixer.model.EpubStatus
import com.toyro7356.kindleepubfixer.model.ImportedFont
import com.toyro7356.kindleepubfixer.model.LibraryState
import com.toyro7356.kindleepubfixer.model.Options
import com.toyro7356.kindleepubfixer.model.Portrait
import com.toyro7356.kindleepubfixer.model.RepairMode
import com.toyro7356.kindleepubfixer.model.ThemeMode
import java.io.File
import java.io.InputStream
import java.io.OutputStream
import java.util.UUID
import org.json.JSONArray
import org.json.JSONObject

const val EPUB_MIME = "application/epub+zip"
const val MAX_BOOK = 2L shl 30
private const val READ = Intent.FLAG_GRANT_READ_URI_PERMISSION
private const val WRITE = Intent.FLAG_GRANT_WRITE_URI_PERMISSION

fun safeLabel(name: String, fallback: String = "未命名", generated: Boolean = false): String {
    val cleaned = name.replace(Regex("""[\p{Cntrl}\\/:*?"<>|\u202A-\u202E\u2066-\u2069]"""), "_")
        .trim().trim('.').trim().ifBlank { fallback }
    if (generated && cleaned.toByteArray().size <= 250) return cleaned
    return cleaned.take(72).trimEnd { it.isHighSurrogate() }
}

fun transfer(input: InputStream, output: OutputStream, limit: Long, checkActive: () -> Unit = {}) {
    val buffer = ByteArray(64 * 1024)
    var total = 0L
    while (true) {
        checkActive()
        val length = input.read(buffer)
        if (length < 0) break
        total += length
        require(total <= limit) { "文件超过大小限制" }
        output.write(buffer, 0, length)
    }
    require(total > 0) { "文件为空" }
}

fun atomicWrite(file: File, content: String) {
    val target = AtomicFile(file)
    val stream = target.startWrite()
    try {
        stream.write(content.toByteArray())
        target.finishWrite(stream)
    } catch (failure: Exception) {
        target.failWrite(stream)
        throw failure
    }
}

private fun readJson(file: File): JSONObject = runCatching {
    JSONObject(AtomicFile(file).readFully().decodeToString())
}.getOrDefault(JSONObject())

fun JSONArray.strings() = List(length()) { getString(it) }

class BookStorage(private val context: Context) {
    private val resolver = context.contentResolver
    private val root get() = context.filesDir
    private val incoming get() = root.resolve("incoming")
    private val shelf get() = root.resolve("books")
    private val session get() = root.resolve("library.json")
    private val temp get() = context.cacheDir.resolve("tasks")
    val fonts get() = root.resolve("fonts")
    val customFonts get() = fonts.resolve("user")

    fun <Result> work(block: (File) -> Result): Result {
        val folder = temp.resolve(UUID.randomUUID().toString())
        check(folder.mkdirs()) { "创建工作目录失败" }
        return try {
            block(folder)
        } finally {
            folder.deleteRecursively()
        }
    }

    fun restore(): LibraryState {
        temp.listFiles()?.forEach { it.deleteRecursively() }
        val data = readJson(session)
        val options = data.optJSONObject("options") ?: JSONObject()
        val aliases = options.optJSONObject("aliases") ?: JSONObject()
        val items = data.optJSONArray("queue") ?: JSONArray()
        val installed = data.optJSONArray("fonts") ?: JSONArray()
        val books = shelf.listFiles().orEmpty().mapNotNull { folder ->
            val book = folder.listFiles()?.firstOrNull { it.extension == "epub" && it.isFile } ?: return@mapNotNull null
            val meta = readJson(folder.resolve("info.json"))
            Book(book, book.length(), meta.optLong("date", book.lastModified()),
                meta.optString("source", "EPUB"), meta.optJSONArray("logs")?.strings().orEmpty(), meta.optString("saved"))
        }.sortedByDescending(Book::date)
        val bookIds = books.mapTo(hashSetOf(), Book::id)
        val queue = List(items.length()) { index ->
            val item = items.getJSONObject(index)
            val output = item.optString("result").takeIf { it in bookIds }
            val status = when {
                output != null -> EpubStatus.COMPLETED
                item.optBoolean("failed") -> EpubStatus.FAILED
                else -> EpubStatus.WAITING
            }
            EpubItem(item.getString("uri"), item.getString("name"), item.optLong("size", -1),
                UUID.fromString(item.getString("id")).toString(), item.optBoolean("cached"),
                status, item.optString("details"), output)
        }
        val userFonts = List(installed.length()) { index ->
            val entry = installed.getJSONObject(index)
            ImportedFont(entry.getString("name"), File(entry.getString("file")).name)
        }.filter { customFonts.resolve(it.fileName).isFile }
        val cached = queue.filter(EpubItem::cached).mapTo(hashSetOf(), EpubItem::id)
        incoming.listFiles()?.filterNot { it.name in cached }?.forEach { it.delete() }
        return LibraryState(
            loaded = true, items = queue, books = books, fonts = userFonts,
            options = Options(
                portrait = Portrait.current(context),
                theme = ThemeMode.entries.find { it.name == options.optString("theme") } ?: ThemeMode.SYSTEM,
                // Older builds always wrote dynamic=false, even before any color choice.
                dynamic = options.optBoolean("followSystemColor", true),
                seedRgb = options.optInt("seedRgb", -1).takeIf { it in 0..0xFFFFFF } ?: Options().seedRgb,
                mode = RepairMode.entries.find { it.name == options.optString("mode") } ?: RepairMode.FULL,
                folder = options.optString("folder").ifEmpty { null },
                folderName = options.optString("folderName"),
                aliases = aliases.keys().asSequence().associateWith { aliases.getString(it) },
            ),
        )
    }

    fun save(state: LibraryState) {
        val options = state.options
        val data = JSONObject().apply {
            put("options", JSONObject().put("theme", options.theme.name)
                .put("followSystemColor", options.dynamic).put("seedRgb", options.seedRgb)
                .put("mode", options.mode.name).put("folder", options.folder).put("folderName", options.folderName)
                .put("aliases", JSONObject(options.aliases)))
            put("queue", JSONArray(state.items.map {
                JSONObject().put("id", it.id).put("uri", it.uri).put("cached", it.cached).put("name", it.name)
                    .put("size", it.size).put("result", it.resultId).put("failed", it.status == EpubStatus.FAILED)
                    .put("details", it.details)
            }))
            put("fonts", JSONArray(state.fonts.map { JSONObject().put("name", it.name).put("file", it.fileName) }))
        }
        atomicWrite(session, data.toString())
    }

    fun readName(uri: Uri): Pair<String, Long> {
        require(uri.scheme == "content" && uri.authority != null) { "请选择系统文件" }
        val fallback = uri.lastPathSegment?.substringAfterLast('/') ?: "book.epub"
        return runCatching {
            val columns = arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE)
            resolver.query(uri, columns, null, null, null)?.use {
                if (!it.moveToFirst()) return@use null
                val name = it.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                val length = it.getColumnIndex(OpenableColumns.SIZE)
                (if (name >= 0) it.getString(name) ?: fallback else fallback) to
                    (if (length >= 0 && !it.isNull(length)) it.getLong(length) else -1L)
            }
        }.getOrNull() ?: (fallback to -1L)
    }

    fun add(uri: Uri, checkActive: () -> Unit): EpubItem {
        val (name, size) = readName(uri)
        require(size <= MAX_BOOK) { "单本书不能超过 2 GB" }
        val item = EpubItem(uri.toString(), safeLabel(name.substringBeforeLast('.')) + ".epub", size)
        if (runCatching { resolver.takePersistableUriPermission(uri, READ) }.isSuccess) return item
        incoming.mkdirs()
        val file = incoming.resolve(item.id)
        try {
            open(item).use { input -> file.outputStream().use { transfer(input, it, MAX_BOOK, checkActive) } }
            return item.copy(cached = true, size = file.length())
        } catch (failure: Exception) {
            file.delete()
            throw failure
        }
    }

    fun open(item: EpubItem): InputStream = if (item.cached) incoming.resolve(item.id).inputStream()
        else resolver.openInputStream(item.uri.toUri()) ?: error("请重新选择文件")

    fun forget(item: EpubItem) {
        if (item.cached) incoming.resolve(item.id).delete()
        else release(item.uri, READ)
    }

    fun directory(uri: Uri): String {
        val folder = DocumentFile.fromTreeUri(context, uri)
        require(folder?.canWrite() == true) { "此文件夹不可写" }
        resolver.takePersistableUriPermission(uri, READ or WRITE)
        return folder.name ?: "所选文件夹"
    }

    fun releaseFolder(uri: String) {
        release(uri, READ or WRITE)
    }

    private fun release(uri: String, flags: Int) {
        try {
            resolver.releasePersistableUriPermission(uri.toUri(), flags)
        } catch (_: SecurityException) {
            return
        }
    }

    fun publish(staged: File, label: String, source: String, logs: List<String>): Book {
        require(staged.isFile && staged.length() > 0) { "未能生成 EPUB" }
        val folder = shelf.resolve(UUID.randomUUID().toString())
        check(folder.mkdirs()) { "无法写入书架" }
        val file = folder.resolve(safeLabel(label.substringBeforeLast('.'), generated = staged.name == label) + ".epub")
        val book = Book(file, staged.length(), System.currentTimeMillis(), source, logs)
        try {
            metadata(book)
            check(staged.renameTo(file)) { "无法将 EPUB 移至书架" }
            return book
        } catch (failure: Exception) {
            folder.deleteRecursively()
            throw failure
        }
    }

    private fun metadata(book: Book) {
        val info = JSONObject().put("date", book.date).put("source", book.source)
            .put("logs", JSONArray(book.logs)).put("saved", book.saved)
        atomicWrite(requireNotNull(book.file.parentFile).resolve("info.json"), info.toString())
    }

    fun export(book: Book, folder: String, checkActive: () -> Unit): Book {
        val tree = DocumentFile.fromTreeUri(context, folder.toUri()) ?: error("请重新选择输出目录")
        val file = tree.createFile(EPUB_MIME, book.name) ?: error("无法创建输出文件")
        try {
            copy(book, file.uri, checkActive)
        } catch (failure: Exception) {
            file.delete()
            throw failure
        }
        return book.copy(saved = file.name ?: book.name).also(::metadata)
    }

    fun copy(book: Book, target: Uri, checkActive: () -> Unit) {
        require(target.scheme == "content" && target.authority != "${context.packageName}.fileprovider")
        checkActive()
        book.file.inputStream().use { input ->
            val output = resolver.openOutputStream(target, "wt") ?: error("无法写入文件")
            output.use { transfer(input, it, Long.MAX_VALUE, checkActive) }
        }
    }

    fun prepareFonts(settings: Options) {
        val folder = fonts.resolve("common")
        val bundled = folder.resolve("ZhuqueFangsong-Regular.ttf")
        if (!bundled.isFile) {
            folder.mkdirs()
            val staging = folder.resolve("font.tmp")
            context.assets.open("fonts/common/${bundled.name}").use { input ->
                staging.outputStream().use { input.copyTo(it) }
            }
            check(staging.renameTo(bundled))
        }
        val config = JSONObject().put("family_aliases", JSONObject(settings.aliases)).toString()
        val file = fonts.resolve("font-settings.json")
        if (!file.isFile || file.readText() != config) atomicWrite(file, config)
    }
}
