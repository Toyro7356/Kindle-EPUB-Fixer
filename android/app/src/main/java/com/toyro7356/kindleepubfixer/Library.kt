package com.toyro7356.kindleepubfixer

import android.app.Application
import android.content.Intent
import android.content.res.Configuration
import android.net.Uri
import android.os.SystemClock
import androidx.core.content.ContextCompat
import com.toyro7356.kindleepubfixer.engine.BookEngine
import com.toyro7356.kindleepubfixer.engine.MobileCallbacks
import com.toyro7356.kindleepubfixer.engine.NativeEpubRepairEngine
import com.toyro7356.kindleepubfixer.model.ActivityProgress
import com.toyro7356.kindleepubfixer.model.Book
import com.toyro7356.kindleepubfixer.model.EpubItem
import com.toyro7356.kindleepubfixer.model.EpubStatus
import com.toyro7356.kindleepubfixer.model.ImportedFont
import com.toyro7356.kindleepubfixer.model.LibraryState
import com.toyro7356.kindleepubfixer.model.Options
import com.toyro7356.kindleepubfixer.model.Portrait
import com.toyro7356.kindleepubfixer.model.RepairMode
import com.toyro7356.kindleepubfixer.storage.BookStorage
import com.toyro7356.kindleepubfixer.storage.MAX_BOOK
import com.toyro7356.kindleepubfixer.storage.strings
import com.toyro7356.kindleepubfixer.storage.transfer
import java.io.File
import java.util.UUID
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import org.json.JSONObject

class FixerApplication : Application() {
    val library by lazy { Library(this) }
    val conversion by lazy { Conversion(library) }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        library.refreshIcon()
    }
}

class Library(private val app: Application) {
    private val storage = BookStorage(app)
    private val engine = BookEngine(app)
    private val worker = CoroutineScope(SupervisorJob() + Dispatchers.IO.limitedParallelism(1))
    private val mutable = MutableStateFlow(LibraryState())
    val state = mutable.asStateFlow()
    private val notices = Channel<String>(Channel.BUFFERED)
    val messages = notices.receiveAsFlow()
    private val cancel = AtomicBoolean(false)

    init {
        worker.launch {
            try {
                mutable.value = storage.restore()
                refreshIcon()
            } catch (failure: Exception) {
                mutable.value = LibraryState(loaded = true)
                notice("无法恢复队列，请重新导入文件")
            }
        }
    }

    fun notice(text: String) {
        notices.trySend(text)
    }

    fun stop() {
        if (state.value.progress != null) {
            cancel.set(true)
            mutable.update { it.copy(progress = it.progress?.copy(stopping = true, detail = "正在取消…")) }
        }
    }

    private fun persist() {
        try {
            storage.save(state.value)
        } catch (failure: Exception) {
            notice("队列保存失败，请检查剩余空间")
        }
    }

    private fun perform(title: String, foreground: Boolean = false, task: (Task) -> Unit): Boolean {
        val previous = state.value
        if (previous.busy) return false
        cancel.set(false)
        mutable.value = previous.copy(progress = ActivityProgress(title), logs = emptyList())
        if (foreground) {
            runCatching {
                ContextCompat.startForegroundService(app, Intent(app, BookService::class.java))
            }.onFailure { notice("后台服务不可用，请保持应用在前台") }
        }
        worker.launch {
            val job = Task()
            try {
                task(job)
            } catch (failure: CancellationException) {
                notice("已取消，完成的文件保留在书架")
            } catch (failure: Exception) {
                val text = failure.userMessage()
                job.report(text)
                notice(text)
            } finally {
                mutable.update { snapshot ->
                    snapshot.copy(
                        items = snapshot.items.map { item ->
                            if (item.status == EpubStatus.RUNNING) item.copy(status = EpubStatus.WAITING) else item
                        },
                        logs = job.history.toList(),
                        progress = null,
                    )
                }
                persist()
            }
        }
        return true
    }

