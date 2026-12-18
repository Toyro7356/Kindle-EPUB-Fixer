package com.toyro7356.kindleepubfixer

import android.Manifest
import android.content.ClipData
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.*
import androidx.compose.material3.adaptive.navigationsuite.NavigationSuiteItem
import androidx.compose.material3.adaptive.navigationsuite.NavigationSuiteScaffold
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.unit.dp
import androidx.core.content.FileProvider
import androidx.core.content.IntentCompat
import androidx.core.content.edit
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.toyro7356.kindleepubfixer.model.Book
import com.toyro7356.kindleepubfixer.storage.EPUB_MIME
import com.toyro7356.kindleepubfixer.ui.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.collectLatest

private enum class Page(val label: String, val icon: Int) {
    REPAIR("修复", R.drawable.ic_repair),
    CONVERT("转制", R.drawable.ic_globe),
    SHELF("书架", R.drawable.ic_books),
    SETTINGS("设置", R.drawable.ic_settings),
}

class MainActivity : ComponentActivity() {
    private val app get() = application as FixerApplication
    private val incoming = MutableStateFlow<Intent?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        val splash = installSplashScreen()
        super.onCreate(savedInstanceState)
        val deadline = android.os.SystemClock.uptimeMillis() + 600
        splash.setKeepOnScreenCondition {
            !app.library.state.value.loaded && android.os.SystemClock.uptimeMillis() < deadline
        }
        enableEdgeToEdge()
        if (savedInstanceState == null) incoming.value = intent
        setContent {
            val state = app.library.state.collectAsStateWithLifecycle()
            val options by remember { derivedStateOf { state.value.options } }
            FixerTheme(options) { dark ->
                LaunchedEffect(dark) {
                    val style = SystemBarStyle.auto(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT) { dark }
                    enableEdgeToEdge(style, style)
                }
                Home()
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        incoming.value = intent
    }

    private fun accept(intent: Intent): Page? {
        val uris = when (intent.action) {
            Intent.ACTION_VIEW -> listOfNotNull(intent.data)
            Intent.ACTION_SEND_MULTIPLE -> IntentCompat.getParcelableArrayListExtra(
                intent, Intent.EXTRA_STREAM, Uri::class.java
            ).orEmpty()
            Intent.ACTION_SEND -> {
                if (intent.type == "text/plain") {
                    val text = intent.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString().orEmpty().take(4096)
                    val link = Regex("""https?://[^\s，。】）]+""").find(text)?.value.orEmpty()
                    val source = Source.entries.firstOrNull { it.accepts(link) && link.startsWith("http") }
                    if (source == null) app.library.notice("未识别到支持的书籍地址")
                    else app.conversion.choose(source, link)
                    return Page.CONVERT
                }
                listOfNotNull(IntentCompat.getParcelableExtra(intent, Intent.EXTRA_STREAM, Uri::class.java))
            }
            else -> return null
        }
        val files = uris.filter { it.scheme == "content" && it.authority != "$packageName.fileprovider" }
        if (files.isEmpty()) app.library.notice("请选择可读取的 EPUB 文件") else app.library.add(files)
        return Page.REPAIR
    }

    private fun send(books: List<Book>, view: Boolean = false) {
        if (books.isEmpty()) return
        try {
            val uris = ArrayList(books.map {
                FileProvider.getUriForFile(this, "$packageName.fileprovider", it.file, it.name)
            })
            val action = when {
                view -> Intent.ACTION_VIEW
                uris.size > 1 -> Intent.ACTION_SEND_MULTIPLE
                else -> Intent.ACTION_SEND
            }
            val outgoing = Intent(action).apply {
                if (view) setDataAndType(uris.first(), EPUB_MIME)
                else {
                    type = EPUB_MIME
                    if (uris.size > 1) putParcelableArrayListExtra(Intent.EXTRA_STREAM, uris)
                    else putExtra(Intent.EXTRA_STREAM, uris.first())
                }
                clipData = ClipData.newUri(contentResolver, books.first().name, uris.first()).apply {
                    uris.drop(1).forEach { addItem(ClipData.Item(it)) }
                }
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            val chooser = Intent.createChooser(outgoing, if (view) "打开 EPUB" else "分享 EPUB")
            chooser.putExtra(Intent.EXTRA_EXCLUDE_COMPONENTS, arrayOf(componentName))
            startActivity(chooser)
        } catch (_: RuntimeException) {
            app.library.notice("请检查文件或安装支持 EPUB 的应用")
        }
    }

    @Composable
    private fun Home() {
        val library = app.library
        val state by library.state.collectAsStateWithLifecycle()
        val conversion by app.conversion.state.collectAsStateWithLifecycle()
        val incomingIntent by incoming.collectAsStateWithLifecycle()
        var page by rememberSaveable { mutableStateOf(Page.REPAIR) }
        var detail by rememberSaveable { mutableStateOf<String?>(null) }
        var saveId by rememberSaveable { mutableStateOf<String?>(null) }
        var showLogs by rememberSaveable { mutableStateOf(false) }
        val snackbar = remember { SnackbarHostState() }
        val holder = rememberSaveableStateHolder()
        val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { library.add(it) }
        val folder = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { it?.let(library::folder) }
        val font = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { it?.let(library::importFont) }
        val save = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument(EPUB_MIME)) { target ->
            val book = library.state.value.books.find { it.id == saveId }
            if (target != null && book != null) library.copy(book, target)
            saveId = null
        }
        val login = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
            val data = result.data
            if (result.resultCode == RESULT_OK && data != null) {
                val source = Source.entries.find { it.key == data.getStringExtra("source") }
                if (source != null) app.conversion.session(source, data.getStringExtra("agent").orEmpty())
            }
        }
        val notifications = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {}
        val requestNotifications: () -> Unit = {
            if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED &&
                !getPreferences(MODE_PRIVATE).getBoolean("notificationPrompt", false)) {
                getPreferences(MODE_PRIVATE).edit { putBoolean("notificationPrompt", true) }
                notifications.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        }
        val pick = { picker.launch(arrayOf(EPUB_MIME, "application/zip", "application/octet-stream")) }
        LaunchedEffect(incomingIntent, state.busy) {
            if (!state.busy) incomingIntent?.let {
                incoming.value = null
                try {
                    accept(it)?.let { destination ->
                        detail = null
                        page = destination
                    }
                } catch (_: RuntimeException) {
                    library.notice("无法接收分享，请从设备中选择文件")
                }
            }
        }
        LaunchedEffect(library) {
            library.messages.collectLatest { snackbar.showSnackbar(it, withDismissAction = true) }
        }
        BackHandler(page != Page.REPAIR) { page = Page.REPAIR }

        NavigationSuiteScaffold(navigationItems = {
            Page.entries.forEach { item ->
                NavigationSuiteItem(
                    selected = item == page,
                    onClick = { page = item },
                    icon = { Icon(painterResource(item.icon), contentDescription = null) },
                    label = { Text(item.label) },
                )
            }
        }) {
            Scaffold(
                modifier = Modifier.imePadding(),
                containerColor = MaterialTheme.colorScheme.surface,
                snackbarHost = { SnackbarHost(snackbar) },
                bottomBar = {
                    state.progress?.let { progress ->
                        ProgressBar(progress, onCancel = library::stop, onLogs = { showLogs = true })
                    }
                },
            ) { padding ->
                Box(
                    Modifier.fillMaxSize().padding(padding).consumeWindowInsets(padding),
                    contentAlignment = Alignment.TopCenter,
                ) {
                    Box(Modifier.widthIn(max = 1000.dp).fillMaxWidth()) {
                        holder.SaveableStateProvider(page.name) {
                            when (page) {
                                Page.REPAIR -> RepairPage(
                                    state, library, pick,
                                    onRepair = { id -> requestNotifications(); library.repair(id) },
                                    onDetails = { detail = it },
                                    onLogs = { showLogs = true },
                                    onSettings = { page = Page.SETTINGS },
                                    onShelf = { page = Page.SHELF },
                                )
                                Page.CONVERT -> ConversionPage(
                                    conversion, state, app.conversion, library,
                                    onLogin = { source ->
                                        login.launch(Intent(this@MainActivity, SourceLoginActivity::class.java)
                                            .putExtra("source", source.key))
                                    },
                                    onDetails = { detail = it },
                                    onStart = requestNotifications,
                                    onLogs = { showLogs = true },
                                )
                                Page.SHELF -> ShelfPage(state, library, onDetails = { detail = it },
                                    onOpen = { send(listOf(it), true) }, onShare = { send(it) },
                                    onRepair = { page = Page.REPAIR })
                                Page.SETTINGS -> SettingsPage(
                                    state, library, app.conversion, onFolder = { folder.launch(null) },
                                    onFont = { font.launch(arrayOf("*/*")) },
                                )
                            }
                        }
                    }
                }
            }
        }
        if (showLogs) LogDialog(state.logs, "任务日志") { showLogs = false }
        state.books.find { it.id == detail }?.let { book ->
            BookDialog(book, state.busy, onDismiss = { detail = null },
                onOpen = { send(listOf(book), true) }, onShare = { send(listOf(book)) },
                onSave = { saveId = book.id; save.launch(book.name) },
                onRemove = { detail = null; library.delete(setOf(book.id)) })
        }
    }
}
