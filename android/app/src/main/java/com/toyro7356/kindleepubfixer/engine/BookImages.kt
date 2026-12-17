package com.toyro7356.kindleepubfixer.engine

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import androidx.core.graphics.createBitmap
import java.io.ByteArrayOutputStream
import java.io.File

object BookImages {
    private fun bounds(read: (BitmapFactory.Options) -> Unit): BitmapFactory.Options {
        val options = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        read(options)
        require(options.outWidth > 0 && options.outHeight > 0) { "无法识别图片" }
        require(options.outWidth.toLong() * options.outHeight <= 40_000_000) { "图片尺寸超出安全限制" }
        return options
    }

    private fun probe(data: ByteArray) = bounds { BitmapFactory.decodeByteArray(data, 0, data.size, it) }

    @JvmStatic
    fun dimensions(data: ByteArray) = probe(data).let { intArrayOf(it.outWidth, it.outHeight) }

    @JvmStatic
    fun fileDimensions(path: String) = bounds { BitmapFactory.decodeFile(path, it) }
        .let { intArrayOf(it.outWidth, it.outHeight) }

    @JvmStatic
    fun verifiedFormat(data: ByteArray): String {
        val info = probe(data)
        val type = info.outMimeType?.removePrefix("image/")
        require(type in setOf("png", "jpeg", "webp", "gif")) { "不支持的图片类型" }
        return requireNotNull(type)
    }

    private fun decodeOptions(info: BitmapFactory.Options): BitmapFactory.Options {
        val pixelLimit = (Runtime.getRuntime().maxMemory() / 24).coerceAtMost(16_000_000)
        var sample = 1
        while (info.outWidth.toLong() * info.outHeight / sample / sample > pixelLimit) sample *= 2
        return BitmapFactory.Options().apply { inSampleSize = sample }
    }

    @JvmStatic
    fun firstFrameJpeg(data: ByteArray): ByteArray {
        val frame = BitmapFactory.decodeByteArray(data, 0, data.size, decodeOptions(probe(data)))
            ?: error("无法解码插图")
        try {
            val result = ByteArrayOutputStream()
            val output = if (frame.hasAlpha()) {
                createBitmap(frame.width, frame.height).apply {
                    eraseColor(Color.WHITE)
                    Canvas(this).drawBitmap(frame, 0f, 0f, null)
                }
            } else frame
            try {
                check(output.compress(Bitmap.CompressFormat.JPEG, 92, result)) { "写入插图失败" }
                return result.toByteArray()
            } finally {
                if (output !== frame) output.recycle()
            }
        } finally {
            frame.recycle()
        }
    }

    @JvmStatic
    fun convertWebp(path: String): String {
        val source = File(path)
        val info = bounds { BitmapFactory.decodeFile(path, it) }
        val image = BitmapFactory.decodeFile(path, decodeOptions(info)) ?: error("WebP 解码失败")
        try {
            val ext = if (image.hasAlpha()) "png" else "jpg"
            val format = if (image.hasAlpha()) Bitmap.CompressFormat.PNG else Bitmap.CompressFormat.JPEG
            val target = generateSequence(0) { it + 1 }.map { index ->
                val suffix = if (index == 0) "" else "_$index"
                File(source.parentFile, "${source.nameWithoutExtension}$suffix.$ext")
            }.first { it.createNewFile() }
            target.outputStream().buffered().use {
                check(image.compress(format, 95, it)) { "图片转码失败" }
            }
            return target.path
        } finally {
            image.recycle()
        }
    }
}
