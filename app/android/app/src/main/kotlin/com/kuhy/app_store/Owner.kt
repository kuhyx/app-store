package com.kuhy.app_store

import android.content.Context
import android.net.Uri
import android.os.Bundle
import android.os.ParcelFileDescriptor
import java.io.File

/**
 * Focuser (com.kuhy.focus_owner), the phone's device owner: its `StoreInstallProvider` does for the store what
 * Android lets only a device owner do, install an app without a dialog and open a window from the background.
 * Every call answers false when Focuser is absent, too old or not the device owner.
 */
object Owner {
    const val PACKAGE = "com.kuhy.focus_owner"
    private val uri = Uri.parse("content://$PACKAGE.store")

    fun ready(context: Context): Boolean = ask(context, "ready")

    fun reopen(context: Context): Boolean = ask(context, "reopen")

    /** Blocks until Android is done: not on the main thread. */
    fun install(context: Context, apk: File): Bundle =
        ParcelFileDescriptor.open(apk, ParcelFileDescriptor.MODE_READ_ONLY).use { fd ->
            context.contentResolver.call(uri, "install", null, Bundle().apply { putParcelable("apk", fd) })
        } ?: Bundle()

    private fun ask(context: Context, method: String): Boolean =
        runCatching { context.contentResolver.call(uri, method, null, null)?.getBoolean("ok") }.getOrNull() == true
}
