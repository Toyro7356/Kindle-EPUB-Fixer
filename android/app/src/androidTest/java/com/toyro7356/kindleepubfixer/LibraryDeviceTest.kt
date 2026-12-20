package com.toyro7356.kindleepubfixer

import android.content.Intent
import android.content.Context
import android.content.ContextWrapper
import android.content.res.Configuration
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.drawable.AdaptiveIconDrawable
import android.graphics.drawable.Drawable
import android.os.Build
import androidx.compose.ui.graphics.Color as ComposeColor
import androidx.compose.ui.graphics.asAndroidColorFilter
import androidx.core.content.ContextCompat
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.toyro7356.kindleepubfixer.model.EpubItem
import com.toyro7356.kindleepubfixer.model.EpubStatus
import com.toyro7356.kindleepubfixer.model.LibraryState
import com.toyro7356.kindleepubfixer.model.Options
import com.toyro7356.kindleepubfixer.model.Portrait
import com.toyro7356.kindleepubfixer.model.RepairMode
import com.toyro7356.kindleepubfixer.model.ThemeMode
import com.toyro7356.kindleepubfixer.storage.BookStorage
import com.toyro7356.kindleepubfixer.ui.nightInkFilter
import java.io.File
import java.util.UUID
import java.util.concurrent.CancellationException
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class LibraryDeviceTest {
    private val context: Context get() = InstrumentationRegistry.getInstrumentation().targetContext

    private fun isolated(block: (BookStorage, File) -> Unit) {
        val root = File(context.cacheDir, "test-${UUID.randomUUID()}")
        val isolated = object : ContextWrapper(context) {
            override fun getFilesDir(): File = File(root, "library").apply { mkdirs() }
            override fun getCacheDir(): File = File(root, "cache").apply { mkdirs() }
        }
        try {
            block(BookStorage(isolated), root)
        } finally {
            root.deleteRecursively()
        }
    }

    @Test fun restoreKeepsCompletedBooksAndRequeuesInterruptedJobs() = isolated { storage, root ->
        val stages = listOf(EpubStatus.RUNNING, EpubStatus.COMPLETED, EpubStatus.FAILED)
        val book = storage.work { folder ->
            val original = folder.resolve("temp.epub").apply { writeText("fixture") }
            storage.publish(original, "銀色の物語.epub", "来源", listOf("示例"))
        }
        val queue = stages.mapIndexed { index, status ->
            EpubItem("content://example/$index", "文库$index", status = status,
                resultId = if (status == EpubStatus.COMPLETED) book.id else null)
        }
        val aliases = mapOf("仿宋" to "common/ZhuqueFangsong-Regular.ttf")
        val options = Options(theme = ThemeMode.DARK, mode = RepairMode.ZIP, aliases = aliases,
            dynamic = false, seedRgb = 0x2951BA)
        storage.save(LibraryState(loaded = true, items = queue, options = options))
        val interrupted = File(root, "cache/tasks/old").apply { mkdirs() }
        val result = storage.restore()
        assertFalse(interrupted.exists())
        assertEquals(listOf(EpubStatus.WAITING, EpubStatus.COMPLETED, EpubStatus.FAILED), result.items.map { it.status })
        assertEquals(2, result.pending)
        assertEquals(book, result.books.single())
        assertEquals(options.copy(portrait = Portrait.current(context)), result.options)
        storage.prepareFonts(result.options)
        assertTrue(storage.fonts.resolve("common/ZhuqueFangsong-Regular.ttf").length() > 1000)
        val config = JSONObject(storage.fonts.resolve("font-settings.json").readText())
        assertEquals(aliases["仿宋"], config.getJSONObject("family_aliases").getString("仿宋"))
    }

    @Test fun interruptedWorkDeletesStagingAndNamesDoNotCollide() = isolated { storage, root ->
        assertThrows(CancellationException::class.java) {
            storage.work<Unit> { folder ->
                folder.resolve("unfinished.epub").writeText("fixture")
                throw CancellationException()
            }
        }
        assertTrue(File(root, "cache/tasks").list().orEmpty().isEmpty())
        val books = List(2) { index ->
            storage.work { folder ->
                val original = folder.resolve("input").apply { writeText(index.toString()) }
                storage.publish(original, "同名.epub", "来源", emptyList())
            }
        }
        assertNotEquals(books[0].id, books[1].id)
        assertEquals(setOf("0", "1"), storage.restore().books.map { it.file.readText() }.toSet())
    }

    @Test fun exportRestoredBookThroughSystemProvider() = isolated { storage, _ ->
        org.junit.Assume.assumeTrue(Build.VERSION.SDK_INT >= 29)
        val bytes = "离线导出样本".toByteArray()
        storage.work { folder ->
            val input = folder.resolve("sample.epub").apply { writeBytes(bytes) }
            storage.publish(input, "示例.epub", "离线", emptyList())
        }
        val book = storage.restore().books.single()
        val resolver = context.contentResolver
        val values = android.content.ContentValues().apply {
            put(android.provider.MediaStore.MediaColumns.DISPLAY_NAME, "export-${UUID.randomUUID()}.epub")
            put(android.provider.MediaStore.MediaColumns.MIME_TYPE, "application/epub+zip")
            put(android.provider.MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val uri = checkNotNull(resolver.insert(android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI, values))
        try {
            storage.copy(book, uri) {}
            assertArrayEquals(bytes, resolver.openInputStream(uri)!!.use { it.readBytes() })
            assertArrayEquals(bytes, book.file.readBytes())
        } finally {
            resolver.delete(uri, null, null)
        }
    }

    @Test fun systemColorsAreDefaultForFreshAndLegacySettings() = isolated { storage, root ->
        assertTrue(storage.restore().options.dynamic)
        val session = File(root, "library/library.json").apply { parentFile!!.mkdirs() }
        session.writeText("""{"options":{"theme":"DARK","dynamic":false,"seedRgb":-1}}""")
        val restored = storage.restore().options
        assertTrue(restored.dynamic)
        assertEquals(Options().seedRgb, restored.seedRgb)
        assertEquals(ThemeMode.DARK, restored.theme)
    }

    @Test fun nightInkPreservesStrokeCoverageAndLeavesColorInTheHighlights() {
        val mask = Bitmap.createBitmap(256, 1, Bitmap.Config.ARGB_8888)
        for (alpha in 0..255) mask.setPixel(alpha, 0, Color.argb(alpha, 255, 255, 255))
        val output = Bitmap.createBitmap(256, 1, Bitmap.Config.ARGB_8888)
        val paint = android.graphics.Paint().apply {
            colorFilter = nightInkFilter(ComposeColor(0xFF80DBC6)).asAndroidColorFilter()
        }
        Canvas(output).drawBitmap(mask, 0f, 0f, paint)
        for (alpha in 0..255) assertEquals(alpha, Color.alpha(output.getPixel(alpha, 0)))
        // With the default mint theme, the cheek is lighter than the hair but still tinted.
        val hair = output.getPixel(173, 0)
        val cheek = output.getPixel(230, 0)
        assertTrue(Color.red(hair) in 126..130)
        assertTrue(Color.red(cheek) in 180..210)
        assertTrue(Color.green(cheek) > Color.red(cheek))
    }

    @Test fun allPortraitsResolveInDayAndNightWithThemedLayers() {
        assertEquals(Portrait.SMILE, Options().portrait)
        assertEquals(R.mipmap.launcher_smile, context.applicationInfo.icon)
        for (mode in listOf(Configuration.UI_MODE_NIGHT_NO, Configuration.UI_MODE_NIGHT_YES)) {
            val config = Configuration(context.resources.configuration).apply {
                uiMode = (uiMode and Configuration.UI_MODE_NIGHT_MASK.inv()) or mode
            }
            val theme = context.createConfigurationContext(config)
            val ink = if (mode == Configuration.UI_MODE_NIGHT_YES)
                R.mipmap.launcher_ink_system_dark else R.mipmap.launcher_ink_system_light
            listOf(R.mipmap.launcher_smile, ink).forEach { id ->
                val icon = ContextCompat.getDrawable(theme, id) as AdaptiveIconDrawable
                assertNotNull(icon.foreground)
                assertNotNull(icon.background)
                if (Build.VERSION.SDK_INT >= 33) assertNotNull(icon.monochrome)
                if (id == ink) {
                    val paper = icon.background.render(432).getPixel(216, 216)
                    assertEquals(mode == Configuration.UI_MODE_NIGHT_YES, Color.red(paper) < 128)
                    val foreground = icon.foreground.render(432)
                    val line = (0 until 432).maxBy { Color.alpha(foreground.getPixel(it, 216)) }
                    assertEquals(mode == Configuration.UI_MODE_NIGHT_YES, Color.red(foreground.getPixel(line, 216)) > 128)
                    assertSameCrop(foreground, mode)
                }
                if (Build.VERSION.SDK_INT >= 33) assertSameCrop(icon.monochrome!!.render(432), mode)
            }
        }
    }

    @Test fun switchingPortraitLeavesOneLauncherAliasEnabled() {
        val intent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER).setPackage(context.packageName)
        fun selected() = context.packageManager.queryIntentActivities(intent, 0).single().activityInfo
        val original = (context.applicationContext as FixerApplication).library.state.value.options
        try {
            val light = Options(portrait = Portrait.INK, theme = ThemeMode.LIGHT)
            Portrait.INK.select(context, light)
            assertEquals(Portrait.INK, Portrait.current(context))
            assertEquals(R.mipmap.launcher_ink_system_light, selected().icon)
            val night = light.copy(theme = ThemeMode.DARK)
            Portrait.INK.select(context, night)
            assertEquals(R.mipmap.launcher_ink_system_dark, selected().icon)
            val custom = night.copy(dynamic = false, seedRgb = 0xDD0040)
            Portrait.INK.select(context, custom)
            assertEquals(R.mipmap.launcher_ink_330_dark, selected().icon)
            Portrait.INK.select(context, custom.copy(seedRgb = 0x808080))
            assertEquals(R.mipmap.launcher_ink_neutral_dark, selected().icon)
            Portrait.INK.select(context, light)
            assertEquals(R.mipmap.launcher_ink_system_light, selected().icon)
            Portrait.SMILE.select(context, light)
            assertEquals(R.mipmap.launcher_smile, selected().icon)
        } finally {
            original.portrait.select(context, original)
        }
    }

    private fun Drawable.render(size: Int) = Bitmap.createBitmap(size, size, Bitmap.Config.ARGB_8888).also {
        setBounds(0, 0, size, size)
        draw(Canvas(it))
    }

    // The color artwork occupies the center 288 px of the 432 px adaptive canvas.
    private fun assertSameCrop(layer: Bitmap, mode: Int) {
        val dark = mode == Configuration.UI_MODE_NIGHT_YES
        val mask = if (dark) R.drawable.reader_ink_night else R.drawable.reader_ink
        val ink = context.getDrawable(mask)!!.render(288)
        var difference = 0L
        for (y in 0 until 288) for (x in 0 until 288) {
            difference += kotlin.math.abs(Color.alpha(ink.getPixel(x, y)) - Color.alpha(layer.getPixel(x + 72, y + 72)))
        }
        assertTrue("Line art shifted relative to the color layer", difference < 288 * 288 * 3)
        // In both appearances the pupil must remain darker than the cheek after tinting.
        fun brightness(x: Int, y: Int): Int {
            val alpha = Color.alpha(layer.getPixel(x + 72, y + 72))
            return if (dark) alpha else 255 - alpha
        }
        assertTrue("Inverted eye", brightness(141, 113) + 120 < brightness(166, 142))
    }
}
