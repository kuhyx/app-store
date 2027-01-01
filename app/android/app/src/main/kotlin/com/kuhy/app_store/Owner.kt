package com.kuhy.app_store

import android.content.Context
import android.net.Uri
import android.os.Bundle
import android.os.DeadObjectException
import android.os.ParcelFileDescriptor
import android.util.Log
import java.io.File

/**
 * Focuser (com.kuhy.focus_owner), the phone's device owner: its `StoreInstallProvider` does for the store what
 * Android lets only a device owner do, install an app without a dialog and open a window from the background.
 * Every call answers false when Focuser is absent, too old or not the device owner.
 */
object Owner {
    const val PACKAGE = "com.kuhy.focus_owner"
    private const val LOOKS = 30

    fun ready(context: Context): Boolean = ask(context, "ready")

    fun reopen(context: Context): Boolean = ask(context, "reopen")

    /** Whether the app's own window is not in front, by its own word; false from an app that does not know the question. */
    fun closed(context: Context, pkg: String = PACKAGE): Boolean = ask(context, "closed", pkg)

    /** Whether Focuser can open another app's window: one from before 2027-01-01 cannot. */
    fun opens(context: Context): Boolean = ask(context, "open")

    /** Opens [pkg] again where its update closed it, if it was on the screen to the end. Not on the main thread. */
    fun openAgain(context: Context, pkg: String): Boolean = ask(context, "front", pkg) &&
        runCatching { call(context, "open", Bundle().apply { putString("package", pkg) })?.getBoolean("ok") }
            .getOrNull() == true

    /**
     * Whether [pkg] may be closed right now, by its own word; null from an app that does not know the question.
     * On the screen (`front`) only if Focuser can open it again; a closed app needs nobody for that.
     */
    fun still(context: Context, pkg: String): Boolean? =
        runCatching { call(context, "still", null, pkg) }
            .onFailure { Log.w("AppStore", "still $pkg", it) }.getOrNull()
            ?.also { Log.i("AppStore", "still $pkg: ok ${it.getBoolean("ok")}, front ${it.getBoolean("front", true)}") }
            ?.let { it.getBoolean("ok") && (!it.getBoolean("front", true) || opens(context)) }

    /** Blocks until Android is done: not on the main thread. */
    fun install(context: Context, apk: File, pkg: String?): Bundle {
        val before = updated(context)
        return try {
            ParcelFileDescriptor.open(apk, ParcelFileDescriptor.MODE_READ_ONLY).use { fd ->
                call(context, "install", Bundle().apply { putParcelable("apk", fd) })
            } ?: Bundle()
        } catch (e: DeadObjectException) {
            // Its own update ends Focuser before it can answer.
            if (pkg != PACKAGE || !changed(context, before)) throw e
            Bundle().apply { putBoolean("ok", true) }
        }
    }

    private fun updated(context: Context): Long =
        runCatching { context.packageManager.getPackageInfo(PACKAGE, 0).lastUpdateTime }.getOrDefault(0)

    private fun changed(context: Context, before: Long): Boolean {
        repeat(LOOKS) {
            if (updated(context) > before) return true
            Thread.sleep(1_000)
        }
        return false
    }

    /** Unstable: over the usual connection, Android ends the store together with a Focuser that updates itself. */
    private fun call(context: Context, method: String, extras: Bundle?, pkg: String = PACKAGE): Bundle? =
        context.contentResolver.acquireUnstableContentProviderClient(Uri.parse("content://$pkg.store"))
            ?.use { it.call(method, null, extras) }

    private fun ask(context: Context, method: String, pkg: String = PACKAGE): Boolean =
        runCatching { call(context, method, null, pkg)?.getBoolean("ok") }.getOrNull() == true
}
