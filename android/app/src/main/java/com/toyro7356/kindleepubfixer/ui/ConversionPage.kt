package com.toyro7356.kindleepubfixer.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.net.toUri
import com.toyro7356.kindleepubfixer.*
import com.toyro7356.kindleepubfixer.R
import com.toyro7356.kindleepubfixer.model.LibraryState

@Composable
fun ConversionPage(
    state: ConversionState, libraryState: LibraryState, controller: Conversion, library: Library,
    onLogin: (Source) -> Unit, onDetails: (String) -> Unit, onStart: () -> Unit, onLogs: () -> Unit,
) {
    val idle = !libraryState.busy
    val source = state.source
    val current = state.catalog
    val resources = current?.resources
    var showChapters by rememberSaveable(state.input) { mutableStateOf(false) }
    if (showChapters && current != null) ChapterDialog(state, controller) { showChapters = false }
    state.quote?.let { quote ->
        Quotation(quote, state, onCancel = controller::dismissQuote, onApprove = { onStart(); controller.confirm() })
    }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PagePadding, verticalArrangement = Gaps) {
        item("heading") {
            Heading("网页转制", "将小说、插图和目录保存为 EPUB") {
                if (libraryState.logs.isNotEmpty()) IconButton(onClick = onLogs) { Mark(R.drawable.ic_log, "任务日志") }
            }
        }
        item("source") {
            Panel {
                ChoicePicker(Source.entries, source, Source::title, idle) { controller.choose(it) }
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Mark(R.drawable.ic_person, tint = MaterialTheme.colorScheme.primary)
                    Spacer(Modifier.width(8.dp))
                    val loggedIn = source in state.sessions
                    val status = when {
                        loggedIn && source == Source.LIGHT -> "已验证登录"
                        loggedIn -> "使用站内登录状态"
                        source == Source.MASIRO -> "需先登录"
                        else -> "访客模式"
                    }
                    Hint(status, Modifier.weight(1f))
                    TextButton(onClick = { onLogin(source) }, enabled = idle) {
                        Text(if (loggedIn) "重新登录" else "网页登录")
                    }
                }
                OutlinedTextField(
                    value = state.input, onValueChange = controller::address,
                    label = { Text(if (state.search) "书名或关键词" else "书籍地址或编号") },
                    keyboardOptions = KeyboardOptions(keyboardType = if (state.search) KeyboardType.Text else KeyboardType.Uri),
                    singleLine = true, modifier = Modifier.fillMaxWidth(), enabled = idle, shape = RoundedCornerShape(16.dp),
                    placeholder = { Text(if (state.search) "输入书名" else source.home + source.example, maxLines = 1) },
                    trailingIcon = {
                        if (state.input.isNotEmpty()) IconButton(onClick = { controller.address("") }, enabled = idle) {
                            Mark(R.drawable.ic_close, "清空输入")
                        }
                    },
                )
                PrimaryAction(if (state.search) "搜索小说" else "读取目录",
                    if (state.search) R.drawable.ic_search else R.drawable.ic_log, enabled = idle && state.input.isNotBlank()) {
                    controller.request(if (state.search) "search" else "catalog")
                }
                if (source == Source.ESJ) {
                    TextButton(onClick = { controller.choose(source, search = !state.search) },
                        modifier = Modifier.align(Alignment.CenterHorizontally), enabled = idle) {
                        Text(if (state.search) "改用书籍地址" else "按书名搜索")
                    }
                }
            }
        }
        if (state.search) {
            state.hits?.let { hits ->
                item("pagination") {
                    SectionTitle("第 ${state.page} 页") {
                        TextButton(onClick = { controller.searchPage(-1) }, enabled = idle && state.page > 1) { Text("上一页") }
                        TextButton(onClick = { controller.searchPage(1) }, enabled = idle && hits.isNotEmpty()) { Text("下一页") }
                    }
                }
                if (hits.isEmpty()) item { Hint("没有找到结果，请更换关键词或返回上一页。") }
                items(hits, contentType = { "match" }) { hit ->
                    Panel {
                        DetailRow(R.drawable.ic_openbook, hit.title,
                            listOf(hit.author, hit.latest).filter(String::isNotBlank).joinToString(" · "), idle) {
                            controller.choose(source, hit.url)
                            controller.request("catalog")
                        }
                    }
                }
            }
        }
        if (current == null && !state.search) item("help") {
            Panel(color = MaterialTheme.colorScheme.surfaceContainer) {
                SectionTitle("转制说明")
                Hint(when (source) {
                    Source.ESJ -> "输入详情页地址，或按书名搜索。可以选取部分章节，书中的插图和特殊字体会随书打包。"
                    Source.MASIRO -> "登录后输入详情页地址或小说编号。默认跳过标价章节，解锁前可以查询总价和余额。"
                    Source.LIGHT -> "读取目录后可按卷导出、合并或设置卷首。资源帖会列出原站已开放的下载链接。"
                })
                Hint("请仅转制你有权使用的内容。")
            }
        }
        if (current != null) {
            if (current.title.isNotBlank() || resources == null) item("book") {
                Panel {
                    Text(current.originalTitle, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
                    Hint(listOf(current.author, "${current.count} 章").filter(String::isNotBlank).joinToString(" · "))
                    if (resources == null) {
                        OutlinedTextField(value = state.exportTitle, singleLine = true, enabled = idle,
                            modifier = Modifier.fillMaxWidth(), label = { Text("导出书名") },
                            onValueChange = { title -> controller.edit { it.copy(titleOverride = title) } })
                        if (state.titleOverride != null) TextButton(enabled = idle,
                            onClick = { controller.edit { it.copy(titleOverride = null) } }) {
                            Text("恢复建议书名 · ${current.title}")
                        }
                        if (current.evidence.isNotBlank()) Hint(current.evidence, lines = 5)
                        current.conflicts.forEach { Hint(it, lines = 4) }
                    }
                    if (current.description.isNotBlank()) Hint(current.description, lines = 4)
                    if (current.chapters.isNotEmpty()) {
                        OutlinedButton(onClick = { showChapters = true },
                            enabled = idle && (current.volumes.isEmpty() || state.volumes.isNotEmpty())) {
                            Text("浏览所选章节并设置范围")
                        }
                    }
                }
            }
            if (resources != null) {
                item("posts") {
                    SectionTitle("EPUB 资源 · ${resources.size}")
                    Hint("下载链接在浏览器中打开，下载后可以回到修复页导入。")
                }
                if (resources.isEmpty()) item { Hint("书源未提供资源帖") }
                items(resources, contentType = { "post" }) { post ->
                    ResourceCard(post, post.id in state.resources, idle, library::notice) {
                        controller.edit { old -> old.copy(resources = old.resources.toggle(post.id)) }
                    }
                }
                if (resources.any { it.access == "coin" }) item("unlock") {
                    PrimaryAction("查询解锁费用 · ${state.resources.size} 项", R.drawable.ic_lock,
                        enabled = idle && state.resources.isNotEmpty()) { controller.request("quote") }
                }
            } else {
                if (current.volumes.isNotEmpty()) {
                    item("volumes") {
                        SectionTitle("已选 ${state.volumes.size} / ${current.volumes.size} 卷") {
                            TextButton(onClick = { controller.edit { old ->
                                old.copy(volumes = current.volumes.map { it.id }.toSet())
                            } }, enabled = idle) { Text("全选") }
                            TextButton(onClick = { controller.edit { it.copy(volumes = emptySet()) } }, enabled = idle) {
                                Text("清空")
                            }
                        }
                    }
                    items(current.volumes, key = { "volume:${it.id}" }, contentType = { "volume" }) { volume ->
                        VolumeCard(volume, state, controller, idle)
                    }
                }
                item("range") {
                    Panel {
                        SectionTitle("章节范围")
                        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            RangeInput("起始章节", state.start, Modifier.weight(1f), idle) { value ->
                                controller.edit { it.copy(start = value) }
                            }
                            RangeInput("结束章节", state.end, Modifier.weight(1f), idle) { value ->
                                controller.edit { it.copy(end = value) }
                            }
                        }
                        val rangeError = state.rangeError
                        if (rangeError != null) Text(rangeError, color = MaterialTheme.colorScheme.error)
                        else Hint(if (state.split) "范围分别应用到每卷，留空则导出全卷。" else "从所选内容的第 1 章开始计数，留空则导出全部可读章节。")
                        if (current.volumes.isNotEmpty()) {
                            ToggleRow("按卷独立导出", "关闭后合并为一本 EPUB", state.split, idle) { value ->
                                controller.edit { it.copy(split = value) }
                            }
                        }
                    }
                }
                item("build") {
                    val ready = idle && state.rangeError == null && state.namingError == null &&
                        (current.volumes.isEmpty() || state.volumes.isNotEmpty())
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        val selected = state.selectedVolumes
                        val names = selected.map { state.fullLabel(it).lowercase() }
                        state.namingError?.let { Text(it, color = MaterialTheme.colorScheme.error) }
                        if (names.distinct().size < names.size) Hint("所选卷名重复，导出时将自动追加 (2)、(3) 等序号。")
                        if (state.split || selected.size == 1) {
                            val first = selected.firstOrNull()
                            if (first != null) {
                                val title = listOf(state.exportTitle.trim(), state.fullLabel(first)).filter(String::isNotBlank).joinToString(" ")
                                Hint("首本书名 · $title", lines = 3)
                            }
                        } else if (selected.size > 1) Hint("合并为一本 EPUB，卷名将显示在目录中。")
                        PrimaryAction("转制可读章节", R.drawable.ic_openbook, enabled = ready) {
                            onStart()
                            controller.request("convert")
                        }
                        if (source != Source.ESJ) {
                            OutlinedButton(onClick = { controller.request("quote") },
                                enabled = ready, modifier = Modifier.fillMaxWidth().heightIn(min = 50.dp)) {
                                Mark(R.drawable.ic_lock, size = 18.dp)
                                Spacer(Modifier.width(8.dp))
                                Text("查询付费章节费用")
                            }
                        }
                    }
                }
            }
        }
        val outputs = state.outputs.filter { output -> libraryState.books.any { it.id == output.id } }
        if (outputs.isNotEmpty()) item("output") {
            SectionTitle(if (state.partialDetails.isEmpty()) "转制完成" else "部分完成 · ${state.partialDetails}")
        }
        items(outputs, key = { it.id }) { book ->
            Panel { DetailRow(R.drawable.ic_done, book.name, "查看文件与日志") { onDetails(book.id) } }
        }
    }
}

