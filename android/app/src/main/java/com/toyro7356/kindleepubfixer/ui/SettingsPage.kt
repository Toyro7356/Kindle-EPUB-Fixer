package com.toyro7356.kindleepubfixer.ui

import android.os.Build
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.toyro7356.kindleepubfixer.BuildConfig
import com.toyro7356.kindleepubfixer.Conversion
import com.toyro7356.kindleepubfixer.Library
import com.toyro7356.kindleepubfixer.R
import com.toyro7356.kindleepubfixer.model.*
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@Composable
fun SettingsPage(
    state: LibraryState, library: Library, conversion: Conversion, onFolder: () -> Unit, onFont: () -> Unit,
) {
    var newAlias by remember { mutableStateOf(false) }
    var deleting by remember { mutableStateOf<ImportedFont?>(null) }
    var clearLogin by remember { mutableStateOf(false) }
    var about by remember { mutableStateOf(false) }
    var showIcons by remember { mutableStateOf(false) }
    if (showIcons) PortraitPicker(state.options.portrait, { showIcons = false }) {
        showIcons = false
        library.switchPortrait(it)
    }
    if (about) About(library) { about = false }
    if (clearLogin) ConfirmRemoval(
        "清除登录状态？", "将退出此应用内的所有书源，并清除站点保存的浏览数据。",
        dismiss = { clearLogin = false },
    ) {
        clearLogin = false
        conversion.clearSessions()
    }
    if (newAlias) AliasDialog(state.fonts, { newAlias = false }) { family, target ->
        library.settings { it.copy(aliases = it.aliases + (family to target)) }
        newAlias = false
    }
    deleting?.let { font ->
        ConfirmRemoval("移除字体？", "将移除「${font.name}」及对应的字体映射，不影响已经生成的书。",
            dismiss = { deleting = null }) {
            library.removeFont(font)
            deleting = null
        }
    }
    val options = state.options
    LazyVerticalGrid(
        columns = GridCells.Adaptive(370.dp), contentPadding = PagePadding,
        horizontalArrangement = Arrangement.spacedBy(14.dp), verticalArrangement = Gaps,
    ) {
        item(span = { GridItemSpan(maxLineSpan) }) {
            Heading("设置") { IconButton(onClick = { about = true }) { Mark(R.drawable.ic_info, "关于应用") } }
        }
        item {
            Panel {
                SectionTitle("应用外观") { Mark(R.drawable.ic_palette, tint = MaterialTheme.colorScheme.primary) }
                ChoicePicker(ThemeMode.entries, options.theme, ThemeMode::label) { theme ->
                    library.settings { it.copy(theme = theme) }
                }
                if (Build.VERSION.SDK_INT >= 31) {
                    ToggleRow("动态配色", "使用系统壁纸的配色", options.dynamic) { useDynamic ->
                        library.settings { it.copy(dynamic = useDynamic) }
                    }
                }
                Row(
                    Modifier.fillMaxWidth().clickable(enabled = !state.busy) { showIcons = true }
                        .heightIn(min = 60.dp),
                    verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    Avatar(46.dp)
                    Column(Modifier.weight(1f)) {
                        Text("应用图标", style = MaterialTheme.typography.titleSmall)
                        Hint(options.portrait.title)
                    }
                    Mark(R.drawable.ic_next, tint = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
        item {
            Panel {
                SectionTitle("文件处理")
                ModePicker(options.mode, !state.busy) { mode -> library.settings { it.copy(mode = mode) } }
                Hint(options.mode.hint)
                DetailRow(R.drawable.ic_folder, "输出目录",
                    options.folderName.takeIf { it.isNotBlank() }?.let { "自动另存到 $it" } ?: "仅保存在应用书架",
                    !state.busy, onFolder)
                if (options.folder != null) {
                    TextButton(onClick = { library.folder(null) }, enabled = !state.busy) { Text("停止自动另存") }
                }
                Hint("卸载应用会清空书架，重要文件请另存到设备。")
            }
        }
        item {
            Panel {
                SectionTitle("字体库") {
                    TextButton(onClick = onFont, enabled = !state.busy) { Text("导入字体") }
                }
                Hint("保留书内可用字体。缺失时优先匹配 Kindle 字体，可通过映射指定替代字体。")
                FontEntry("朱雀仿宋", "内置 · SIL OFL 1.1")
                state.fonts.forEach { font ->
                    FontEntry(font.name, font.fileName.substringAfterLast('.').uppercase()) {
                        IconButton(onClick = { deleting = font }, enabled = !state.busy) {
                            Mark(R.drawable.ic_delete, "移除 ${font.name}")
                        }
                    }
                }
                Hint("支持 TTF、OTF、TTC、OTC、WOFF 和 WOFF2，请确认字体允许嵌入。")
            }
        }
        item {
            Panel {
                SectionTitle("字体映射") {
                    IconButton(onClick = { newAlias = true }, enabled = !state.busy) { Mark(R.drawable.ic_plus, "添加映射") }
                }
                if (options.aliases.isEmpty()) Hint("未设置映射。例如，可将书中的「仿宋」映射到朱雀仿宋。")
                options.aliases.forEach { (name, file) ->
                    val target = state.fonts.find { "user/${it.fileName}" == file }?.name
                        ?: if (file.startsWith("common/")) "朱雀仿宋" else file
                    FontEntry(name, "替换为 $target") {
                        IconButton(onClick = { library.settings { it.copy(aliases = it.aliases - name) } },
                            enabled = !state.busy) { Mark(R.drawable.ic_close, "移除映射") }
                    }
                }
            }
        }
        item {
            Panel {
                DetailRow(R.drawable.ic_lock, "清除登录状态", "清除所有书源在应用中的会话", !state.busy) { clearLogin = true }
                HorizontalDivider()
                DetailRow(R.drawable.ic_info, "关于应用", "Kindle EPUB Fixer · ${BuildConfig.VERSION_NAME}") { about = true }
            }
        }
    }
}

@Composable
private fun PortraitPicker(current: Portrait, dismiss: () -> Unit, select: (Portrait) -> Unit) {
    var selected by remember { mutableStateOf(current) }
    AlertDialog(
        onDismissRequest = dismiss,
        title = { Text("应用图标") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()).selectableGroup()) {
                Portrait.entries.forEach { portrait ->
                    Row(
                        Modifier.fillMaxWidth().selectable(selected == portrait, role = Role.RadioButton) {
                            selected = portrait
                        }.padding(vertical = 7.dp),
                        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp),
                    ) {
                        Avatar(56.dp, portrait)
                        Text(portrait.title, Modifier.weight(1f), style = MaterialTheme.typography.titleMedium)
                        RadioButton(selected == portrait, onClick = null)
                    }
                }
                Spacer(Modifier.height(10.dp))
                Hint("图标跟随系统明暗切换。开启桌面主题图标后，系统会使用单色阅读头像。")
            }
        },
        confirmButton = { TextButton(onClick = { select(selected) }, enabled = selected != current) { Text("应用") } },
        dismissButton = { TextButton(onClick = dismiss) { Text("取消") } },
    )
}

@Composable
fun ToggleRow(title: String, hint: String, checked: Boolean, enabled: Boolean = true, change: (Boolean) -> Unit) {
    Row(
        Modifier.fillMaxWidth().toggleable(checked, enabled = enabled, role = Role.Switch, onValueChange = change)
            .heightIn(min = 56.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Medium)
            Hint(hint)
        }
        Switch(checked, onCheckedChange = null, enabled = enabled)
    }
}