    private inner class Task {
        val callbacks = MobileCallbacks(cancel, ::report)
        val history = ArrayDeque<String>()
        private var previous = 0L
        private var index = 0
        private var total = 1

        fun stage(title: String, finished: Int, count: Int) {
            index = finished
            total = count
            previous = 0
            history.clear()
            mutable.update {
                if (it.progress?.stopping == true) it
                else it.copy(progress = ActivityProgress(title, "准备中", finished.toFloat() / count))
            }
        }

        @Synchronized
        fun report(line: String) {
            if (cancel.get()) return
            if (history.size == 100) history.removeFirst()
            history.addLast(line)
            val now = SystemClock.elapsedRealtime()
            if (now - previous < 160) return
            previous = now
            val match = chapterPattern.find(line)
            val detail = if (match != null) {
                val action = if (match.groupValues[1] == "Reading") "读取" else "整理"
                "${action}章节 ${match.groupValues[2]} / ${match.groupValues[3]}"
            } else line
            val progress = match?.let {
                val fraction = it.groupValues[2].toFloat() / it.groupValues[3].toInt().coerceAtLeast(1)
                fraction * (if (it.groupValues[1] == "Reading") 0.55f else 0.95f)
            }
            mutable.update {
                val previousProgress = it.progress
                if (previousProgress?.stopping == true) it else it.copy(
                    progress = previousProgress?.copy(detail = detail, ratio = progress?.let { ratio ->
                        maxOf(previousProgress.ratio ?: 0f, (index + ratio.coerceIn(0f, 1f)) / total)
                    } ?: previousProgress.ratio),
                    logs = history.toList(),
                )
            }
        }

        fun publish(path: File, label: String, source: String, item: EpubItem? = null): Book {
            callbacks.checkActive()
            val book = storage.publish(path, label, source, history.toList())
            mutable.update { snapshot ->
                snapshot.copy(books = listOf(book) + snapshot.books,
                    items = if (item == null) snapshot.items else snapshot.items.map {
                        if (it.id != item.id) it else it.copy(status = EpubStatus.COMPLETED, resultId = book.id, details = "")
                    })
            }
            val folder = state.value.options.folder
            if (folder != null) {
                try {
                    val exported = storage.export(book, folder, callbacks::checkActive)
                    mutable.update { snapshot -> snapshot.copy(books = snapshot.books.map {
                        if (it.id == book.id) exported else it
                    }) }
                } catch (failure: CancellationException) {
                    throw failure
                } catch (failure: Exception) {
                    notice("已加入书架，写入输出目录失败。请重新选择目录")
                }
            }
            return book
        }
    }

    fun settings(transform: (Options) -> Options) {
        if (!state.value.loaded) return
        val before = state.value.options
        mutable.update { it.copy(options = transform(it.options)) }
        worker.launch { persist() }
        val after = state.value.options
        if (before.theme != after.theme || before.dynamic != after.dynamic || before.seedRgb != after.seedRgb) {
            refreshIcon()
        }
    }

    fun refreshIcon() {
        if (state.value.options.portrait != Portrait.INK) return
        worker.launch {
            val options = state.value.options
            try {
                options.portrait.select(app, options)
            } catch (_: RuntimeException) {
                notice("桌面图标未能同步，请稍后重新选择")
            }
        }
    }

    fun switchPortrait(portrait: Portrait) {
        if (state.value.busy || portrait == state.value.options.portrait) return
        worker.launch {
            try {
                portrait.select(app, state.value.options)
                mutable.update { it.copy(options = it.options.copy(portrait = portrait)) }
                notice("已更换为${portrait.title}，桌面可能稍后刷新")
            } catch (_: RuntimeException) {
                notice("当前桌面暂时无法更换图标")
            }
        }
    }

    fun folder(uri: Uri?) {
        perform("设置输出目录") {
            val name = uri?.let(storage::directory).orEmpty()
            val before = state.value.options.folder
            mutable.update { it.copy(options = it.options.copy(folder = uri?.toString(), folderName = name)) }
            if (before != null && before != uri?.toString()) storage.releaseFolder(before)
        }
    }

