package com.toyro7356.kindleepubfixer.ui

import android.os.Build
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.toyro7356.kindleepubfixer.R
import com.toyro7356.kindleepubfixer.model.Options
import kotlin.math.roundToInt

private fun hex(rgb: Int) = rgb.toString(16).padStart(6, '0').uppercase()
private fun hsv(rgb: Int) = FloatArray(3).also { android.graphics.Color.colorToHSV(rgb, it) }

@Composable
fun ThemeColorRow(options: Options, apply: (Boolean, Int) -> Unit) {
    var show by rememberSaveable { mutableStateOf(false) }
    val colors = MaterialTheme.colorScheme
    Row(
        Modifier.fillMaxWidth().clip(MaterialTheme.shapes.medium).clickable { show = true }.heightIn(min = 60.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Column(Modifier.size(46.dp).clip(CircleShape)) {
            Spacer(Modifier.fillMaxWidth().weight(1f).background(colors.primary))
            Row(Modifier.weight(1f)) {
                Spacer(Modifier.fillMaxHeight().weight(1f).background(colors.secondaryContainer))
                Spacer(Modifier.fillMaxHeight().weight(1f).background(colors.tertiary))
            }
        }
        Column(Modifier.weight(1f)) {
            Text("主题色", style = MaterialTheme.typography.titleSmall)
            Hint(if (options.dynamic) "跟随系统" else "自定义 · #${hex(options.seedRgb)}")
        }
        Mark(R.drawable.ic_next, tint = colors.onSurfaceVariant)
    }
    if (show) {
        ThemeColorPicker(options, { show = false }) { system, rgb ->
            show = false
            apply(system, rgb)
        }
    }
}

@Composable
internal fun ThemeColorPicker(options: Options, dismiss: () -> Unit, apply: (Boolean, Int) -> Unit) {
    var system by rememberSaveable { mutableStateOf(options.dynamic) }
    var channels by rememberSaveable { mutableStateOf(hsv(options.seedRgb)) }
    var input by rememberSaveable { mutableStateOf(hex(options.seedRgb)) }
    val valid = input.length == 6
    val rgb = android.graphics.Color.HSVToColor(channels) and 0xFFFFFF

    // Only the dialog previews the new palette. Dismissal leaves the saved theme untouched.
    val preview = options.copy(dynamic = system, seedRgb = rgb)
    FixerTheme(preview) { dark ->
        AlertDialog(
            onDismissRequest = dismiss,
            title = { Text("主题色") },
            text = {
                Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    ChoicePicker(listOf(true, false), system, { if (it) "跟随系统" else "自定义" },
                        showCheck = true) { system = it }
                    val colors = MaterialTheme.colorScheme
                    val opposite = fixerColors(preview, !dark)
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        for (night in listOf(false, true)) {
                            val palette = if (night == dark) colors else opposite
                            Column(
                                Modifier.weight(1f).background(palette.surfaceContainer, MaterialTheme.shapes.large)
                                    .padding(vertical = 10.dp),
                                horizontalAlignment = Alignment.CenterHorizontally,
                                verticalArrangement = Arrangement.spacedBy(5.dp),
                            ) {
                                InkPortrait(night, palette, Modifier.size(64.dp))
                                Text(if (night) "深色线稿" else "浅色线稿", color = palette.onSurface,
                                    style = MaterialTheme.typography.labelMedium)
                            }
                        }
                    }
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        listOf(colors.primary, colors.secondary, colors.tertiary).forEach {
                            Spacer(Modifier.weight(1f).height(14.dp).background(it, CircleShape))
                        }
                    }
                    if (system) {
                        Hint(if (Build.VERSION.SDK_INT >= 31) "使用系统动态配色，随壁纸或系统选色变化。"
                            else "此设备使用默认青绿色。Android 12 及以上可跟随系统动态配色。")
                    } else {
                        OutlinedTextField(
                            value = input,
                            onValueChange = { value ->
                                val digits = value.trim().removePrefix("#").uppercase()
                                if (digits.length <= 6 && digits.all { it in "0123456789ABCDEF" }) {
                                    input = digits
                                    if (digits.length == 6) channels = hsv(digits.toInt(16))
                                }
                            },
                            modifier = Modifier.fillMaxWidth(),
                            label = { Text("来源色") }, prefix = { Text("#") },
                            trailingIcon = {
                                Spacer(Modifier.size(28.dp).background(Color(0xFF000000 or rgb.toLong()), CircleShape)
                                    .border(1.dp, colors.outlineVariant, CircleShape))
                            },
                            singleLine = true, isError = !valid,
                            supportingText = { Text(if (valid) "由此颜色生成浅色和深色主题" else "请输入 6 位十六进制色值") },
                        )
                        val (h, s, v) = channels
                        val gradients = listOf(
                            (0..6).map { Color.hsv(it * 60f, 1f, 1f) },
                            listOf(Color.hsv(h, 0f, v), Color.hsv(h, 1f, v)),
                            listOf(Color.Black, Color.hsv(h, s, 1f)),
                        )
                        listOf("色相", "饱和度", "明度").forEachIndexed { index, name ->
                            val max = if (index == 0) 360f else 1f
                            val value = channels[index]
                            Column {
                                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                    Text(name)
                                    Text(if (index == 0) "${value.roundToInt()}°" else "${(value * 100).roundToInt()}%")
                                }
                                val slider = remember { SliderState(value / max) }
                                SideEffect { slider.value = value / max }
                                Slider(
                                    state = slider, onValueChange = { next ->
                                        channels = channels.copyOf().apply { this[index] = next * max }
                                        input = hex(android.graphics.Color.HSVToColor(channels) and 0xFFFFFF)
                                    },
                                    modifier = Modifier.semantics { contentDescription = name },
                                    track = {
                                        Spacer(Modifier.fillMaxWidth().height(14.dp)
                                            .background(Brush.horizontalGradient(gradients[index]), CircleShape))
                                    },
                                )
                            }
                        }
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = { apply(system, if (system) options.seedRgb else rgb) }, enabled = system || valid) {
                    Text("应用")
                }
            },
            dismissButton = { TextButton(onClick = dismiss) { Text("取消") } },
        )
    }
}
