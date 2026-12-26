package com.toyro7356.kindleepubfixer

import android.webkit.CookieManager
import com.toyro7356.kindleepubfixer.model.Book
import java.net.URI
import java.util.Locale
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import org.json.JSONArray
import org.json.JSONObject

enum class Source(
    val key: String,
    val title: String,
    val home: String,
    val login: String,
    val example: String,
    private val hosts: Set<String>,
) {
    ESJ("esjzone", "ESJZone", "https://www.esjzone.cc", "/my/profile.html", "/detail/123.html",
        setOf("esjzone.cc", "www.esjzone.cc", "esjzone.one", "www.esjzone.one")),
    MASIRO("masiro", "Masiro", "https://masiro.me", "/admin", "/admin/novelView?novel_id=123",
        setOf("masiro.me", "www.masiro.me", "masi.ro", "www.masi.ro")),
    LIGHT("lightnovel", "轻之国度", "https://www.lightnovel.fun", "/", "/cn/book/123",
        setOf("lightnovel.fun", "www.lightnovel.fun"));

    fun owns(address: String): Boolean = runCatching {
        val url = URI(address)
        url.scheme == "https" && url.host?.lowercase(Locale.ROOT) in hosts &&
            url.rawUserInfo == null && url.port in setOf(-1, 443)
    }.getOrDefault(false)

    fun bookUrl(input: String): String {
        val value = input.trim().substringBefore('#')
        if (value.isNotEmpty() && value.all { it in '0'..'9' }) return home + example.replace("123", value)
        return value.replaceFirst(Regex("^http://", RegexOption.IGNORE_CASE), "https://")
    }

    fun accepts(input: String): Boolean {
        val value = bookUrl(input)
        if (!owns(value)) return false
        val url = URI(value)
        return when (this) {
            ESJ -> Regex("""/detail/[^/]+/?""").matches(url.path)
            MASIRO -> url.path.trimEnd('/').equals("/admin/novelView", true) &&
                url.query.orEmpty().split('&').any { it.matches(Regex("""novel_id=\d+""")) }
            LIGHT -> Regex("""/(cn/)?book/\d+/?""").matches(url.path)
        }
    }
}

data class SearchHit(val title: String, val author: String, val url: String, val latest: String)
data class Chapter(val title: String, val cost: Int, val volumeId: String = "")
data class ChapterPosition(val chapter: Chapter, val number: Int, val volume: String)
data class Volume(
    val id: String, val title: String, val count: Int, val first: String, val detection: String,
    val label: String = "", val evidence: String = "", val frontEvidence: String = "", val parents: String = "",
) {
    val detected: Boolean get() = detection == "title" || detection == "summary"
    val fullTitle get() = listOf(parents, title).filter(String::isNotBlank).joinToString(" › ")
}

data class ResourcePost(
    val id: String,
    val title: String,
    val volume: String,
    val reader: String,
    val access: String,
    val cost: Int,
    val links: List<Pair<String, String>>,
)

data class Catalog(
    val title: String,
    val author: String,
    val description: String,
    val chapters: List<Chapter>,
    val volumes: List<Volume>,
    val resources: List<ResourcePost>?,
    val originalTitle: String = title,
    val evidence: String = "",
    val conflicts: List<String> = emptyList(),
    val count: Int = chapters.size,
)

data class Quote(val count: Int, val cost: Int, val balance: Int?, val loggedIn: Boolean, val resources: Boolean) {
    val payable get() = loggedIn && count > 0 && cost > 0 && (balance == null || cost <= balance)
}

