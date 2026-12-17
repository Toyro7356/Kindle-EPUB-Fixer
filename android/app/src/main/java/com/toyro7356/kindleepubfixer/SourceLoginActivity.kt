package com.toyro7356.kindleepubfixer

import android.annotation.SuppressLint
import android.content.Intent
import android.os.Bundle
import android.webkit.CookieManager
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.core.net.toUri
import com.toyro7356.kindleepubfixer.ui.FixerTheme

class SourceLoginActivity : ComponentActivity() {
    private lateinit var site: Source
    private var browser: WebView? = null
    private var canGoBack by mutableStateOf(false)
    private var address by mutableStateOf("")
    private var note by mutableStateOf("")

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val key = intent.getStringExtra("source")
        site = Source.entries.firstOrNull { it.key == key } ?: return finish()
        address = site.home + site.login
        enableEdgeToEdge()
        setContent {
            val library by (application as FixerApplication).library.state.collectAsStateWithLifecycle()
            FixerTheme(library.options) {
                BackHandler(canGoBack) { browser?.goBack() }
                Scaffold(
                    topBar = {
                        TopAppBar(
                            title = { Text("登录 ${site.title}", style = MaterialTheme.typography.titleMedium) },
                            navigationIcon = {
                                IconButton(onClick = { finish() }) { Icon(painterResource(R.drawable.ic_close), "关闭登录") }
                            },
                            actions = {
                                IconButton(onClick = { browser?.reload() }) {
                                    Icon(painterResource(R.drawable.ic_refresh), "重新加载")
                                }
                                TextButton(onClick = ::complete) { Text("完成登录") }
                            },
                        )
                    },
                ) { padding ->
                    Column(Modifier.fillMaxSize().padding(padding).imePadding()) {
                        Text(
                            note.ifBlank { "仅在 ${address.toUri().host} 登录，完成后点右上角" },
                            Modifier.padding(start = 20.dp, end = 20.dp, bottom = 10.dp),
                            style = MaterialTheme.typography.bodySmall,
                            color = if (note.isBlank()) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.error,
                        )
                        AndroidView(
                            factory = { createBrowser(savedInstanceState) },
                            modifier = Modifier.fillMaxSize(),
                            onRelease = { view -> browser = null; view.stopLoading(); view.destroy() },
                        )
                    }
                }
            }
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun createBrowser(saved: Bundle?): WebView = WebView(this).apply {
        browser = this
        settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            javaScriptCanOpenWindowsAutomatically = false
        }
        CookieManager.getInstance().setAcceptThirdPartyCookies(this, false)
        webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                if (!request.isForMainFrame) return false
                if (site.owns(request.url.toString())) return false
                note = "已阻止跳转至书源以外的页面"
                return true
            }

            override fun onPageFinished(view: WebView, url: String) {
                if (site.owns(url)) address = url
                canGoBack = view.canGoBack()
            }
        }
        if (saved == null || restoreState(saved) == null) loadUrl(address)
    }

    private fun complete() {
        val view = browser ?: return
        val current = view.url.orEmpty()
        val manager = CookieManager.getInstance()
        if (!site.owns(current) || manager.getCookie(current).isNullOrBlank()) {
            note = "没有可用的站内登录状态，请先在网页上登录"
            return
        }
        setResult(RESULT_OK, Intent().putExtra("source", site.key).putExtra("agent", view.settings.userAgentString))
        finish()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        browser?.saveState(outState)
        super.onSaveInstanceState(outState)
    }
}
