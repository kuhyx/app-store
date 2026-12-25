package com.kuhy.app_store

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Build
import android.util.Log
import io.flutter.plugin.common.MethodChannel
import java.util.concurrent.ConcurrentHashMap

/**
 * Receives a PackageInstaller session's status. "Needs the user" opens Android's confirm dialog; the final
 * status answers the Dart call that started the install: {ok, status, message}.
 * Declared in the manifest (not exported), so the mutable PendingIntent is explicit, as Android 14 requires.
 */
class InstallReceiver : BroadcastReceiver() {
    companion object {
        const val ACTION = "com.kuhy.app_store.INSTALL_STATUS"
        val pending = ConcurrentHashMap<Int, Pending>()
        private const val LEFTOVER_MS = 10 * 60 * 1000L

        /** Opens Android's dialog for each install that waits for it; the store is on screen. */
        fun ask(context: Context) {
            for (waiting in pending.values) {
                val dialog = waiting.dialog ?: continue
                waiting.dialog = null
                waiting.asked = true
                context.startActivity(dialog)
            }
            TapNote.confirmed(context)
        }

        /**
         * Drops the store's sessions nobody waits for any more: the process ended during the wait, or Android's dialog
         * was never answered. Each keeps a whole APK on the phone for days (nine of them on kuhy's, 2026-12-23), and
         * only the app that made a session may drop it. A young one may still be going in.
         */
        fun dropLeftovers(context: Context) {
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return
            val installer = context.packageManager.packageInstaller
            val now = System.currentTimeMillis()
            for (session in installer.mySessions) {
                // Getters by name: `session.createdMillis` compiles to a field, and Android 17 has none of them.
                val id = session.getSessionId()
                val age = now - session.getCreatedMillis()
                if (pending.containsKey(id) || age < LEFTOVER_MS) continue
                runCatching { installer.abandonSession(id) }
                    .onSuccess { Log.i("AppStore", "dropped session $id, ${age / 60000} min old") }
                    .onFailure { Log.w("AppStore", "session $id stays", it) }
            }
        }
    }

    /** `auto`: nobody asked for this install, so it never opens a dialog. */
    class Pending(val result: MethodChannel.Result, val auto: Boolean) {
        /** Android's dialog was opened for it. */
        @Volatile var asked = false

        /** Android's dialog, not opened yet: kuhy had left the store. */
        @Volatile var dialog: Intent? = null
    }

    override fun onReceive(context: Context, intent: Intent) {
        val id = intent.getIntExtra(PackageInstaller.EXTRA_SESSION_ID, -1)
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION && pending[id]?.auto == true) {
            // Android wants a tap after all (such as an app built for an old API).
            pending.remove(id)?.result?.success(mapOf("ok" to false, "status" to status, "message" to null))
            runCatching { context.packageManager.packageInstaller.abandonSession(id) }
            return
        }
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            val confirm = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
            } else {
                @Suppress("DEPRECATION")
                intent.getParcelableExtra(Intent.EXTRA_INTENT)
            }
            if (confirm != null) {
                pending[id]?.dialog = confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                if (MainActivity.onScreen) {
                    ask(context)
                } else {
                    // Android opens no dialog for an app that is not on screen: the store opens it when it is again.
                    TapNote.confirm(context)
                    DownloadService.idle()
                }
                return
            }
        }
        val message = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)
        val done = pending.remove(id)
        if (done?.auto == true && status != PackageInstaller.STATUS_SUCCESS) {
            // A wait that ran out (the app was in use) leaves its session open.
            runCatching { context.packageManager.packageInstaller.abandonSession(id) }
        }
        done?.result?.success(
            mapOf("ok" to (status == PackageInstaller.STATUS_SUCCESS), "status" to status, "message" to message),
        )
    }
}
