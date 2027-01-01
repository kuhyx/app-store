package com.kuhy.app_store

import android.app.Activity
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import io.flutter.plugin.common.MethodChannel
import java.io.File
import kotlin.concurrent.thread

/** Puts an APK in, for [PmChannel]: through a PackageInstaller session, or through the device owner ([Owner]). */
class Installer(private val context: Context) {
    private companion object {
        const val IDLE_TIMEOUT_MS = 60_000L
        const val WATCH_MS = 1_500L
        const val GONE_LOOKS = 3
        const val DISMISSED_LOOKS = 20
    }

    private val packageManager = context.packageManager
    private val packageName = context.packageName

    fun installedByUs(pkg: String): Boolean = Build.VERSION.SDK_INT >= Build.VERSION_CODES.R &&
        packageManager.getInstallSourceInfo(pkg).installingPackageName == packageName

    /**
     * An app the store did not install: the device owner puts it in with no dialog and makes it the store's. It
     * cannot wait for the app to be unused: the Dart side asks `free` ([InUse]) first. A Focuser before
     * 2026-12-23 refuses its own update: `refused` then does it Android's way, with a tap.
     */
    private fun installByOwner(file: File, target: String?, result: MethodChannel.Result, refused: () -> Unit) {
        val main = Handler(Looper.getMainLooper())
        thread {
            val done = runCatching { Owner.install(context, file, target) }
            main.post {
                val ok = done.getOrNull()?.getBoolean("ok") == true
                val message = done.exceptionOrNull()?.message ?: done.getOrNull()?.getString("message")
                if (!ok && target == Owner.PACKAGE) refused() else result.success(mapOf("ok" to ok, "message" to message))
            }
        }
    }

    /**
     * Android's final word can get lost (Homer, 2026-12-22: installed, yet "installing" for good). So look: a
     * session that is gone is over, and one whose dialog has long been gone with the store in front was not
     * confirmed. `gone` and `dismissed` count the looks in a row that found that: the usual answer comes first,
     * and a big app may still be going in after its dialog closed.
     */
    private fun watch(id: Int, target: String?, started: Long, gone: Int = 0, dismissed: Int = 0) {
        Handler(Looper.getMainLooper()).postDelayed({
            val waiting = InstallReceiver.pending[id] ?: return@postDelayed
            val isGone = packageManager.packageInstaller.getSessionInfo(id) == null
            val isDismissed = !isGone && waiting.asked && (context as? Activity)?.hasWindowFocus() == true
            val goneNow = if (isGone) gone + 1 else 0
            val dismissedNow = if (isDismissed) dismissed + 1 else 0
            if (goneNow < GONE_LOOKS && dismissedNow < DISMISSED_LOOKS) {
                watch(id, target, started, goneNow, dismissedNow)
                return@postDelayed
            }
            InstallReceiver.pending.remove(id) ?: return@postDelayed
            if (isDismissed) runCatching { packageManager.packageInstaller.abandonSession(id) }
            val ok = isGone && target != null &&
                runCatching { packageManager.getPackageInfo(target, 0).lastUpdateTime >= started }.getOrDefault(false)
            waiting.result.success(mapOf("ok" to ok, "message" to if (ok) null else "Retry"))
        }, WATCH_MS)
    }

    /**
     * One PackageInstaller session; the result arrives once Android reports the final status. An `auto` install
     * never opens a dialog, and from API 34 waits until the app is not in use (an update closes it).
     */
    fun install(path: String, auto: Boolean, result: MethodChannel.Result) {
        val apk = packageManager.getPackageArchiveInfo(path, PackageManager.GET_META_DATA)
        if (!auto || apk == null) return commit(path, apk?.packageName, auto, result)
        val target = apk.packageName
        // Asked again: kuhy may have opened the app during the download.
        val restarts = apk.applicationInfo?.metaData?.getBoolean(InUse.RESTARTS) ?: false
        val inUse = InUse(context)
        val picks = inUse.picksMoment(target)
        val go = { free: Boolean ->
            if (!free) {
                result.success(mapOf("ok" to false, "message" to "busy"))
            } else {
                try {
                    commit(path, target, auto = true, if (picks) OpenAgain(target, result) else result, picks)
                } catch (e: Exception) {
                    result.error("pm", e.message ?: e.javaClass.simpleName, null)
                }
            }
        }
        if (picks) inUse.moment(target, answer = go) else inUse.free(target, restarts, go)
    }

