package com.toyro7356.kindleepubfixer

import android.content.Context
import android.content.ContextWrapper
import android.content.res.Configuration
import android.graphics.drawable.AdaptiveIconDrawable
import android.os.Build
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
        val options = Options(theme = ThemeMode.DARK, mode = RepairMode.ZIP, aliases = aliases)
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

    @Test fun allPortraitsResolveInDayAndNightWithThemedLayers() {
        assertEquals(Portrait.SMILE, Options().portrait)
        assertEquals(R.mipmap.launcher_smile, context.applicationInfo.icon)
        val icons = listOf(R.mipmap.launcher_aqua, R.mipmap.launcher_sakura, R.mipmap.launcher_smile,
            R.mipmap.launcher_midnight, R.mipmap.launcher_berry)
        assertEquals(Portrait.entries.size, icons.size)
        for (mode in listOf(Configuration.UI_MODE_NIGHT_NO, Configuration.UI_MODE_NIGHT_YES)) {
            val config = Configuration(context.resources.configuration).apply {
                uiMode = (uiMode and Configuration.UI_MODE_NIGHT_MASK.inv()) or mode
            }
            val theme = context.createConfigurationContext(config)
            icons.forEach { id ->
                val icon = ContextCompat.getDrawable(theme, id) as AdaptiveIconDrawable
                assertNotNull(icon.foreground)
                assertNotNull(icon.background)
                if (Build.VERSION.SDK_INT >= 33) assertNotNull(icon.monochrome)
            }
        }
    }
}