    fun add(uris: List<Uri>) {
        if (uris.isEmpty()) return
        if (state.value.busy) {
            notice("当前任务结束后请再添加文件")
            return
        }
        perform("正在导入") { job ->
            val known = state.value.items.mapTo(hashSetOf()) { it.uri }
            val candidates = uris.distinct().filter { it.toString() !in known }
            var added = 0
            var error = ""
            candidates.forEachIndexed { index, uri ->
                job.callbacks.checkActive()
                job.report("读取文件 ${index + 1} / ${candidates.size}")
                try {
                    val item = storage.add(uri, job.callbacks::checkActive)
                    mutable.update { it.copy(items = it.items + item) }
                    added++
                } catch (failure: CancellationException) {
                    throw failure
                } catch (failure: Exception) {
                    error = failure.userMessage()
                }
            }
            if (candidates.isEmpty()) notice("文件已在队列中")
            if (error.isNotBlank()) notice("已导入 $added 本，${candidates.size - added} 本失败。$error")
        }
    }

    fun remove(id: String? = null) {
        if (state.value.busy) return
        val remove = state.value.items.filter { if (id == null) it.status == EpubStatus.COMPLETED else it.id == id }
        mutable.update { it.copy(items = it.items - remove.toSet()) }
        worker.launch {
            persist()
            remove.forEach(storage::forget)
        }
    }

    fun repair(id: String? = null) {
        val batch = state.value.items.filter { it.pending && (id == null || it.id == id) }
        if (batch.isEmpty()) return
        val options = state.value.options
        perform("修复 EPUB", foreground = true) { job ->
            var completed = 0
            var partial = 0
            if (options.mode == RepairMode.FULL) storage.prepareFonts(options)
            batch.forEachIndexed { index, item ->
                job.callbacks.checkActive()
                job.stage("修复 ${index + 1} / ${batch.size} · ${item.name}", index, batch.size)
                setItem(item.copy(status = EpubStatus.RUNNING, details = ""))
                try {
                    storage.work { folder ->
                        var details = ""
                        val output = if (options.mode == RepairMode.ZIP) {
                            val result = NativeEpubRepairEngine().repair(folder, item.name, job.callbacks::checkActive) {
                                storage.open(item)
                            }
                            result.messages.dropLast(1).forEach(job::report)
                            result.output
                        } else {
                            job.report("读取原书")
                            val input = folder.resolve("input.epub")
                            storage.open(item).use { stream ->
                                input.outputStream().use { transfer(stream, it, MAX_BOOK, job.callbacks::checkActive) }
                            }
                            val request = JSONObject().put("operation", "repair").put("input", input.path)
                                .put("fonts", storage.fonts.path)
                            details = engine.execute(request, folder, job.callbacks).optString("partialDetails")
                            folder.resolve("book.epub")
                        }
                        val label = item.name.substringBeforeLast('.') + if (details.isEmpty()) " · 已修复.epub" else " · 待检查.epub"
                        job.publish(output, label, options.mode.title, item)
                        if (details.isNotEmpty()) partial++
                    }
                    completed++
                } catch (failure: CancellationException) {
                    throw failure
                } catch (failure: Exception) {
                    job.callbacks.checkActive()
                    val text = failure.userMessage()
                    job.report(text)
                    setItem(item.copy(status = EpubStatus.FAILED, details = text))
                }
                persist()
            }
            notice(if (partial > 0) "已修复 ${completed - partial} 本，部分完成 $partial 本，${batch.size - completed} 本失败"
                else if (completed == batch.size) "已修复 $completed 本，已加入书架"
                else "已修复 $completed 本，${batch.size - completed} 本失败")
        }
    }

    private fun setItem(item: EpubItem) {
        mutable.update { snapshot -> snapshot.copy(items = snapshot.items.map { if (it.id == item.id) item else it }) }
    }