    /** The app that the update took from the screen comes back before anything else goes on. */
    private inner class OpenAgain(private val pkg: String, private val result: MethodChannel.Result) :
        MethodChannel.Result by result {
        override fun success(answer: Any?) {
            if ((answer as? Map<*, *>)?.get("ok") != true) return result.success(answer)
            val main = Handler(Looper.getMainLooper())
            thread {
                Owner.openAgain(context, pkg)
                main.post { result.success(answer) }
            }
        }
    }

    /** `now`: the app itself has just picked this moment ([InUse.moment]). */
    private fun commit(
        path: String, target: String?, auto: Boolean, result: MethodChannel.Result, now: Boolean = false,
    ) {
        val file = File(path)
        if (target == packageName) ReplacedReceiver.note(context)
        // A lockdown of Focuser hides the store, and Android then forgets that it may install apps: Focuser does it.
        val allowed = packageManager.canRequestPackageInstalls()
        val ours = target == null || allowed && runCatching { installedByUs(target) }.getOrDefault(false)
        if (ours || !Owner.ready(context)) return session(file, target, auto, result, now)
        installByOwner(file, target, result) {
            try {
                session(file, target, auto, result, now)
            } catch (e: Exception) {
                result.error("pm", e.message ?: e.javaClass.simpleName, null)
            }
        }
    }

    private fun session(file: File, target: String?, auto: Boolean, result: MethodChannel.Result, now: Boolean) {
        val installer = packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        params.setSize(file.length())
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        }
        val id = installer.createSession(params)
        InstallReceiver.pending[id] = InstallReceiver.Pending(result, auto)
        try {
            installer.openSession(id).use { session ->
                file.inputStream().use { input ->
                    session.openWrite("base.apk", 0, file.length()).use { out ->
                        input.copyTo(out, 1 shl 16)
                        session.fsync(out)
                    }
                }
                // The copy took a while: he may have begun to tap.
                if (now && target != null && Owner.still(context, target) == false) {
                    InstallReceiver.pending.remove(id)
                    installer.abandonSession(id)
                    return result.success(mapOf("ok" to false, "message" to "busy"))
                }
                val intent = Intent(context, InstallReceiver::class.java).setAction(InstallReceiver.ACTION)
                val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE
                val sender = PendingIntent.getBroadcast(context, id, intent, flags).intentSender
                // Only the installer of record may ask whether an app is in use. Not for Focuser and the store: an app
                // whose service Android holds counts as visible, and it holds Focuser's VPN for good and the store's
                // AutoUpdateJob right now, so the wait ran out each time (kuhy's phone, 2026-12-23). InUse has asked
                // the two themselves just before. The same for an app that says itself that its window is closed.
                if (auto && !now && Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE &&
                    target != null && target != Owner.PACKAGE && target != packageName && installedByUs(target) &&
                    !Owner.closed(context, target)
                ) {
                    // Not the GENTLE_UPDATE preset: it also counts an app that is not even running as in use at
                    // times (seen on API 36), and the update then never goes in. InUse has looked at foreground
                    // services (music, a workout timer) just before.
                    val unused = PackageInstaller.InstallConstraints.Builder().setAppNotTopVisibleRequired().build()
                    installer.commitSessionAfterInstallConstraintsAreMet(id, sender, unused, IDLE_TIMEOUT_MS)
                } else {
                    session.commit(sender)
                }
            }
            watch(id, target, file.lastModified())
        } catch (e: Exception) {
            InstallReceiver.pending.remove(id)
            installer.abandonSession(id)
            throw e
        }
    }
}
