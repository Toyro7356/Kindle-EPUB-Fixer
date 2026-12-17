package com.toyro7356.kindleepubfixer.ui

import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.toyro7356.kindleepubfixer.Library
import com.toyro7356.kindleepubfixer.R
import com.toyro7356.kindleepubfixer.model.*

@Composable
fun RepairPage(
    state: LibraryState, library: Library, onPick: () -> Unit, onRepair: (String?) -> Unit,
    onDetails: (String) -> Unit, onLogs: () -> Unit, onSettings: () -> Unit, onShelf: () -> Unit,
) {
    val empty = state.items.isEmpty()
    val options = state.options
    val completed = remember(state.items) { state.items.count { it.status == EpubStatus.COMPLETED } }
    Column(Modifier.fillMaxSize()) {
        LazyColumn(Modifier.weight(1f), contentPadding = PagePadding, verticalArrangement = Gaps) {
            item("heading") {
                Heading("修复 EPUB", "Kindle EPUB Fixer") {
                    if (empty) Avatar(54.dp)
                    else FilledTonalIconButton(onClick = onPick, enabled = !state.busy) {
                        Mark(R.drawable.ic_plus, "继续添加 EPUB")
                    }
                }
            }
            if (empty) {
                item("intro") {
                    ImportPanel(!state.busy, onPick)
                }
            } else {
                item("queue") {
                    SectionTitle("文件队列 · ${state.items.size}") {
                        if (completed > 0) TextButton(onClick = { library.remove() }, enabled = !state.busy) {
                            Text("清除已完成")
                        }
                    }
                }
                items(state.items, key = { it.id }, contentType = { "file" }) { item ->
                    QueueItem(item, !state.busy, onRemove = { library.remove(item.id) },
                        onRetry = { onRepair(item.id) }, onDetails = onDetails)
                }
            }
            item("options") {
                Panel {
                    SectionTitle("修复选项")
                    ModePicker(options.mode, enabled = !state.busy) { selected ->
                        library.settings { it.copy(mode = selected) }
                    }
                    Hint(options.mode.hint)
                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.55f))
                    DetailRow(
                        R.drawable.ic_folder, "输出位置",
                        options.folderName.takeIf { it.isNotBlank() }?.let { "书架和 $it" } ?: "应用书架",
                        onClick = onSettings,
                    )
                }
            }
            if (state.books.isNotEmpty()) item("recent") {
                val book = state.books.first()
                Panel {
                    SectionTitle("最近完成") { TextButton(onClick = onShelf) { Text("查看书架") } }
                    DetailRow(R.drawable.ic_book, book.name, "${book.source} · ${fileSize(book.size)}") {
                        onDetails(book.id)
                    }
                }
            }
            if (state.logs.isNotEmpty()) item("logs") {
                TextButton(onClick = onLogs) {
                    Mark(R.drawable.ic_log, size = 18.dp)
                    Spacer(Modifier.width(8.dp))
                    Text("查看任务日志")
                }
            }
        }
        if (!empty && state.progress == null) {
            Surface(color = MaterialTheme.colorScheme.surface) {
                Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    if (state.pending == 0) {
                        OutlinedButton(onClick = onPick, Modifier.weight(1f).heightIn(min = 52.dp)) { Text("继续添加") }
                        PrimaryAction("查看书架", R.drawable.ic_books, modifier = Modifier.weight(1f), onClick = onShelf)
                    } else {
                        PrimaryAction("开始修复 · ${state.pending} 本", R.drawable.ic_repair, enabled = !state.busy) { onRepair(null) }
                    }
                }
            }
        }
    }
}

@Composable
fun ModePicker(mode: RepairMode, enabled: Boolean, select: (RepairMode) -> Unit) {
    ChoicePicker(RepairMode.entries, mode, RepairMode::title, enabled, showCheck = true, select = select)
}