    fun copy(book: Book, target: Uri) {
        perform("另存为") { job ->
            storage.copy(book, target, job.callbacks::checkActive)
            notice("已保存「${book.name}」")
        }
    }

    fun delete(ids: Set<String>) {
        perform("整理书架") { job ->
            state.value.books.filter { it.id in ids }.forEach { book ->
                job.callbacks.checkActive()
                check(book.file.delete() || !book.file.exists()) { "无法移除文件" }
                state.value.items.filter { it.resultId == book.id }.forEach(storage::forget)
                book.file.parentFile?.resolve("info.json")?.delete()
                book.file.parentFile?.delete()
                mutable.update { snapshot ->
                    snapshot.copy(books = snapshot.books - book, items = snapshot.items.filterNot { it.resultId == book.id })
                }
            }
            notice("已移出书架")
        }
    }

    fun importFont(uri: Uri) {
        perform("导入字体") { job ->
            val extension = storage.readName(uri).first.substringAfterLast('.').lowercase()
            require(extension in setOf("ttf", "otf", "ttc", "otc", "woff", "woff2")) { "不支持的字体格式" }
            storage.work { folder ->
                val file = folder.resolve("${UUID.randomUUID()}.$extension")
                val stream = app.contentResolver.openInputStream(uri) ?: error("字体读取失败")
                stream.use { input ->
                    file.outputStream().use { transfer(input, it, 64L shl 20, job.callbacks::checkActive) }
                }
                val request = JSONObject().put("operation", "font").put("path", file.path)
                val name = engine.execute(request, folder, job.callbacks).getString("name")
                require(state.value.fonts.none { it.name.equals(name, ignoreCase = true) }) { "已导入同名字体" }
                storage.customFonts.mkdirs()
                check(file.renameTo(storage.customFonts.resolve(file.name))) { "字体导入失败" }
                mutable.update { it.copy(fonts = it.fonts + ImportedFont(name, file.name)) }
                notice("已导入 $name")
            }
        }
    }

    fun removeFont(font: ImportedFont) {
        perform("移除字体") {
            val file = storage.customFonts.resolve(font.fileName)
            check(file.delete() || !file.exists()) { "无法移除字体" }
            mutable.update { snapshot ->
                val aliases = snapshot.options.aliases.filterValues { it != "user/${font.fileName}" }
                snapshot.copy(fonts = snapshot.fonts - font, options = snapshot.options.copy(aliases = aliases))
            }
        }
    }

    fun sourceTask(
        title: String, source: String, request: JSONObject, cookie: String, agent: String,
        complete: (JSONObject, List<Book>) -> Unit,
    ) {
        val operation = request.getString("operation")
        perform(title, operation in setOf("convert", "unlock")) { job ->
            storage.work { folder ->
                val response = engine.execute(request, folder, job.callbacks, cookie, agent)
                val books = response.optJSONArray("outputs")?.strings().orEmpty().map { name ->
                    require(File(name).name == name && name.endsWith(".epub")) { "生成的文件名无效" }
                    job.publish(folder.resolve(name), name, source)
                }
                if (response.has("partialDetails")) notice("部分完成，已保存 ${books.size} 本。${response.optString("partialDetails")}")
                else if (books.isNotEmpty()) notice("已生成 ${books.size} 本 EPUB，已加入书架")
                complete(response, books)
            }
        }
    }

    companion object {
        private val chapterPattern = Regex("""(Reading|Preparing) chapter (\d+)/(\d+)""")
    }
}

private fun Exception.userMessage(): String = when (this) {
    is SecurityException -> "文件访问授权已失效，请重新选择"
    is java.io.FileNotFoundException -> "文件不存在或无法访问，请重新选择"
    is java.util.zip.ZipException -> "压缩包损坏，无法识别为 EPUB"
    else -> message?.lineSequence()?.firstOrNull()?.take(200) ?: "操作失败，请重试"
}
