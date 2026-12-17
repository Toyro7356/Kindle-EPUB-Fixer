package com.toyro7356.kindleepubfixer.engine

import java.io.BufferedInputStream
import java.io.File
import java.io.FileOutputStream
import java.io.InputStream
import java.util.zip.ZipEntry
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream

data class NativeRepairResult(val output: File, val messages: List<String>)

class NativeEpubRepairEngine(
    private val maxEntries: Int = 20_000,
    private val maxEntryBytes: Long = 256L * 1024 * 1024,
    private val maxBookBytes: Long = 2L * 1024 * 1024 * 1024,
) {
    fun repair(
        outputDirectory: File,
        displayName: String,
        checkActive: () -> Unit = {},
        openInput: () -> InputStream,
    ): NativeRepairResult {
        val directory = outputDirectory.canonicalFile
        check(directory.isDirectory || directory.mkdirs()) { "无法创建修复目录" }
        // A FileProvider URI may remain readable after sharing. Never reuse a published path.
        val label = displayName.substringBeforeLast('.').take(40)
            .filter { it.isLetterOrDigit() || it in " -_" }.trim().ifEmpty { "book" }
        val output = File.createTempFile("repaired_" + label + "_", ".epub", directory)
        var complete = false
        try {
            check(output.canonicalFile.parentFile == directory) { "输出目录无效" }
            ZipInputStream(BufferedInputStream(openInput())).use { source ->
                ZipOutputStream(FileOutputStream(output).buffered()).use { target ->
                    target.setLevel(1)
                    copyBook(source, target, checkActive)
                }
            }
            complete = true
        } finally {
            if (!complete) output.delete()
        }

        return NativeRepairResult(
            output = output,
            messages = listOf(
                "已校验 EPUB 容器结构",
                "已将 mimetype 放在 ZIP 首项并使用无压缩存储",
                "已清理重复条目和 macOS 元数据",
                "输出文件：${output.name}",
            ),
        )
    }

    private fun copyBook(source: ZipInputStream, target: ZipOutputStream, checkActive: () -> Unit) {
        val mimetype = "application/epub+zip".toByteArray()
        target.putNextEntry(ZipEntry("mimetype").apply {
            method = ZipEntry.STORED
            size = mimetype.size.toLong()
            crc = crc32(mimetype)
        })
        target.write(mimetype)
        target.closeEntry()

        val seen = hashSetOf("mimetype")
        val buffer = ByteArray(64 * 1024)
        var count = 0
        var total = 0L
        var nameBytes = 0L
        while (true) {
            val entry = source.nextEntry ?: break
            count++
            nameBytes += entry.name.toByteArray().size
            require(count <= maxEntries && nameBytes <= 4 * 1024 * 1024) { "EPUB 条目过多或文件名过长" }
            val name = safeEntryName(entry.name)
            val keep = !entry.isDirectory && name.isNotEmpty() && !name.startsWith("__MACOSX/") &&
                name.substringAfterLast('/') != ".DS_Store" && seen.add(name)
            if (keep) target.putNextEntry(ZipEntry(name))

            // Count skipped and duplicate entries too. nextEntry() would otherwise drain them.
            var size = 0L
            while (true) {
                checkActive()
                val read = source.read(buffer)
                if (read < 0) break
                size += read
                total += read
                require(size <= maxEntryBytes && total <= maxBookBytes) { "EPUB 解压后超出安全大小限制" }
                if (keep) target.write(buffer, 0, read)
            }
            if (keep) target.closeEntry()
        }
        require("META-INF/container.xml" in seen) { "缺少 META-INF/container.xml，文件不是有效 EPUB" }
    }

    private fun safeEntryName(name: String): String {
        val path = name.replace('\\', '/')
        val parts = path.split('/')
        require(!path.startsWith('/') && ".." !in parts && ':' !in path && parts.size <= 65) { "EPUB 路径无效" }
        return parts.filter { it.isNotEmpty() && it != "." }.joinToString("/")
    }

    private fun crc32(bytes: ByteArray): Long {
        val checksum = java.util.zip.CRC32()
        checksum.update(bytes)
        return checksum.value
    }
}
