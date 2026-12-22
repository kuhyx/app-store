package com.kuhy.app_store

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build

object TapNote {
    private const val NOTE_CHANNEL = "updates"
    private const val NOTE_ID = 1

    /** One notification naming the updates only a tap can install; no names takes it away. */
    fun show(context: Context, names: List<String>) {
        val manager = context.getSystemService(NotificationManager::class.java)
        if (names.isEmpty()) {
            manager.cancel(NOTE_ID)
            return
        }
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            manager.createNotificationChannel(
                NotificationChannel(NOTE_CHANNEL, "Updates that need a tap", NotificationManager.IMPORTANCE_LOW),
            )
            Notification.Builder(context, NOTE_CHANNEL)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(context)
        }
        val open = PendingIntent.getActivity(
            context, 0, Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val text = names.joinToString(", ")
        manager.notify(
            NOTE_ID,
            builder.setSmallIcon(android.R.drawable.stat_sys_download_done)
                .setContentTitle(if (names.size == 1) "1 update needs a tap" else "${names.size} updates need a tap")
                .setContentText(text)
                .setStyle(Notification.BigTextStyle().bigText(text))
                .setContentIntent(open)
                .setAutoCancel(true)
                .build(),
        )
    }
}
