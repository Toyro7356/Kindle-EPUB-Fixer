package com.toyro7356.kindleepubfixer.ui

import android.content.Context
import android.content.Intent
import android.text.format.Formatter
import androidx.annotation.DrawableRes
import androidx.compose.animation.Crossfade
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.ColorMatrix
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.core.net.toUri
import com.toyro7356.kindleepubfixer.R
import com.toyro7356.kindleepubfixer.model.ActivityProgress
import com.toyro7356.kindleepubfixer.model.Portrait
import java.net.URI

val PagePadding = PaddingValues(start = 20.dp, end = 20.dp, top = 14.dp, bottom = 24.dp)
val Gaps = Arrangement.spacedBy(14.dp)

@Composable
fun Mark(@DrawableRes icon: Int, description: String? = null, size: Dp = 22.dp, tint: Color = LocalContentColor.current) {
    Icon(painterResource(icon), description, modifier = Modifier.size(size), tint = tint)
}

@Composable
fun BadgeIcon(@DrawableRes icon: Int, accent: Boolean = false) {
    val colors = MaterialTheme.colorScheme
    Surface(
        color = if (accent) colors.tertiaryContainer else colors.secondaryContainer,
        contentColor = if (accent) colors.onTertiaryContainer else colors.onSecondaryContainer,
        shape = RoundedCornerShape(15.dp),
    ) { Box(Modifier.size(44.dp), contentAlignment = Alignment.Center) { Mark(icon) } }
}

@Composable
fun Heading(title: String, subtitle: String? = null, action: @Composable RowScope.() -> Unit = {}) {
    Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Text(title, Modifier.semantics { heading() }, style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
            if (!subtitle.isNullOrBlank()) Hint(subtitle)
        }
        action()
    }
}

@Composable
fun SectionTitle(title: String, action: @Composable RowScope.() -> Unit = {}) {
    Row(Modifier.fillMaxWidth().heightIn(min = 36.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(title, Modifier.weight(1f).semantics { heading() },
            style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
        action()
    }
}

@Composable
fun Hint(text: String, modifier: Modifier = Modifier, lines: Int = Int.MAX_VALUE) {
    Text(text, modifier, style = MaterialTheme.typography.bodyMedium,
        color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = lines, overflow = TextOverflow.Ellipsis)
}

@Composable
fun Panel(
    modifier: Modifier = Modifier, color: Color = MaterialTheme.colorScheme.surfaceContainerLowest,
    content: @Composable ColumnScope.() -> Unit,
) {
    Surface(modifier.fillMaxWidth(), color = color, shape = RoundedCornerShape(24.dp)) {
        Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp), content = content)
    }
}

