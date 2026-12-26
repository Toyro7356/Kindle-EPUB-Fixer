package com.toyro7356.kindleepubfixer

import com.toyro7356.kindleepubfixer.storage.safeLabel
import com.toyro7356.kindleepubfixer.storage.transfer
import java.io.ByteArrayOutputStream
import org.junit.Assert.*
import org.junit.Test

class SelectionTest {
    @Test fun acceptsKnownDetailAddressesAndNumbers() {
        for (site in Source.entries) {
            assertEquals(site.home + site.example, site.bookUrl(" 123 "))
            assertTrue(site.accepts("123"))
            assertTrue(site.accepts(site.home + site.example + "#catalog"))
            assertFalse(site.accepts(""))
            assertFalse(site.accepts("https://example.org" + site.example))
            assertFalse(site.accepts(site.home + ".invalid" + site.example))
            assertFalse(site.accepts(site.home + ":8080" + site.example))
            assertFalse(site.accepts(site.home.replace("://", "://name@") + site.example))
        }
        assertTrue(Source.MASIRO.accepts("https://masi.ro/admin/novelView?novel_id=54"))
        assertFalse(Source.MASIRO.accepts("https://masiro.me/admin/novelView?novel_id=oops"))
        assertTrue(Source.LIGHT.accepts("https://www.lightnovel.fun/book/98"))
        assertFalse(Source.LIGHT.accepts("https://www.lightnovel.fun/cn/reader/98/101"))
    }

    @Test fun inclusiveRangesAreValidated() {
        assertNull(ConversionState().rangeError)
        assertNull(ConversionState(start = "4", end = "4").rangeError)
        assertNull(ConversionState(end = "6").rangeError)
        assertNotNull(ConversionState(start = "0").rangeError)
        assertNotNull(ConversionState(start = "4", end = "3").rangeError)
        assertNotNull(ConversionState(start = "99999999999999999999").rangeError)
    }

    @Test fun onlyConfirmedAndAffordableQuotesArePayable() {
        val quote = Quote(count = 4, cost = 8, balance = 8, loggedIn = true, resources = false)
        assertTrue(quote.payable)
        assertFalse(quote.copy(balance = 7).payable)
        assertFalse(quote.copy(count = 0).payable)
        assertFalse(quote.copy(cost = -1).payable)
        assertFalse(quote.copy(loggedIn = false).payable)
    }

    @Test fun chapterNumbersFollowSelectedVolumesAndExportMode() {
        val volumes = listOf(Volume("10", "上", 2, "一", "none", "01 上"),
            Volume("20", "下", 1, "一", "none", "01 下"))
        val chapters = listOf(Chapter("一", 0, "10"), Chapter("二", 1, "10"), Chapter("一", 0, "20"))
        val catalog = Catalog("作品", "", "", chapters, volumes, null)
        val merged = ConversionState(catalog = catalog, volumes = setOf("10", "20"))
        assertEquals(listOf(1, 2, 3), merged.positions().map { it.number })
        assertEquals(listOf(1, 2, 1), merged.copy(split = true).positions().map { it.number })
        val last = merged.copy(volumes = setOf("20"))
        assertEquals(ChapterPosition(chapters.last(), 1, "下"), last.positions().single())
        assertEquals("01 下", last.label(volumes.last()))
        assertNotNull(merged.copy(volumeTitles = mapOf("20" to "")).namingError)
        assertNull(last.copy(volumeTitles = mapOf("20" to "")).namingError)
        assertEquals("【完结】自定", last.copy(titleOverride = "【完结】自定").exportTitle)
    }

    @Test fun sanitizesProviderNamesAndRejectsPartialCopies() {
        val label = safeLabel("../书名\\a\u202E.epub")
        assertFalse('/' in label || '\\' in label || '\u202E' in label)
        assertFalse(safeLabel("书".repeat(71) + "📚").last().isHighSurrogate())
        val generated = "书".repeat(76) + "📚 01 下 (2)"
        assertEquals(generated, safeLabel(generated, generated = true))
        val stream = ByteArrayOutputStream()
        val sample = ByteArray(128 * 1024) { it.toByte() }
        transfer(sample.inputStream(), stream, sample.size.toLong())
        assertArrayEquals(sample, stream.toByteArray())
        assertThrows(IllegalArgumentException::class.java) {
            transfer(sample.inputStream(), ByteArrayOutputStream(), 10)
        }
        assertThrows(IllegalArgumentException::class.java) {
            transfer(ByteArray(0).inputStream(), ByteArrayOutputStream(), 10)
        }
    }
}