data class ConversionState(
    val source: Source = Source.ESJ,
    val input: String = "",
    val start: String = "",
    val end: String = "",
    val search: Boolean = false,
    val page: Int = 1,
    val hits: List<SearchHit>? = null,
    val catalog: Catalog? = null,
    val volumes: Set<String> = emptySet(),
    val overrides: Map<String, Boolean> = emptyMap(),
    val titleOverride: String? = null,
    val volumeTitles: Map<String, String> = emptyMap(),
    val resources: Set<String> = emptySet(),
    val split: Boolean = false,
    val sessions: Set<Source> = emptySet(),
    val quote: Quote? = null,
    val outputs: List<Book> = emptyList(),
    val partialDetails: String = "",
) {
    fun label(volume: Volume) = volumeTitles[volume.id] ?: volume.label

    fun fullLabel(volume: Volume): String {
        val name = label(volume).trim()
        return if (volume.parents.isBlank() || name.isBlank()) name else volume.parents.replace(" › ", " ") + " " + name
    }

    val exportTitle get() = titleOverride ?: catalog?.title.orEmpty()

    val selectedVolumes get() = catalog?.volumes.orEmpty().filter { it.id in volumes }

    val namingError get() = when {
        catalog != null && exportTitle.isBlank() -> "请填写导出书名"
        volumes.size > 1 && selectedVolumes.any { label(it).isBlank() } -> "同时选择多卷时，请填写每卷的卷名"
        else -> null
    }

    fun positions(): List<ChapterPosition> {
        val current = catalog ?: return emptyList()
        val selected = selectedVolumes.associateBy { it.id }
        val numbers = mutableMapOf<String, Int>()
        return current.chapters.mapNotNull { chapter ->
            val volume = selected[chapter.volumeId]
            if (current.volumes.isNotEmpty() && volume == null) return@mapNotNull null
            val group = if (split) chapter.volumeId else ""
            val number = (numbers[group] ?: 0) + 1
            numbers[group] = number
            ChapterPosition(chapter, number, volume?.fullTitle.orEmpty())
        }
    }

    val rangeError get() = when {
        start.isNotEmpty() && start.toIntOrNull()?.let { it > 0 } != true -> "起始章节应为正整数"
        end.isNotEmpty() && end.toIntOrNull()?.let { it > 0 } != true -> "结束章节应为正整数"
        start.isNotEmpty() && end.isNotEmpty() && start.toInt() > end.toInt() -> "结束章节不能早于起始章节"
        else -> null
    }

    fun payload(operation: String, approval: Quote? = null): JSONObject {
        val resourcesMode = resources.isNotEmpty()
        return JSONObject().apply {
            put("operation", operation)
            put("source", source.key)
            if (operation == "search") {
                put("keyword", input.trim())
                put("page", page)
            } else if (operation != "session") {
                require(source.accepts(input)) { "请输入正确的 ${source.title} 书籍地址或编号" }
                put("url", source.bookUrl(input))
                if (operation != "catalog") {
                    if (!resourcesMode) {
                        require(rangeError == null) { rangeError.orEmpty() }
                        require(namingError == null) { namingError.orEmpty() }
                        if (catalog?.volumes?.isNotEmpty() == true) require(volumes.isNotEmpty()) { "请至少选择一卷" }
                        put("start", start.toIntOrNull())
                        put("end", end.toIntOrNull())
                        put("volumes", JSONArray(volumes.toList()))
                        put("title", exportTitle.trim())
                        put("volume_titles", JSONObject(volumeTitles.filterKeys { it in volumes }))
                        put("overrides", JSONObject(overrides.filterKeys { it in volumes }))
                        put("split", split)
                    } else {
                        put("resources", JSONArray(resources.toList()))
                    }
                }
            }
            if (approval != null) {
                require(approval.payable && approval == quote && resourcesMode == approval.resources)
                put("approval", JSONObject().put("total_cost", approval.cost).put("chapter_count", approval.count))
            }
        }
    }
}

private inline fun <T> JSONArray?.entries(read: (JSONObject) -> T): List<T> {
    if (this == null) return emptyList()
    return List(length()) { read(getJSONObject(it)) }
}

internal fun readCatalog(data: JSONObject) = Catalog(
    data.optString("title"), data.optString("author"), data.optString("description"),
    data.optJSONArray("chapters").entries { Chapter(it.getString("title"), it.optInt("cost"), it.optString("volume_id")) },
    data.optJSONArray("volumes").entries {
        Volume(it.getString("id"), it.getString("title"), it.optInt("chapter_count"), it.optString("first_chapter_title"),
            it.optString("front_matter_detection"), it.optString("export_label"),
            it.optJSONObject("recognition")?.optString("summary").orEmpty(),
            it.optJSONObject("front_matter_recognition")?.optString("summary").orEmpty(),
            it.optJSONArray("ancestors").entries { parent -> parent.getString("title") }.joinToString(" › "))
    },
    data.optJSONArray("resources")?.entries { post ->
        val links = post.getJSONArray("links")
        ResourcePost(post.getString("chapter_id"), post.getString("chapter_title"),
            post.getString("volume_title"), post.getString("reader_url"), post.getString("access"),
            post.optInt("coin_price"), List(links.length()) {
                val pair = links.getJSONArray(it)
                pair.getString(0) to pair.getString(1)
            })
    },
    data.optString("original_title", data.optString("title")),
    data.optJSONObject("recognition")?.optString("summary").orEmpty(),
    data.optJSONArray("conflicts")?.let { list -> List(list.length()) { list.getString(it) } }.orEmpty(),
    data.optInt("chapter_count"),
)

