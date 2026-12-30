package com.toyro7356.kindleepubfixer

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Color
import android.os.Build
import androidx.core.content.FileProvider
import androidx.core.graphics.createBitmap
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import com.toyro7356.kindleepubfixer.engine.BookEngine
import com.toyro7356.kindleepubfixer.engine.BookImages
import com.toyro7356.kindleepubfixer.engine.MobileCallbacks
import com.toyro7356.kindleepubfixer.storage.BookStorage
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.concurrent.atomic.AtomicBoolean
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import java.util.zip.ZipOutputStream
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class EngineDeviceTest {
    private val context: Context get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val storage by lazy { BookStorage(context) }

    @Test fun embeddedEngineRepairsBookAndPublishesReadableContentUri() {
        val library = (context.applicationContext as FixerApplication).library
        repeat(200) {
            if (!library.state.value.loaded) Thread.sleep(10)
        }
        val messages = mutableListOf<String>()
        storage.prepareFonts(library.state.value.options)
        storage.work { folder ->
            val source = File(folder, "original.epub")
            ZipOutputStream(source.outputStream()).use { archive ->
                fun write(name: String, text: String) {
                    archive.putNextEntry(ZipEntry(name))
                    archive.write(text.toByteArray())
                    archive.closeEntry()
                }
                write("META-INF/container.xml",
                    """<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
                    <rootfiles><rootfile full-path="OPS/book.opf" media-type="application/oebps-package+xml"/></rootfiles>
                    </container>""")
                write("OPS/book.opf", """<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
                    <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>安卓样书</dc:title>
                    <dc:language>zh-CN</dc:language><dc:identifier id="id">fixture</dc:identifier></metadata>
                    <manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>
                    <item id="image" href="image.webp" media-type="image/webp"/></manifest>
                    <spine><itemref idref="a"/></spine></package>""")
                write("OPS/a.xhtml", """<html xmlns="http://www.w3.org/1999/xhtml"><head><title>第一章</title></head>
                    <body><p>测试内容。</p><img src="image.webp" alt="插图"/></body></html>""")
                write("mimetype", "broken")
                archive.putNextEntry(ZipEntry("OPS/image.webp"))
                archive.write(webp())
                archive.closeEntry()
            }
            val original = source.readBytes()
            val callbacks = MobileCallbacks(AtomicBoolean(false)) { messages += it }
            val engine = BookEngine(context)
            val request = JSONObject().put("operation", "repair").put("input", source.path).put("fonts", storage.fonts.path)
            val result = engine.execute(request, folder, callbacks)
            assertTrue(messages.any { it.contains("[识别]") && it.contains("置信度") })
            assertArrayEquals(original, source.readBytes())
            val repaired = folder.resolve(result.getJSONArray("outputs").getString(0))
            ZipFile(repaired).use { archive ->
                val first = archive.entries().nextElement()
                assertEquals("mimetype", first.name)
                assertEquals(ZipEntry.STORED, first.method)
                assertNull(archive.getEntry("OPS/image.webp"))
                assertTrue(archive.getEntry("OPS/image.png") != null || archive.getEntry("OPS/image.jpg") != null)
                val chapter = archive.getInputStream(archive.getEntry("OPS/a.xhtml")).bufferedReader().use { it.readText() }
                assertFalse(chapter.contains("image.webp"))
                assertTrue(chapter.contains("测试内容"))
            }
            val book = storage.publish(repaired, "示例.epub", "device test", messages)
            try {
                val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", book.file, book.name)
                assertEquals("content", uri.scheme)
                val bytes = context.contentResolver.openInputStream(uri)!!.use { it.readBytes() }
                assertArrayEquals(book.file.readBytes(), bytes)
                assertThrows(IllegalArgumentException::class.java) {
                    FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", source)
                }
            } finally {
                requireNotNull(book.file.parentFile).deleteRecursively()
            }
        }
    }

    @Test fun traditionalNovelKeepsRtlTextWithKindlePageHint() {
        val text = "這本書寫的是我們從山城出發的故事。".repeat(20)
        val css = ".vrtl { -epub-writing-mode: vertical-rl; }"
        storage.work { folder ->
            val source = File(folder, "vertical.epub")
            ZipOutputStream(source.outputStream()).use { archive ->
                fun write(path: String, data: String) {
                    archive.putNextEntry(ZipEntry(path))
                    archive.write(data.toByteArray())
                    archive.closeEntry()
                }
                write("mimetype", "application/epub+zip")
                write("META-INF/container.xml", """<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
                    <rootfiles><rootfile full-path="book.opf" media-type="application/oebps-package+xml"/></rootfiles>
                    </container>""")
                write("book.opf", """<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
                    <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>山城</dc:title>
                    <dc:language>zh-TW</dc:language><dc:identifier id="id">test</dc:identifier></metadata>
                    <manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>
                    <item id="s" href="a.css" media-type="text/css"/></manifest>
                    <spine page-progression-direction="rtl"><itemref idref="a"/></spine></package>""")
                write("a.xhtml", """<html xmlns="http://www.w3.org/1999/xhtml" class="vrtl" lang="zh-TW">
                    <head><title>山城</title><link rel="stylesheet" href="a.css"/></head><body><p>$text</p></body></html>""")
                write("a.css", css)
            }
            val request = JSONObject().put("operation", "repair").put("input", source.path).put("fonts", storage.fonts.path)
            val result = BookEngine(context).execute(request, folder, MobileCallbacks(AtomicBoolean(false)) {})
            ZipFile(folder.resolve(result.getJSONArray("outputs").getString(0))).use { book ->
                fun read(name: String) = book.getInputStream(book.getEntry(name)).bufferedReader().use { it.readText() }
                val opf = read("book.opf")
                assertTrue(opf.contains("""page-progression-direction="rtl""""))
                assertTrue(opf.contains("""name="primary-writing-mode" content="horizontal-rl""""))
                assertEquals(css, read("a.css"))
                assertTrue(read("a.xhtml").contains(text))
            }
        }
    }

    @Test fun novelMarkupWithEmojiAndSupplementaryKanjiUsesUtf8() {
        if (!Python.isStarted()) Python.start(AndroidPlatform(context))
        val parser = Python.getInstance().getModule("src.novel_html")
        val title = "书馆 📚 𠮷野"
        val doc = parser.callAttr("document", "<html><body><h2>$title</h2></body></html>")
        assertEquals(title, doc.callAttr("xpath", "string(//h2)").toString())
        val paragraph = parser.callAttr("fragment", "<p>$title</p><p>第二段</p>")
        assertEquals(title + "第二段", paragraph.callAttr("text_content").toString())
    }

    @Test fun embeddedCatalogRoundTripKeepsParentsEvidenceAndManualNames() {
        if (!Python.isStarted()) Python.start(AndroidPlatform(context))
        val py = Python.getInstance()
        val json = py.getModule("json")
        val mobile = py.getModule("mobile")
        val doc = py.getModule("src.novel_html").callAttr("document", """
            <div class="n-h"><div class="novel-title">山谷 📚 | 完结</div></div>
            <script id="f-chapters-json">
            [{"id":1,"title":"本篇"},{"id":2,"title":"外传"},
             {"id":3,"title":"第1卷","parent_id":1},{"id":4,"title":"第一卷","parent_id":2}]
            </script>
            <script id="chapters-json">
            [{"id":5,"title":"序章","parent_id":3},{"id":6,"title":"番外","parent_id":4}]
            </script>
        """.trimIndent())
        val url = Source.MASIRO.bookUrl("1")
        val info = py.getModule("src.sources.masiro.parser").callAttr("parse_book_info", doc, url,
            py.getModule("builtins")["str"])
        val directory = py.getModule("src.novel_catalog")["NovelCatalog"]!!.callAttr("from_info", info)
        val preview = mobile.callAttr("_catalog", directory.callAttr("preview"))
        val catalog = readCatalog(JSONObject(json.callAttr("dumps", preview).toString()))
        assertEquals("山谷 📚", catalog.title)
        assertTrue(catalog.evidence.contains("完结"))
        assertTrue(catalog.volumes.all { it.evidence.contains("置信度高") })
        val selection = ConversionState(source = Source.MASIRO, input = url, catalog = catalog, split = true,
            titleOverride = "【完结】自选", volumes = setOf("4", "3"), volumeTitles = mapOf("4" to "01 台版"))
        assertEquals(listOf("本篇 01", "外传 01 台版"), selection.selectedVolumes.map(selection::fullLabel))
        assertEquals(listOf(1, 1), selection.positions().map { it.number })
        val request = json.callAttr("loads", selection.payload("convert").toString())
        val parts = directory.callAttr("plan", mobile.callAttr("_options", request), true).asList()
        val emptyBook = py.getModule("src.novel_source").callAttr("NovelBook", "", "", url)
        assertEquals(listOf("【完结】自选 本篇 01", "【完结】自选 外传 01 台版"),
            parts.map { it.callAttr("apply", emptyBook)["title"].toString() })
    }

    @Test fun imageCodecAndBundledFontAreAvailable() {
        val image = webp()
        assertEquals("webp", BookImages.verifiedFormat(image))
        assertArrayEquals(intArrayOf(32, 42), BookImages.dimensions(image))
        assertEquals("jpeg", BookImages.verifiedFormat(BookImages.firstFrameJpeg(image)))
        storage.work { folder ->
            val sample = folder.resolve("font.ttf")
            context.assets.open("fonts/common/ZhuqueFangsong-Regular.ttf").use { input ->
                sample.outputStream().use { input.copyTo(it) }
            }
            val result = BookEngine(context).execute(
                JSONObject().put("operation", "font").put("path", sample.path), folder,
                MobileCallbacks(AtomicBoolean(false)) {},
            )
            assertTrue(result.getString("name").isNotBlank())
        }
    }

    @Test fun paymentPayloadNeverReusesEditedSelection() {
        val quote = Quote(2, 5, 10, true, false)
        val state = ConversionState(
            source = Source.LIGHT, input = "879", volumes = setOf("9"), overrides = mapOf("9" to true, "2" to false),
            quote = quote, start = "1", end = "3",
        )
        assertFalse(state.payload("convert").has("approval"))
        assertEquals(1, state.payload("convert").getJSONObject("overrides").length())
        assertEquals(5, state.payload("convert", quote).getJSONObject("approval").getInt("total_cost"))
        assertThrows(IllegalArgumentException::class.java) { state.copy(quote = null).payload("convert", quote) }
        assertThrows(IllegalArgumentException::class.java) {
            state.copy(resources = setOf("8")).payload("unlock", quote)
        }
    }

    private fun webp(): ByteArray {
        val bitmap = createBitmap(32, 42)
        bitmap.eraseColor(Color.CYAN)
        val buffer = ByteArrayOutputStream()
        if (Build.VERSION.SDK_INT >= 30) {
            check(bitmap.compress(Bitmap.CompressFormat.WEBP_LOSSLESS, 100, buffer))
        } else {
            @Suppress("DEPRECATION")
            check(bitmap.compress(Bitmap.CompressFormat.WEBP, 100, buffer))
        }
        bitmap.recycle()
        return buffer.toByteArray()
    }
}
