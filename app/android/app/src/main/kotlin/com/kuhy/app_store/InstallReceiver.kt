package com.kuhy.app_store

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Build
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
    }

    /** `auto`: nobody asked for this install, so it never opens a dialog. */
    class Pending(val result: MethodChannel.Result, val auto: Boolean) {
        /** Android's dialog was opened for it. */
        @Volatile var asked = false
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
                pending[id]?.asked = true
                context.startActivity(confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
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
