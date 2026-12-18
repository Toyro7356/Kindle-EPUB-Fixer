package com.toyro7356.kindleepubfixer.model

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.graphics.Color
import android.os.Build
import kotlin.math.roundToInt

enum class Portrait(val title: String) {
    SMILE("彩色"),
    INK("单色线稿");

    private fun alias(context: Context, options: Options): ComponentName {
        val name = if (this == SMILE) "LauncherSmile" else {
            val dark = when (options.theme) {
                ThemeMode.DARK -> true
                ThemeMode.LIGHT -> false
                ThemeMode.SYSTEM -> context.resources.configuration.uiMode and
                    Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES
            }
            val palette = if (options.dynamic) "System" else {
                val hsv = FloatArray(3)
                Color.colorToHSV(options.seedRgb, hsv)
                if (hsv[1] < 0.09f || hsv[2] < 0.08f) "Neutral"
                else (((hsv[0] / 30f).roundToInt() % 12) * 30).toString()
            }
            "LauncherInk$palette${if (dark) "Dark" else "Light"}"
        }
        return ComponentName(context, "${context.packageName}.$name")
    }

    fun select(context: Context, options: Options) {
        val selected = alias(context, options)
        val active = launchers(context)
        if (active == listOf(selected)) return
        val manager = context.packageManager
        val changes = buildMap {
            if (selected !in active) put(selected, PackageManager.COMPONENT_ENABLED_STATE_ENABLED)
            for (other in active) if (other != selected) put(other, PackageManager.COMPONENT_ENABLED_STATE_DISABLED)
        }
        val flags = PackageManager.DONT_KILL_APP or
            if (Build.VERSION.SDK_INT >= 30) PackageManager.SYNCHRONOUS else 0
        if (Build.VERSION.SDK_INT >= 33) {
            manager.setComponentEnabledSettings(changes.map { (component, state) ->
                PackageManager.ComponentEnabledSetting(component, state, flags)
            })
        } else {
            for ((component, state) in changes) manager.setComponentEnabledSetting(component, state, flags)
        }
        check(launchers(context) == listOf(selected))
    }

    companion object {
        val default = SMILE

        @android.annotation.SuppressLint("QueryPermissionsNeeded")
        private fun launchers(context: Context): List<ComponentName> {
            val intent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
                .setPackage(context.packageName)
            return context.packageManager.queryIntentActivities(intent, 0).map {
                ComponentName(it.activityInfo.packageName, it.activityInfo.name)
            }
        }

        fun current(context: Context): Portrait =
            if (launchers(context).any { it.shortClassName.startsWith(".LauncherInk") }) INK else SMILE
    }
}