private fun Set<String>.toggle(id: String) = if (id in this) this - id else this + id

@Composable
private fun RangeInput(label: String, text: String, modifier: Modifier, idle: Boolean, change: (String) -> Unit) {
    OutlinedTextField(
        value = text, onValueChange = { value -> change(value.filter { it in '0'..'9' }.take(7)) },
        modifier = modifier, enabled = idle, label = { Text(label) }, singleLine = true,
        shape = RoundedCornerShape(14.dp), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
    )
}

@Composable
private fun ChapterDialog(state: ConversionState, controller: Conversion, dismiss: () -> Unit) {
    val chapters = remember(state) { state.positions() }
    var first by remember { mutableIntStateOf(0) }
    AlertDialog(
        onDismissRequest = dismiss, title = { Text(if (first == 0) "选择起始章节" else "选择结束章节") },
        text = {
            LazyColumn(Modifier.fillMaxWidth().heightIn(max = 430.dp)) {
                if (state.split) item { Hint("所选范围会分别应用到每卷。") }
                items(chapters) { (chapter, number, volume) ->
                    val selected = if (first > 0) first == number
                        else number in (state.start.toIntOrNull() ?: 1)..(state.end.toIntOrNull() ?: chapters.size)
                    Row(Modifier.fillMaxWidth().clickable {
                        if (first == 0) first = number
                        else {
                            controller.edit { it.copy(start = minOf(first, number).toString(), end = maxOf(first, number).toString()) }
                            dismiss()
                        }
                    }.heightIn(min = 54.dp).padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(number.toString(), color = MaterialTheme.colorScheme.primary)
                        Column(Modifier.weight(1f)) {
                            if (volume.isNotEmpty()) Hint(volume)
                            Text(chapter.title, maxLines = 3, overflow = TextOverflow.Ellipsis)
                        }
                        if (chapter.cost > 0) Text("${chapter.cost} 币", color = MaterialTheme.colorScheme.tertiary)
                        if (selected) Mark(R.drawable.ic_done, size = 16.dp, tint = MaterialTheme.colorScheme.primary)
                    }
                }
            }
        },
        dismissButton = { TextButton(onClick = dismiss) { Text("取消") } },
        confirmButton = { TextButton(onClick = { controller.edit { it.copy(start = "", end = "") }; dismiss() }) { Text("全部章节") } },
    )
}

