package com.kuhy.app_store

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import org.json.JSONObject

object TapNote {
    private const val NOTE_CHANNEL = "updates"
    private const val NOTE_ID = 1
    private const val CONFIRM_ID = 3
    private const val LOGIN_ID = 5 // 2 and 4 are the services'.
    private const val MESSAGE_CHANNEL = "messages"
    private const val MESSAGE_ID = 6
    private const val ASKED = "asked"

    /** A finished download that Android installs only after a tap on its dialog: the store opens that. */
    fun confirm(context: Context) = context.getSystemService(NotificationManager::class.java).notify(
        CONFIRM_ID,
        builder(context).setSmallIcon(android.R.drawable.stat_sys_download_done)
            .setContentTitle("Downloaded: tap to install")
            .setContentIntent(store(context))
            .setAutoCancel(true)
            .build(),
    )

    fun confirmed(context: Context) =
        context.getSystemService(NotificationManager::class.java).cancel(CONFIRM_ID)

    /**
     * WakeService lacks a login, which only TodoImpl can give: it hands its own over when kuhy opens it. Once for each
     * build of the store, as one he swiped away should not come back at every background run.
     */
    fun askLogin(context: Context) {
        val manager = context.getSystemService(NotificationManager::class.java)
        val build = context.packageManager.getPackageInfo(context.packageName, 0).lastUpdateTime
        if (!manager.areNotificationsEnabled() || login(context).getLong(ASKED, 0) == build) return
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        val open = context.packageManager.getLaunchIntentForPackage("com.kuhy.todo_implementer")
            ?.let { PendingIntent.getActivity(context, 0, it, flags) }
        val text = "Then new builds and news for your apps arrive at once again"
        manager.notify(
            LOGIN_ID,
            builder(context).setSmallIcon(android.R.drawable.stat_notify_error)
                .setContentTitle("Open TodoImpl once")
                .setContentText(text)
                .setStyle(Notification.BigTextStyle().bigText(text))
                .setContentIntent(open ?: store(context))
                .setAutoCancel(true)
                .build(),
        )
        login(context).edit().putLong(ASKED, build).apply()
    }

    fun loggedIn(context: Context) {
        context.getSystemService(NotificationManager::class.java).cancel(LOGIN_ID)
        login(context).edit().remove(ASKED).apply()
    }

    private fun login(context: Context) = context.getSharedPreferences("wake_login", Context.MODE_PRIVATE)

    /** Opens the store. */
    fun store(context: Context): PendingIntent = PendingIntent.getActivity(
        context, 0, Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )

    /** What the PC has to say (away mode: heat, a reboot), with a sound; a new one replaces the last with its `tag`. */
    fun message(context: Context, tag: String, data: JSONObject) {
        val text = data.optString("body")
        val channel = Triple(MESSAGE_CHANNEL, "Messages from the PC", NotificationManager.IMPORTANCE_HIGH)
        context.getSystemService(NotificationManager::class.java).notify(
            tag,
            MESSAGE_ID,
            builder(context, channel).setSmallIcon(android.R.drawable.stat_notify_error)
                .setContentTitle(data.optString("title"))
                .setContentText(text)
                .setStyle(Notification.BigTextStyle().bigText(text))
                .setContentIntent(store(context))
                .setAutoCancel(true)
                .build(),
        )
    }

    private fun builder(
        context: Context,
        channel: Triple<String, String, Int> =
            Triple(NOTE_CHANNEL, "Updates that need a tap", NotificationManager.IMPORTANCE_LOW),
    ): Notification.Builder {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) {
            @Suppress("DEPRECATION")
            return Notification.Builder(context)
        }
        val (id, name, importance) = channel
        context.getSystemService(NotificationManager::class.java)
            .createNotificationChannel(NotificationChannel(id, name, importance))
        return Notification.Builder(context, id)
    }

    /** One notification naming the updates only a tap can install; no names takes it away. */
    fun show(context: Context, names: List<String>) {
        val manager = context.getSystemService(NotificationManager::class.java)
        if (names.isEmpty()) {
            manager.cancel(NOTE_ID)
            return
        }
        val text = names.joinToString(", ")
        manager.notify(
            NOTE_ID,
            builder(context).setSmallIcon(android.R.drawable.stat_sys_download_done)
                .setContentTitle(if (names.size == 1) "1 update needs a tap" else "${names.size} updates need a tap")
                .setContentText(text)
                .setStyle(Notification.BigTextStyle().bigText(text))
                .setContentIntent(store(context))
                .setAutoCancel(true)
                .build(),
        )
    }
}
