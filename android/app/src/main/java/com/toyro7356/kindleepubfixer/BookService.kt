package com.toyro7356.kindleepubfixer

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.os.IBinder
import androidx.core.app.NotificationCompat
import com.toyro7356.kindleepubfixer.model.ActivityProgress
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

class BookService : Service() {
    private val library by lazy { (application as FixerApplication).library }
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val manager by lazy { getSystemService(NotificationManager::class.java) }
    private var started = false

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        manager.createNotificationChannel(NotificationChannel(CHANNEL, "书籍处理", NotificationManager.IMPORTANCE_LOW))
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == CANCEL) library.stop()
        if (!started) {
            started = true
            startForeground(ID, notification(library.state.value.progress ?: ActivityProgress("正在整理文件")))
            scope.launch {
                library.state.map { it.progress }.distinctUntilChanged().collect { progress ->
                    if (progress == null) {
                        stopForeground(STOP_FOREGROUND_REMOVE)
                        stopSelf()
                    } else {
                        manager.notify(ID, notification(progress))
                        delay(600)
                    }
                }
            }
        }
        return START_NOT_STICKY
    }

    private fun notification(progress: ActivityProgress): Notification {
        val flags = PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), flags)
        val stop = PendingIntent.getService(this, 1, Intent(this, BookService::class.java).setAction(CANCEL), flags)
        return NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_book)
            .setContentTitle(progress.title)
            .setContentText(progress.detail)
            .setContentIntent(open)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setCategory(NotificationCompat.CATEGORY_PROGRESS)
            .setProgress(100, ((progress.ratio ?: 0f) * 100).toInt(), progress.ratio == null)
            .addAction(R.drawable.ic_close, "取消", stop)
            .build()
    }

    override fun onTimeout(startId: Int, fgsType: Int) {
        library.stop()
        stopSelf()
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    private companion object {
        const val CHANNEL = "epub_jobs"
        const val CANCEL = "cancel_processing"
        const val ID = 101
    }
}
