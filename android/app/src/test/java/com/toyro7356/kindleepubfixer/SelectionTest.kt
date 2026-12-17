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

    @Test fun sanitizesProviderNamesAndRejectsPartialCopies() {
        val label = safeLabel("../书名\\a\u202E.epub")
        assertFalse('/' in label || '\\' in label || '\u202E' in label)
        assertFalse(safeLabel("书".repeat(71) + "📚").last().isHighSurrogate())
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
