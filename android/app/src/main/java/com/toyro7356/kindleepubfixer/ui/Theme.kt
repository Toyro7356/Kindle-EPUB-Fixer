package com.toyro7356.kindleepubfixer.ui

import android.os.Build
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.remember
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import com.materialkolor.rememberDynamicColorScheme
import com.toyro7356.kindleepubfixer.model.Options
import com.toyro7356.kindleepubfixer.model.Portrait
import com.toyro7356.kindleepubfixer.model.ThemeMode

val LocalPortrait = compositionLocalOf { Portrait.default }
val LocalNightMode = compositionLocalOf { false }

private val Day = lightColorScheme(
    primary = Color(0xFF006B5C), onPrimary = Color.White,
    primaryContainer = Color(0xFFB4F1DF), onPrimaryContainer = Color(0xFF004D42),
    secondary = Color(0xFF45635D), onSecondary = Color.White,
    secondaryContainer = Color(0xFFCDEBE3), onSecondaryContainer = Color(0xFF123E35),
    tertiary = Color(0xFF96444F), onTertiary = Color.White,
    tertiaryContainer = Color(0xFFFFDCE0), onTertiaryContainer = Color(0xFF6C2732),
    surface = Color(0xFFF6F9F7), onSurface = Color(0xFF172320),
    surfaceDim = Color(0xFFD5DEDA), surfaceBright = Color.White,
    surfaceContainerLowest = Color.White, surfaceContainerLow = Color(0xFFF0F5F2),
    surfaceContainer = Color(0xFFEBF1EE), surfaceContainerHigh = Color(0xFFE3ECE8),
    surfaceContainerHighest = Color(0xFFDDE8E3), onSurfaceVariant = Color(0xFF50635D),
    outline = Color(0xFF71847E), outlineVariant = Color(0xFFCCD9D4),
    inverseSurface = Color(0xFF253A35), inverseOnSurface = Color(0xFFEAF8F3),
    inversePrimary = Color(0xFF87DBC5), surfaceTint = Color(0xFF006B5C),
)

private val Night = darkColorScheme(
    primary = Color(0xFF80DBC6), onPrimary = Color(0xFF00382F),
    primaryContainer = Color(0xFF174F47), onPrimaryContainer = Color(0xFFB4F1DF),
    secondary = Color(0xFFA8CDC1), onSecondary = Color(0xFF17362E),
    secondaryContainer = Color(0xFF294B44), onSecondaryContainer = Color(0xFFD0F4E7),
    tertiary = Color(0xFFFFB2BB), onTertiary = Color(0xFF571D2B),
    tertiaryContainer = Color(0xFF71313F), onTertiaryContainer = Color(0xFFFFDCE0),
    surface = Color(0xFF101513), onSurface = Color(0xFFE1EAE6),
    surfaceDim = Color(0xFF101513), surfaceBright = Color(0xFF343E3A),
    surfaceContainerLowest = Color(0xFF1A2220), surfaceContainerLow = Color(0xFF171E1C),
    surfaceContainer = Color(0xFF202B28), surfaceContainerHigh = Color(0xFF283530),
    surfaceContainerHighest = Color(0xFF31403B), onSurfaceVariant = Color(0xFFB8CBC4),
    outline = Color(0xFF899E97), outlineVariant = Color(0xFF3D514A),
    inverseSurface = Color(0xFFD6E9E3), inverseOnSurface = Color(0xFF172B24),
    inversePrimary = Color(0xFF006B5C), surfaceTint = Color(0xFF80DBC6),
)

@Composable
fun FixerTheme(options: Options, content: @Composable (Boolean) -> Unit) {
    val dark = when (options.theme) {
        ThemeMode.LIGHT -> false
        ThemeMode.DARK -> true
        ThemeMode.SYSTEM -> isSystemInDarkTheme()
    }
    val scheme = fixerColors(options, dark)
    val typography = remember { Typography() }
    CompositionLocalProvider(LocalPortrait provides options.portrait, LocalNightMode provides dark) {
        MaterialTheme(colorScheme = scheme, typography = typography) { content(dark) }
    }
}

@Composable
internal fun fixerColors(options: Options, dark: Boolean): ColorScheme {
    val context = LocalContext.current
    return when {
        !options.dynamic -> rememberDynamicColorScheme(seedColor = Color(0xFF000000 or options.seedRgb.toLong()), isDark = dark)
        Build.VERSION.SDK_INT >= 31 -> if (dark) dynamicDarkColorScheme(context) else dynamicLightColorScheme(context)
        dark -> Night
        else -> Day
    }
}