@Composable
private fun ImportPanel(enabled: Boolean, onPick: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    Surface(color = colors.secondaryContainer, shape = RoundedCornerShape(32.dp), modifier = Modifier.fillMaxWidth()) {
        BoxWithConstraints {
            val wide = maxWidth >= 590.dp
            val graphic: @Composable () -> Unit = {
                Image(
                    painterResource(R.drawable.book_illustration), null,
                    Modifier.height(if (wide) 210.dp else 162.dp).fillMaxWidth(),
                    contentScale = ContentScale.Fit,
                )
            }
            val text: @Composable () -> Unit = {
                Column(
                    Modifier.fillMaxWidth(), horizontalAlignment = if (wide) Alignment.Start else Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(9.dp),
                ) {
                    Text("让电子书适配 Kindle", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    Text("支持批量导入，原文件保持不变", style = MaterialTheme.typography.bodyMedium,
                        color = colors.onSecondaryContainer.copy(alpha = .84f))
                    Spacer(Modifier.height(4.dp))
                    PrimaryAction("选择 EPUB", R.drawable.ic_plus, enabled = enabled, onClick = onPick)
                }
            }
            if (wide) {
                Row(Modifier.padding(28.dp), verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.weight(1f)) { text() }
                    Box(Modifier.weight(1f)) { graphic() }
                }
            } else {
                Column(Modifier.padding(start = 22.dp, end = 22.dp, top = 12.dp, bottom = 22.dp)) {
                    graphic()
                    Spacer(Modifier.height(8.dp))
                    text()
                }
            }
        }
    }
}

@Composable
private fun QueueItem(
    item: EpubItem, enabled: Boolean,
    onRemove: () -> Unit, onRetry: () -> Unit, onDetails: (String) -> Unit,
) {
    val error = item.status == EpubStatus.FAILED
    val colors = MaterialTheme.colorScheme
    var showFailure by remember { mutableStateOf(false) }
    if (showFailure) {
        AlertDialog(
            onDismissRequest = { showFailure = false }, title = { Text("修复失败") },
            text = { Text(item.details) },
            confirmButton = { TextButton(onClick = { showFailure = false; onRetry() }, enabled = enabled) { Text("重试") } },
            dismissButton = { TextButton(onClick = { showFailure = false }) { Text("关闭") } },
        )
    }
    Surface(color = colors.surfaceContainerLowest, shape = RoundedCornerShape(20.dp)) {
        Row(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(20.dp))
                .clickable(enabled = item.resultId != null || error) {
                    if (error) showFailure = true else item.resultId?.let(onDetails)
                }.padding(start = 14.dp, end = 6.dp, top = 12.dp, bottom = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            when (item.status) {
                EpubStatus.RUNNING -> Box(Modifier.size(44.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(Modifier.size(26.dp), strokeWidth = 3.dp)
                }
                EpubStatus.FAILED -> BadgeIcon(R.drawable.ic_info, accent = true)
                EpubStatus.COMPLETED -> BadgeIcon(R.drawable.ic_done)
                EpubStatus.WAITING -> BadgeIcon(R.drawable.ic_file)
            }
            Column(Modifier.weight(1f).padding(horizontal = 12.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                Text(item.name, style = MaterialTheme.typography.titleSmall, maxLines = 2, overflow = TextOverflow.Ellipsis)
                Text(if (error) item.details else "${item.status.label} · ${fileSize(item.size)}",
                    style = MaterialTheme.typography.bodySmall, maxLines = 2, overflow = TextOverflow.Ellipsis,
                    color = if (error) colors.error else if (item.resultId != null) colors.primary else colors.onSurfaceVariant)
            }
            if (error) IconButton(onClick = onRetry, enabled = enabled) { Mark(R.drawable.ic_refresh, "重试") }
            IconButton(onClick = onRemove, enabled = enabled) { Mark(R.drawable.ic_close, "移出队列", 18.dp) }
        }
    }
}
