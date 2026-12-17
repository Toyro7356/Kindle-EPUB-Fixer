package com.toyro7356.kindleepubfixer.engine

import java.io.ByteArrayOutputStream
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import java.util.zip.ZipOutputStream
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class NativeEpubRepairEngineTest {
    @get:Rule val temp = TemporaryFolder()
    private lateinit var contents: ByteArray
    private val engine = NativeEpubRepairEngine()

    private fun book(vararg files: Pair<String, String>) {
        val buffer = ByteArrayOutputStream()
        ZipOutputStream(buffer).use { zip ->
            for ((name, data) in files) {
                zip.putNextEntry(ZipEntry(name))
                zip.write(data.toByteArray())
                zip.closeEntry()
            }
        }
        contents = buffer.toByteArray()
    }

    @Test fun preservesFirstMemberAndWritesMimetypeFirst() {
        book("META-INF/container.xml" to "ok", "a" to "first", "./a" to "duplicate", "__MACOSX/x" to "junk")
        val file = engine.repair(temp.root, "测试.epub") { contents.inputStream() }.output
        ZipFile(file).use { zip ->
            val first = zip.entries().nextElement()
            assertEquals("mimetype", first.name)
            assertEquals(ZipEntry.STORED, first.method)
            assertEquals(3, zip.size())
            assertEquals("first", zip.getInputStream(zip.getEntry("a")).reader().readText())
        }
    }

    @Test fun providerLabelsCannotCreateSubdirectoriesOrReplaceSharedFiles() {
        val folder = temp.newFolder("repaired")
        book("META-INF/container.xml" to "one")
        val first = engine.repair(folder, "same.epub") { contents.inputStream() }.output
        val snapshot = first.readBytes()
        book("META-INF/container.xml" to "two")
        val second = engine.repair(folder, "same.epub") { contents.inputStream() }.output
        assertNotEquals(first, second)
        assertArrayEquals(snapshot, first.readBytes())
        for (label in listOf("sub/book.epub", "sub/../../other.epub", "dir\\file.epub")) {
            val output = engine.repair(folder, label) { contents.inputStream() }.output
            assertEquals(folder.canonicalFile, output.canonicalFile.parentFile)
        }
        assertTrue(folder.listFiles()!!.all { it.isFile })
    }

    @Test fun countsDuplicateAndSkippedEntriesAndCleansUpAfterLimit() {
        book("META-INF/container.xml" to "1", "a" to "2", "./a" to "333", "__MACOSX/x" to "4444")
        for (limited in listOf(
            NativeEpubRepairEngine(maxEntryBytes = 3),
            NativeEpubRepairEngine(maxBookBytes = 4),
            NativeEpubRepairEngine(maxEntries = 3),
        )) {
            assertThrows(IllegalArgumentException::class.java) { limited.repair(temp.root, "big.epub") { contents.inputStream() } }
            assertEquals(0, temp.root.listFiles()!!.size)
        }
        val exact = NativeEpubRepairEngine(maxEntries = 4, maxBookBytes = 9, maxEntryBytes = 4)
        assertTrue(exact.repair(temp.root, "ok.epub") { contents.inputStream() }.output.isFile)
    }

    @Test fun invalidBookLeavesNoOutput() {
        book("document" to "not a book")
        assertThrows(IllegalArgumentException::class.java) { engine.repair(temp.root, "bad.epub") { contents.inputStream() } }
        assertEquals(0, temp.root.listFiles()!!.size)
    }

    @Test fun interruptionLeavesNoPartialBook() {
        book("META-INF/container.xml" to "data")
        assertThrows(IllegalStateException::class.java) {
            engine.repair(temp.root, "cancel.epub", { error("cancel") }) { contents.inputStream() }
        }
        assertEquals(0, temp.root.listFiles()!!.size)
    }
}