@Composable
fun DetailRow(@DrawableRes icon: Int, title: String, summary: String, enabled: Boolean = true, onClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).clickable(enabled = enabled, onClick = onClick)
            .heightIn(min = 58.dp).padding(vertical = 5.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically,
    ) {
        BadgeIcon(icon)
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
            Text(title, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
            Hint(summary, lines = 3)
        }
        Mark(R.drawable.ic_next, tint = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
fun Avatar(size: Dp, portrait: Portrait = LocalPortrait.current) {
    Crossfade(portrait, Modifier.size(size).clip(CircleShape), label = "应用图标") { style ->
        val frame = Modifier.fillMaxSize()
        if (style == Portrait.INK) {
            InkPortrait(LocalNightMode.current, MaterialTheme.colorScheme, frame)
        } else {
            val image = if (LocalNightMode.current) R.drawable.reader_smile_dark else R.drawable.reader_smile_light
            Image(painterResource(image), null, frame)
        }
    }
}

@Composable
internal fun InkPortrait(dark: Boolean, colors: ColorScheme, modifier: Modifier = Modifier) {
    val frame = modifier.clip(CircleShape)
    if (dark) {
        val ink = lerp(colors.surfaceContainerLowest, colors.onPrimary, 0.45f)
        val tint = remember(colors.primary) { nightInkFilter(colors.primary) }
        Image(painterResource(R.drawable.reader_ink_night), null, frame.background(ink), colorFilter = tint)
    } else {
        val paper = lerp(colors.surfaceContainerLowest, colors.primaryContainer, 0.32f)
        Icon(painterResource(R.drawable.reader_ink), null, frame.background(paper),
            tint = lerp(colors.primary, colors.onPrimaryContainer, 0.35f))
    }
}

// Map the hair and cheek tones in the night mask to different shades of the theme.
// Leave the alpha row untouched so fine strokes retain their original coverage.
internal fun nightInkFilter(primary: Color): ColorFilter {
    val hairAlpha = 173f
    val cheekAlpha = 230f
    val paper = lerp(primary, Color.White, 0.48f)
    val matrix = ColorMatrix()
    fun channel(row: Int, mid: Float, light: Float) {
        val slope = (light - mid) * 255f / (cheekAlpha - hairAlpha)
        matrix[row, row] = 0f
        matrix[row, 3] = slope
        matrix[row, 4] = mid * 255f - hairAlpha * slope
    }
    channel(0, primary.red, paper.red)
    channel(1, primary.green, paper.green)
    channel(2, primary.blue, paper.blue)
    return ColorFilter.colorMatrix(matrix)
}

@Composable
fun <T> ChoicePicker(
    values: List<T>, selected: T, label: (T) -> String, enabled: Boolean = true,
    showCheck: Boolean = false, select: (T) -> Unit,
) {
    val measurer = rememberTextMeasurer()
    val style = MaterialTheme.typography.labelLarge
    val widest = values.maxOf { measurer.measure(label(it), style = style, softWrap = false).size.width }
    val width = with(LocalDensity.current) { widest.toDp() } + if (showCheck) 50.dp else 27.dp
    BoxWithConstraints(Modifier.fillMaxWidth()) {
        if (maxWidth >= width * values.size) {
            SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
                values.forEachIndexed { index, item ->
                    SegmentedButton(
                        selected = selected == item, onClick = { if (item != selected) select(item) }, enabled = enabled,
                        shape = SegmentedButtonDefaults.itemShape(index, values.size),
                        icon = { if (showCheck) SegmentedButtonDefaults.Icon(selected == item) },
                        contentPadding = PaddingValues(horizontal = 5.dp, vertical = 10.dp),
                    ) { Text(label(item), style = style) }
                }
            }
        } else {
            Column(Modifier.selectableGroup()) {
                values.forEach { item ->
                    Row(
                        Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).selectable(
                            selected = item == selected, role = Role.RadioButton, enabled = enabled,
                            onClick = { if (item != selected) select(item) },
                        ).heightIn(min = 48.dp).padding(horizontal = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(14.dp),
                    ) {
                        RadioButton(selected = selected == item, onClick = null, enabled = enabled)
                        Text(label(item), style = MaterialTheme.typography.bodyLarge)
                    }
                }
            }
        }
    }
}

@Composable
fun PrimaryAction(
    text: String, @DrawableRes icon: Int, modifier: Modifier = Modifier,
    enabled: Boolean = true, onClick: () -> Unit,
) {
    Button(onClick, modifier.fillMaxWidth().heightIn(min = 54.dp), enabled = enabled) {
        Mark(icon, size = 21.dp)
        Spacer(Modifier.width(10.dp))
        Text(text, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
    }
}

@Composable
fun ProgressBar(progress: ActivityProgress, onCancel: () -> Unit, onLogs: () -> Unit) {
    Surface(color = MaterialTheme.colorScheme.surfaceContainerHigh) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 18.dp, vertical = 10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Column(Modifier.weight(1f).clickable(onClick = onLogs).heightIn(min = 48.dp)) {
                    Text(progress.title, style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Hint(progress.detail, lines = 1)
                }
                IconButton(onClick = onLogs) { Mark(R.drawable.ic_log, "查看日志") }
                TextButton(onClick = onCancel, enabled = !progress.stopping) {
                    Text(if (progress.stopping) "取消中" else "取消")
                }
            }
            if (progress.ratio == null) LinearProgressIndicator(Modifier.fillMaxWidth())
            else LinearProgressIndicator(progress = { progress.ratio }, modifier = Modifier.fillMaxWidth())
        }
    }
}

@Composable
fun LogDialog(logs: List<String>, title: String, dismiss: () -> Unit) {
    AlertDialog(
        onDismissRequest = dismiss, title = { Text(title) },
        text = {
            LazyColumn(Modifier.fillMaxWidth().heightIn(max = 460.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (logs.isEmpty()) item { Hint("暂时没有日志") }
                items(logs) { line ->
                    SelectionContainer { Text(line, style = MaterialTheme.typography.bodySmall) }
                }
            }
        },
        confirmButton = { TextButton(onClick = dismiss) { Text("关闭") } },
    )
}

@Composable
fun ConfirmRemoval(title: String, message: String, dismiss: () -> Unit, onConfirm: () -> Unit) {
    AlertDialog(
        onDismissRequest = dismiss, title = { Text(title) }, text = { Text(message) },
        confirmButton = {
            TextButton(onClick = onConfirm) { Text("移除", color = MaterialTheme.colorScheme.error) }
        },
        dismissButton = { TextButton(onClick = dismiss) { Text("取消") } },
    )
}

@Composable
fun fileSize(bytes: Long): String = if (bytes < 0) "EPUB" else Formatter.formatShortFileSize(LocalContext.current, bytes)

fun Context.openWebsite(url: String, failed: (String) -> Unit) {
    try {
        val address = URI(url)
        require(address.scheme == "https" && !address.host.isNullOrBlank() && address.userInfo == null)
        startActivity(Intent(Intent.ACTION_VIEW, url.toUri()).addCategory(Intent.CATEGORY_BROWSABLE))
    } catch (_: Exception) {
        failed("此链接无法打开，请检查地址和浏览器")
    }
}