class Conversion(private val library: Library) {
    private val mutable = MutableStateFlow(ConversionState())
    val state = mutable.asStateFlow()
    private var userAgent = ""

    fun edit(transform: (ConversionState) -> ConversionState) {
        if (library.state.value.busy) return
        mutable.update { old -> transform(old).copy(quote = null, outputs = emptyList()) }
    }

    fun choose(source: Source, input: String = "", search: Boolean = false) {
        edit { ConversionState(source = source, input = input, sessions = it.sessions, search = search) }
    }

    fun address(text: String) {
        edit { it.copy(input = text.take(2048), catalog = null, hits = null, page = 1,
            volumes = emptySet(), overrides = emptyMap(), resources = emptySet(), split = false,
            titleOverride = null, volumeTitles = emptyMap()) }
    }

    fun session(source: Source, agent: String) {
        if (source != state.value.source) return
        userAgent = agent
        mutable.update {
            it.copy(
                sessions = if (source == Source.LIGHT) it.sessions - source else it.sessions + source,
                quote = null, catalog = null, resources = emptySet(), volumes = emptySet(),
                overrides = emptyMap(), outputs = emptyList(), split = false,
            )
        }
        if (source == Source.LIGHT) request("session")
        else library.notice("已启用 ${source.title} 的站内登录状态")
    }

    fun clearSessions() {
        CookieManager.getInstance().removeAllCookies {
            mutable.update { ConversionState(source = it.source, input = it.input) }
            library.notice("已清除书源登录状态")
        }
        android.webkit.WebStorage.getInstance().deleteAllData()
        userAgent = ""
    }

    fun dismissQuote() = mutable.update { it.copy(quote = null) }

    fun searchPage(offset: Int) {
        edit { it.copy(page = maxOf(1, it.page + offset), hits = null) }
        request("search")
    }

    fun confirm() {
        val quote = state.value.quote ?: return
        if (!quote.payable) return
        request(if (quote.resources) "unlock" else "convert", quote)
    }

    fun request(operation: String, approval: Quote? = null) {
        if (library.state.value.busy) return
        val current = state.value
        val source = current.source
        val request = try {
            current.payload(operation, approval)
        } catch (failure: IllegalArgumentException) {
            library.notice(failure.message ?: "请检查输入")
            return
        }
        val session = if (source in current.sessions || operation == "session") {
            val url = source.bookUrl(current.input).takeIf { source.owns(it) } ?: (source.home + source.login)
            CookieManager.getInstance().getCookie(url).orEmpty()
        } else ""
        if ((source == Source.MASIRO || operation == "session" || approval != null) && session.isEmpty()) {
            mutable.update { it.copy(sessions = it.sessions - source, quote = null) }
            library.notice("请先登录 ${source.title}")
            return
        }
        if (approval != null) dismissQuote()
        val title = when (operation) {
            "search" -> "搜索 ESJZone"
            "catalog" -> "读取目录"
            "session" -> "验证登录"
            "quote" -> "查询费用"
            "unlock" -> "解锁资源"
            else -> "转制 ${source.title}"
        }
        library.sourceTask(title, source.title, request, session, userAgent) { data, books ->
            when (operation) {
                "session" -> {
                    val valid = data.optBoolean("logged_in")
                    if (valid) mutable.update { it.copy(sessions = it.sessions + source) }
                    library.notice(if (valid) "轻之国度登录验证通过" else "登录状态无效，请重新登录")
                }
                "search" -> mutable.update { snapshot ->
                    snapshot.copy(hits = data.getJSONArray("results").entries {
                        SearchHit(it.getString("title"), it.optString("author"), it.getString("url"), it.optString("latest_chapter"))
                    })
                }
                "catalog", "unlock" -> {
                    val catalog = readCatalog(data)
                    val ids = catalog.volumes.map { it.id }.toSet()
                    mutable.update { it.copy(catalog = catalog, resources = emptySet(), quote = null,
                        volumes = ids, overrides = emptyMap(), split = it.split && ids.size > 1,
                        volumeTitles = it.volumeTitles.filterKeys { id -> id in ids }) }
                }
                "quote" -> mutable.update { it.copy(quote = Quote(data.getInt("chapter_count"), data.getInt("total_cost"),
                    if (data.isNull("account_balance")) null else data.getInt("account_balance"),
                    data.optBoolean("logged_in", true), current.resources.isNotEmpty())) }
                else -> mutable.update { it.copy(outputs = books, partialDetails = data.optString("partialDetails")) }
            }
        }
    }
}
