package com.toyro7356.kindleepubfixer.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.toyro7356.kindleepubfixer.Library
import com.toyro7356.kindleepubfixer.R
import com.toyro7356.kindleepubfixer.model.Book
import com.toyro7356.kindleepubfixer.model.LibraryState
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

private val date = DateTimeFormatter.ofPattern("MM 月 dd 日 HH:mm")

@Composable
fun ShelfPage(
    state: LibraryState, library: Library, onDetails: (String) -> Unit, onOpen: (Book) -> Unit,
    onShare: (List<Book>) -> Unit, onRepair: () -> Unit,
) {
    var query by rememberSaveable { mutableStateOf("") }
    var selection by remember { mutableStateOf(emptySet<String>()) }
    var confirm by remember { mutableStateOf(false) }
    val filtered = remember(state.books, query) {
        state.books.filter { it.name.contains(query.trim(), true) || it.source.contains(query.trim(), true) }
    }
    val chosen = remember(state.books, selection) { state.books.filter { it.id in selection } }
    fun toggle(id: String) {
        selection = if (id in selection) selection - id else selection + id
    }
    BackHandler(chosen.isNotEmpty()) { selection = emptySet() }
    if (confirm) {
        ConfirmRemoval("移除 ${chosen.size} 本书？", "只删除应用内的副本和处理记录，原书和另存的文件会保留。",
            dismiss = { confirm = false }) {
            library.delete(selection)
            selection = emptySet()
            confirm = false
        }
    }
    Column(Modifier.fillMaxSize()) {
        if (chosen.isNotEmpty()) {
            Row(Modifier.fillMaxWidth().padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = { selection = emptySet() }) { Mark(R.drawable.ic_close, "退出多选") }
                Text("已选 ${chosen.size} 本", Modifier.weight(1f), style = MaterialTheme.typography.titleMedium)
                TextButton(onClick = { selection = filtered.map { it.id }.toSet() }) { Text("全选") }
                IconButton(onClick = { onShare(chosen) }) { Mark(R.drawable.ic_share, "分享所选") }
                IconButton(onClick = { confirm = true }, enabled = !state.busy) { Mark(R.drawable.ic_delete, "移除所选") }
            }
        }
        LazyVerticalGrid(
            columns = GridCells.Adaptive(320.dp), contentPadding = PagePadding,
            horizontalArrangement = Arrangement.spacedBy(12.dp), verticalArrangement = Gaps,
        ) {
            item(span = { GridItemSpan(maxLineSpan) }) {
                Heading("书架", if (state.books.isEmpty()) "修复和转制的 EPUB 会保存在这里"
                    else "共 ${state.books.size} 本 · ${fileSize(state.books.sumOf { it.size })}")
            }
            if (state.books.isEmpty()) {
                item(span = { GridItemSpan(maxLineSpan) }) {
                    Panel {
                        Column(Modifier.fillMaxWidth().padding(vertical = 22.dp),
                            horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Gaps) {
                            Avatar(112.dp)
                            Text("书架还是空的", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                            Hint("先修复一本书，或从网页转制小说")
                            FilledTonalButton(onClick = onRepair) { Text("去修复") }
                        }
                    }
                }
            } else {
                item(span = { GridItemSpan(maxLineSpan) }) {
                    OutlinedTextField(
                        value = query, onValueChange = { query = it }, singleLine = true,
                        modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(28.dp),
                        placeholder = { Text("搜索书名或书源") },
                        leadingIcon = { Mark(R.drawable.ic_search) },
                        trailingIcon = {
                            if (query.isNotEmpty()) IconButton(onClick = { query = "" }) { Mark(R.drawable.ic_close, "清空搜索") }
                        },
                    )
                }
                if (filtered.isEmpty()) item { Hint("没有找到匹配的书籍") }
                items(filtered, key = { it.id }) { book ->
                    BookCard(
                        book, book.id in selection, chosen.isNotEmpty(), toggle = { toggle(book.id) },
                        details = { onDetails(book.id) }, open = { onOpen(book) }, share = { onShare(listOf(book)) },
                    )
                }
            }
        }
    }
}

@Composable
private fun BookCard(
    book: Book, checked: Boolean, selecting: Boolean, toggle: () -> Unit,
    details: () -> Unit, open: () -> Unit, share: () -> Unit,
) {
    val colors = MaterialTheme.colorScheme
    Surface(color = if (checked) colors.secondaryContainer else colors.surfaceContainerLowest,
        shape = RoundedCornerShape(22.dp)) {
        Column(
            Modifier.combinedClickable(onClick = if (selecting) toggle else details,
                onLongClickLabel = "选择书籍", onLongClick = toggle).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                BadgeIcon(R.drawable.ic_openbook, book.source == "轻之国度" || book.source == "Masiro")
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(book.name.removeSuffix(".epub"), style = MaterialTheme.typography.titleMedium,
                        maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Hint("${book.source} · ${fileSize(book.size)}", lines = 1)
                }
                if (selecting) Checkbox(checked, onCheckedChange = null)
            }
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text(date.format(Instant.ofEpochMilli(book.date).atZone(ZoneId.systemDefault())),
                    modifier = Modifier.weight(1f), color = colors.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
                if (!selecting) {
                    TextButton(onClick = open) { Text("打开") }
                    IconButton(onClick = share) { Mark(R.drawable.ic_share, "分享 ${book.name}", tint = colors.primary) }
                }
            }
        }
    }
}

@Composable
fun BookDialog(
    book: Book, busy: Boolean, onDismiss: () -> Unit, onOpen: () -> Unit,
    onShare: () -> Unit, onSave: () -> Unit, onRemove: () -> Unit,
) {
    var confirm by remember { mutableStateOf(false) }
    var logs by remember { mutableStateOf(false) }
    if (confirm) {
        ConfirmRemoval("从书架移除？", "只移除应用内的副本，原书与已导出的文件会保留。",
            dismiss = { confirm = false }, onConfirm = onRemove)
        return
    }
    if (logs) {
        LogDialog(book.logs, "处理日志") { logs = false }
        return
    }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(book.name, style = MaterialTheme.typography.titleLarge, maxLines = 3, overflow = TextOverflow.Ellipsis) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Hint("${book.source} · ${fileSize(book.size)}")
                if (book.saved.isNotBlank()) Hint("已导出 ${book.saved}")
                PrimaryAction("打开 EPUB", R.drawable.ic_openbook, onClick = onOpen)
                DetailRow(R.drawable.ic_share, "分享", "发送到 Kindle 或其他应用", onClick = onShare)
                DetailRow(R.drawable.ic_save, "另存为", "保存到设备或云端", !busy, onSave)
                DetailRow(R.drawable.ic_log, "处理日志", "${book.logs.size} 条记录") { logs = true }
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text("完成") } },
        dismissButton = {
            TextButton(onClick = { confirm = true }, enabled = !busy) {
                Text("移除", color = MaterialTheme.colorScheme.error)
            }
        },
    )
}