@Composable
private fun FontEntry(name: String, summary: String, action: @Composable () -> Unit = {}) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
        BadgeIcon(R.drawable.ic_font)
        Column(Modifier.weight(1f)) {
            Text(name, style = MaterialTheme.typography.titleSmall)
            Hint(summary)
        }
        action()
    }
}

@Composable
private fun AliasDialog(fonts: List<ImportedFont>, dismiss: () -> Unit, save: (String, String) -> Unit) {
    var name by remember { mutableStateOf("") }
    val entries = listOf("朱雀仿宋" to "common/ZhuqueFangsong-Regular.ttf") +
        fonts.map { it.name to "user/${it.fileName}" } +
        listOf("Bookerly", "Amazon Ember", "Futura", "serif", "sans-serif").map { it to it }
    var chosen by remember { mutableStateOf(entries.first().second) }
    AlertDialog(
        onDismissRequest = dismiss, title = { Text("添加字体映射") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(name, { name = it.take(100) }, label = { Text("书中的字体名") },
                    placeholder = { Text("例如 dk-fangsong") }, singleLine = true)
                Hint("选择替代字体")
                entries.forEach { (title, file) ->
                    Row(Modifier.fillMaxWidth().clickable { chosen = file }.heightIn(min = 48.dp),
                        horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
                        RadioButton(chosen == file, onClick = null)
                        Text(title)
                    }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = { save(name.trim(), chosen) }, enabled = name.isNotBlank()) { Text("保存") }
        },
        dismissButton = { TextButton(onClick = dismiss) { Text("取消") } },
    )
}

@Composable
private fun About(library: Library, dismiss: () -> Unit) {
    val context = LocalContext.current
    var license by remember { mutableStateOf("") }
    val text by produceState("", license) {
        value = if (license.isEmpty()) "" else withContext(Dispatchers.IO) {
            context.assets.open(license).bufferedReader().use { it.readText() }
        }
    }
    AlertDialog(
        onDismissRequest = dismiss,
        title = { Text(if (license.isEmpty()) "Kindle EPUB Fixer" else "开源许可") },
        text = {
            Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()), verticalArrangement = Gaps) {
                if (license.isNotEmpty()) {
                    Text(text, style = MaterialTheme.typography.bodySmall)
                } else {
                    Avatar(92.dp)
                    Text("Android · ${BuildConfig.VERSION_NAME}")
                    Hint("本地修复在设备上完成。网页转制只在你请求时访问对应书源及其资源。请仅处理有权使用的内容。")
                    TextButton(onClick = {
                        context.openWebsite("https://github.com/Toyro7356/Kindle-EPUB-Fixer", library::notice)
                    }) { Text("项目主页") }
                    TextButton(onClick = { license = "LICENSE" }) { Text("应用许可 · MIT") }
                    TextButton(onClick = { license = "fonts/common/LICENSE.zhuque.txt" }) { Text("朱雀仿宋 · SIL OFL 1.1") }
                }
            }
        },
        confirmButton = { TextButton(onClick = { if (license.isEmpty()) dismiss() else license = "" }) {
            Text(if (license.isEmpty()) "关闭" else "返回")
        } },
    )
}
