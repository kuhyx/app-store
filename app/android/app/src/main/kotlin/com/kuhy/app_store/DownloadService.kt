package com.kuhy.app_store

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.util.Log

/**
 * Holds the store awake while its window installs something, also when kuhy leaves it: without a foreground service
 * Android 17 cuts a store in the background off the network after 6 s and freezes it after 70 s. Dart holds and lets go
 * (`hold`, `letGo` of PmChannel). The background updates need none: Android holds their job.
 */
class DownloadService : Service() {
    companion object {
        private const val CHANNEL = "downloads"
        private const val NOTE_ID = 2
        private const val AWAKE_MS = 15 * 60 * 1000L

        // All three only touched on the main thread. The installs, and runs of several, going on:
        private var holds = 0
        private var up = false
        private var awake: PowerManager.WakeLock? = null

        /** The window installs something: the background run then leaves the store's own update for later. */
        val busy get() = holds > 0

        /**
         * Android refuses the service when the store is not on screen; the install then goes on unheld, as it always
         * did, and the next one asks again. Each hold keeps the processor awake for [AWAKE_MS] more at most.
         */
        fun hold(context: Context) {
            holds++
            val lock = awake ?: context.applicationContext.getSystemService(PowerManager::class.java)
                .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "AppStore:download")
                .apply { setReferenceCounted(false) }.also { awake = it }
            lock.acquire(AWAKE_MS)
            if (up) return
            val intent = Intent(context, DownloadService::class.java)
            runCatching {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) context.startForegroundService(intent)
                else context.startService(intent)
            }.onFailure { Log.w("AppStore", "download not held", it) }
        }

        fun letGo(context: Context) {
            if (holds == 0 || --holds > 0) return
            stopping(context)
        }

        /** Nothing goes on until kuhy taps, so the phone may sleep. */
        fun idle() {
            awake?.release()
        }

        /** The window is gone and its engine with it, so nothing downloads any more. */
        fun drop(context: Context) {
            if (holds == 0) return
            holds = 0
            stopping(context)
        }

        // Not stopService: a service that has not come to startForeground yet would crash the store.
        private fun stopping(context: Context) {
            idle()
            runCatching { context.startService(Intent(context, DownloadService::class.java)) }
                .onFailure { Log.w("AppStore", "download service", it) }
        }
    }

    override fun onCreate() {
        super.onCreate()
        up = true
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTE_ID, note(), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        } else {
            startForeground(NOTE_ID, note())
        }
        if (holds == 0) stopSelf()
        return START_NOT_STICKY
    }

    /** Android's limit of six hours a day. */
    override fun onTimeout(startId: Int, fgsType: Int) = stopSelf()

    override fun onDestroy() {
        up = false
        super.onDestroy()
    }

    /** Android shows it only when the download takes over ten seconds. */
    private fun note(): Notification {
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            getSystemService(NotificationManager::class.java).createNotificationChannel(
                NotificationChannel(CHANNEL, "Downloads", NotificationManager.IMPORTANCE_LOW),
            )
            Notification.Builder(this, CHANNEL)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        return builder.setSmallIcon(android.R.drawable.stat_sys_download)
            .setContentTitle("Installing apps")
            .setContentIntent(TapNote.store(this))
            .setOngoing(true)
            .build()
    }
}