@Composable
private fun VolumeCard(volume: Volume, state: ConversionState, controller: Conversion, idle: Boolean) {
    val selected = volume.id in state.volumes
    Panel {
        Row(Modifier.fillMaxWidth().toggleable(selected, enabled = idle, role = Role.Checkbox) {
            controller.edit { it.copy(volumes = it.volumes.toggle(volume.id)) }
        }.heightIn(min = 48.dp), horizontalArrangement = Arrangement.spacedBy(10.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Checkbox(selected, onCheckedChange = null, enabled = idle)
            Text(volume.fullTitle, Modifier.weight(1f), style = MaterialTheme.typography.titleMedium)
            Hint("${volume.count} 章")
        }
        if (selected) {
            OutlinedTextField(
                value = state.label(volume), label = { Text("导出卷名") }, singleLine = true,
                modifier = Modifier.fillMaxWidth(), enabled = idle,
                onValueChange = { label ->
                    controller.edit { it.copy(volumeTitles = it.volumeTitles + (volume.id to label)) }
                },
            )
            if (volume.id in state.volumeTitles) TextButton(enabled = idle, onClick = {
                controller.edit { it.copy(volumeTitles = it.volumeTitles - volume.id) }
            }) { Text("恢复建议卷名 · ${volume.label.ifBlank { "留空" }}") }
            if (volume.evidence.isNotBlank()) Hint(volume.evidence, lines = 5)
            val first = volume.first.ifBlank { "未获取标题" }
            Hint("首章 · $first")
        }
        if (selected && state.source == Source.LIGHT) {
            val choice = state.overrides[volume.id]
            Hint("卷首 · ${volume.frontEvidence}。用作卷首时会提取封面和简介。", lines = 5)
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf(null to "自动", true to "首章作卷首", false to "站点资料").forEach { (value, label) ->
                    FilterChip(selected = choice == value, enabled = idle, onClick = {
                        controller.edit { old ->
                            old.copy(overrides = if (value == null) old.overrides - volume.id else old.overrides + (volume.id to value))
                        }
                    }, label = { Text(label) })
                }
            }
        }
    }
}

