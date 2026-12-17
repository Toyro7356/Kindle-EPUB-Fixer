package com.toyro7356.kindleepubfixer.model

import android.content.ComponentName
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.annotation.DrawableRes
import com.toyro7356.kindleepubfixer.R

enum class Portrait(
    val title: String,
    private val alias: String,
    @DrawableRes val light: Int,
    @DrawableRes val dark: Int,
) {
    SMILE("夏日来信", "LauncherSmile", R.drawable.reader_smile_light, R.drawable.reader_smile_dark),
    AQUA("薄荷书页", "LauncherAqua", R.drawable.reader_aqua_light, R.drawable.reader_aqua_dark),
    SAKURA("樱夜物语", "LauncherSakura", R.drawable.reader_sakura_light, R.drawable.reader_sakura_dark),
    MIDNIGHT("星夜银蓝", "LauncherMidnight", R.drawable.reader_midnight_light, R.drawable.reader_midnight_dark),
    BERRY("栗色书签", "LauncherBerry", R.drawable.reader_berry_light, R.drawable.reader_berry_dark);

    private fun component(context: Context) = ComponentName(context, "${context.packageName}.$alias")

    fun select(context: Context) {
        val manager = context.packageManager
        val changes = entries.associateWith {
            if (it == this) PackageManager.COMPONENT_ENABLED_STATE_ENABLED else PackageManager.COMPONENT_ENABLED_STATE_DISABLED
        }
        if (Build.VERSION.SDK_INT >= 33) {
            manager.setComponentEnabledSettings(changes.map { (portrait, state) ->
                PackageManager.ComponentEnabledSetting(portrait.component(context), state, PackageManager.DONT_KILL_APP)
            })
        } else {
            val ordered = listOf(this) + entries.filterNot { it == this }
            for (portrait in ordered) {
                manager.setComponentEnabledSetting(portrait.component(context), changes.getValue(portrait), PackageManager.DONT_KILL_APP)
            }
        }
    }

    companion object {
        val default = SMILE

        fun current(context: Context): Portrait = entries.firstOrNull {
            context.packageManager.getComponentEnabledSetting(it.component(context)) ==
                PackageManager.COMPONENT_ENABLED_STATE_ENABLED
        } ?: default
    }
}
