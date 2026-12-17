package com.toyro7356.kindleepubfixer.engine

import android.content.Context
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File
import java.util.concurrent.CancellationException
import java.util.concurrent.atomic.AtomicBoolean
import org.json.JSONObject

class MobileCallbacks(private val cancel: AtomicBoolean, private val logger: (String) -> Unit) {
    fun stopped() = cancel.get()
    fun checkActive() {
        if (stopped()) throw CancellationException()
    }
    fun report(line: String) = logger(line)
}

class BookEngine(private val context: Context) {
    private val module by lazy {
        if (!Python.isStarted()) Python.start(AndroidPlatform(context))
        Python.getInstance().getModule("mobile")
    }

    fun execute(
        request: JSONObject,
        folder: File,
        callbacks: MobileCallbacks,
        cookie: String = "",
        userAgent: String = "",
    ): JSONObject {
        callbacks.checkActive()
        val payload = request.put("work", folder.absolutePath).put("output", folder.absolutePath)
        val response = module.callAttr("execute", payload.toString(), cookie, userAgent, callbacks)
        val data = JSONObject(response.toString())
        if (data.optBoolean("cancelled")) throw CancellationException()
        if (data.has("error")) error(data.getString("error"))
        return data
    }
}