@Composable
private fun ResourceCard(post: ResourcePost, selected: Boolean, idle: Boolean, notice: (String) -> Unit, toggle: () -> Unit) {
    val context = LocalContext.current
    Panel {
        Text(post.title, style = MaterialTheme.typography.titleMedium)
        Hint(post.volume)
        if (post.access == "coin") {
            Row(Modifier.fillMaxWidth().toggleable(selected, idle, role = Role.Checkbox) { toggle() }
                .heightIn(min = 48.dp), verticalAlignment = Alignment.CenterVertically) {
                Checkbox(selected, null, enabled = idle)
                Spacer(Modifier.width(10.dp))
                Text("选择解锁 · ${post.cost} 轻币")
            }
        } else if (post.links.isEmpty()) Hint(if (post.access == "open") "未发现下载链接" else "需在原站确认访问条件")
        post.links.forEach { (label, url) ->
            DetailRow(R.drawable.ic_external, label, url.toUri().host.orEmpty()) {
                context.openWebsite(url, notice)
            }
        }
        TextButton(onClick = { context.openWebsite(post.reader, notice) }) { Text("查看原帖") }
    }
}

@Composable
private fun Quotation(quote: Quote, state: ConversionState, onCancel: () -> Unit, onApprove: () -> Unit) {
    val unit = if (state.source == Source.LIGHT) "轻币" else "金币"
    AlertDialog(
        onDismissRequest = onCancel, title = { Text(if (quote.payable) "确认解锁费用" else "费用查询") },
        text = {
            Column(verticalArrangement = Gaps) {
                Hint("${state.source.title} · ${state.catalog?.title?.ifBlank { state.input } ?: state.input}")
                Text("${quote.count} 项，合计 ${quote.cost} $unit", style = MaterialTheme.typography.titleMedium)
                Text("余额 · ${quote.balance?.let { "$it $unit" } ?: "未知"}")
                Hint(when {
                    !quote.loggedIn -> "请先登录书源。"
                    quote.count == 0 || quote.cost == 0 -> "没有需要付费的项目。"
                    !quote.payable -> "账户余额不足。"
                    else -> "将使用书源账户扣款。费用变化需重新确认，取消任务不会撤销已完成的购买。"
                })
            }
        },
        confirmButton = {
            if (quote.payable) Button(onClick = onApprove) { Text("确认支付 ${quote.cost} $unit") }
            else TextButton(onClick = onCancel) { Text("关闭") }
        },
        dismissButton = { if (quote.payable) TextButton(onClick = onCancel) { Text("取消") } },
    )
}
