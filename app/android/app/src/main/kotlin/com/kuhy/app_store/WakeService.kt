package com.kuhy.app_store

import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.SystemClock
import android.util.Log

/**
 * Holds the one connection of kuhy's apps (kuhy, 2026-12-28: no Firebase messaging on the phone): the store looks at
 * the shelf the moment a release says so, and a broadcast wakes other apps signed with his key (WakeStream.kt).
 *
 * The type is `specialUse`: `dataSync` ends after six hours a day and may not start at boot. As a foreground service it
 * keeps its network while the phone dozes. An alarm looks after it, see [watch], and another one after the line, see
 * [beat].
 */
class WakeService : Service() {
    companion object {
        /** From TodoImpl, with its login (Push.signIn). */
        private const val LOGIN = "com.kuhy.action.LOGIN"
        private const val CHANNEL = "wake_v1"
        private const val NOTE_ID = 4

        // Android lets a dozing phone run such an alarm once in nine minutes.
        private const val WATCH_MS = 9 * 60_000L
        private const val RETRY_MS = 60_000L

        // Every second beat of Unified (its Beat.kt), so that both wake the radio at the same moment. Android 17 gives
        // a dozing phone's app 72 exact alarms an hour.
        private const val BEAT_MS = 100_000L
        private const val BEAT = "com.kuhy.app_store.BEAT"

        /**
         * Fine to call at any time, also when it runs. Android may refuse it in the background; the alarm then does
         * it. It never throws: the store has to start whatever is wrong here.
         */
        fun start(context: Context) {
            runCatching {
                if (!Push.ready(context)) return
                if (Push.login(context) == null) return TapNote.askLogin(context)
                val intent = Intent(context, WakeService::class.java)
                runCatching {
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) context.startForegroundService(intent)
                    else context.startService(intent)
                }.onFailure {
                    fault(it)
                    watch(context, RETRY_MS)
                }
            }.onFailure(::fault)
        }

        /**
         * The next look at the stream, which may have died while the phone slept; it also starts this service again
         * after Android killed the store. Exact, as only such an alarm may start a foreground service from the
         * background.
         */
        private fun watch(context: Context, inMs: Long) {
            val again = Intent(context, WakeService::class.java)
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            val start = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                PendingIntent.getForegroundService(context, 0, again, flags)
            } else {
                PendingIntent.getService(context, 0, again, flags)
            }
            alarm(context, AlarmManager.ELAPSED_REALTIME_WAKEUP, SystemClock.elapsedRealtime() + inMs, start)
        }

        private fun alarm(context: Context, type: Int, at: Long, what: PendingIntent) {
            val alarms = context.getSystemService(AlarmManager::class.java)
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S || alarms.canScheduleExactAlarms()) {
                alarms.setExactAndAllowWhileIdle(type, at, what)
            } else {
                alarms.setAndAllowWhileIdle(type, at, what)
            }
        }

        private fun fault(e: Throwable) {
            Log.w("AppStore", "wake service: ${e.javaClass.simpleName}")
        }
    }

    // All only touched on the main thread.
    private val main = Handler(Looper.getMainLooper())
    private var stream: WakeStream? = null
    private var network: Network? = null
    private var lastStart = 0

    private val networks = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            main.post {
                val changed = network != this@WakeService.network
                this@WakeService.network = network
                if (changed) stream?.again()
            }
        }

        override fun onLost(network: Network) {
            main.post { if (network == this@WakeService.network) this@WakeService.network = null }
        }
    }

    private val beats = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            stream?.beat()
            beat()
        }
    }

    private val onBeat by lazy {
        val intent = Intent(BEAT).setPackage(packageName).addFlags(Intent.FLAG_RECEIVER_FOREGROUND)
        PendingIntent.getBroadcast(this, 0, intent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
    }

    /** The next question to the database, at a full [BEAT_MS] of the wall clock. */
    private fun beat() {
        val next = (System.currentTimeMillis() / BEAT_MS + 1) * BEAT_MS
        alarm(this, AlarmManager.RTC_WAKEUP, next, onBeat)
    }

    override fun onCreate() {
        super.onCreate()
        val manager = getSystemService(ConnectivityManager::class.java)
        network = manager.activeNetwork // The callback names it at once, which is no change.
        manager.registerDefaultNetworkCallback(networks)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            registerReceiver(beats, IntentFilter(BEAT), RECEIVER_NOT_EXPORTED)
        } else {
            // To beat too often is all that another app could do.
            @Suppress("UnspecifiedRegisterReceiverFlag")
            registerReceiver(beats, IntentFilter(BEAT))
        }
        beat()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        lastStart = startId
        // First, whatever comes next: Android kills an app whose foreground service does not say so in time.
        val up = runCatching { foreground() }.onFailure(::fault).isSuccess
        if (intent?.action == LOGIN) {
            runCatching { if (Push.signIn(this, intent)) TapNote.loggedIn(this) }.onFailure(::fault)
        }
        val login = Push.login(this)
        val root = Push.root(this)
        if (login == null || root == null) return done()
        watch(this, if (up) WATCH_MS else RETRY_MS)
        if (!up) return done()
        val now = stream
        if (now?.login == login && now.root == root) {
            now.check()
        } else {
            now?.close()
            stream = WakeStream(applicationContext, login, root) { main.post { refused(it) } }.also { it.start() }
        }
        return START_STICKY
    }

    /** Only up to the last start seen: Android kills the store if a newer one ends before its `startForeground`. */
    private fun done(): Int {
        stopSelf(lastStart)
        return START_NOT_STICKY
    }

    private fun refused(by: WakeStream) {
        if (by !== stream) return // A new login came meanwhile.
        Log.w("AppStore", "wake service: the login is over")
        stream = null
        Push.signOut(this)
        TapNote.askLogin(this)
        done()
    }

    override fun onDestroy() {
        getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(networks)
        getSystemService(AlarmManager::class.java).cancel(onBeat)
        unregisterReceiver(beats)
        stream?.close()
        stream = null
        super.onDestroy()
    }

    private fun foreground() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            startForeground(NOTE_ID, note(), ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        } else {
            startForeground(NOTE_ID, note())
        }
    }

    private fun note(): Notification {
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(CHANNEL, "Connection", NotificationManager.IMPORTANCE_LOW)
            channel.setShowBadge(false)
            getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
            Notification.Builder(this, CHANNEL)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        return builder.setSmallIcon(android.R.drawable.stat_notify_sync_noanim)
            .setContentTitle("Listening for updates")
            .setContentText("New builds and news for your apps arrive at once")
            .setContentIntent(TapNote.store(this))
            .setOngoing(true)
            .build()
    }
}
