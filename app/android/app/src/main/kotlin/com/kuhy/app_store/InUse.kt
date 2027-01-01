package com.kuhy.app_store

import android.app.Activity
import android.content.Context
import android.content.pm.PackageInstaller.InstallConstraints
import android.media.AudioManager
import android.os.BatteryManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.util.Log

/**
 * Whether an update, which closes the app, may go in with nobody asked. Only the app itself counts, not the
 * screen: waiting for a dark screen kept updates back for hours (kuhy, 2026-12-22).
 *
 * - Android counts an app whose service it holds as in use, always. So never ask it about focus-owner (its VPN; ask
 *   the app: [Owner.closed]) or the store (its running AutoUpdateJob; [MainActivity.onScreen]). The holder counts, not
 *   the app: an accessibility service is held by the system, always in sight. A [RESTARTS] app with one exports a
 *   provider `<package>.store` that answers `closed` to the store alone, with Bundle `ok`.
 * - An app that is updated while he uses it answers two more questions there: `still` (`ok`: it may be closed now and
 *   comes back on the same page; `front`: it is on the screen now) and `front` (asked of the new build: the old one
 *   was on the screen to its end). The store asks for up to a minute ([moment]), installs with no constraint, and
 *   Focuser's `open` opens the app, since
 *   Android blocks the store from that. With a Focuser that cannot (too old, or no longer the device owner), only the
 *   closed app is updated, still by its own word: asking it wakes it, and Android then counts it as in use
 *   (2027-01-01: no update of TodoImpl went in). Without the provider: the other rules.
 */
class InUse(private val context: Context) {
    private val installer = context.packageManager.packageInstaller
    private val windowClosed get() = InstallConstraints.Builder().setAppNotTopVisibleRequired().build()

    companion object {
        /** In the manifest of an app that starts again by itself after an update (`shelf/apk.py` reads it too). */
        const val RESTARTS = "com.kuhy.app_store.RESTARTS"
        private const val LOOK_MS = 3_000L
        private const val LOOKS = 20
    }

    /** kuhy may have left the store's window while its updates go on. */
    private val inFront get() = context is Activity && MainActivity.onScreen

    /**
     * Whether the update of [pkg] goes in while kuhy uses it (kuhy, 2027-01-01: "make it so it updates even if app
     * is in use and it does not break the use"): the app picks the moment itself and comes back on the same page, and
     * Focuser opens it again. Not with the store in front: then nobody looks at the app.
     */
    fun picksMoment(pkg: String): Boolean = !MainActivity.onScreen && pkg != context.packageName && pkg != Owner.PACKAGE &&
        Owner.still(context, pkg) != null

    /** Asks such an app for up to a minute; false: he is busy in it, so the next run tries again. */
    fun moment(pkg: String, looks: Int = LOOKS, answer: (Boolean) -> Unit) {
        when {
            Owner.still(context, pkg) == true -> answer(true)
            looks <= 1 -> answer(false)
            else -> Handler(Looper.getMainLooper()).postDelayed({ moment(pkg, looks - 1, answer) }, LOOK_MS)
        }
    }

    /** `restarts`: the new build is marked [RESTARTS]. */
    fun free(pkg: String, restarts: Boolean, answer: (Boolean) -> Unit) {
        val screenOn = context.getSystemService(PowerManager::class.java).isInteractive
        val ours = Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE &&
            runCatching { context.packageManager.getInstallSourceInfo(pkg).installingPackageName }.getOrNull() ==
            context.packageName
        when {
            // From its window: Focuser opens it again. The background job must not close a window kuhy is looking at,
            // nor one that still installs.
            pkg == context.packageName ->
                answer(context is Activity || !MainActivity.onScreen && !DownloadService.busy)
            // Android counts who holds a service of the app, and it holds Focuser's VPN for good: always "in use".
            // Focuser starts again on its own, so only its open window counts, and it knows that itself.
            pkg == Owner.PACKAGE -> answer(inFront || !screenOn || Owner.closed(context))
            // With the store in front, nothing else is on screen. Else: Android tells only the installer of record
            // whether an app is in use.
            !ours -> answer(inFront || !screenOn)
            // Its service runs for good, to receive messages (Unified): only its open window counts. Android also
            // counts who holds a service: with an accessibility service that is the system, always in sight. Such an
            // app tells the store itself.
            restarts -> met(pkg, windowClosed) { closed -> answer(closed || Owner.closed(context, pkg)) }
            else -> met(pkg, InstallConstraints.Builder().setAppNotForegroundRequired().build()) { unused ->
                // A foreground service is at work (music, a workout): it waits for a charging phone with a dark
                // screen and no sound.
                val quiet = !screenOn && context.getSystemService(BatteryManager::class.java).isCharging &&
                    !context.getSystemService(AudioManager::class.java).isMusicActive
                when {
                    unused -> answer(true)
                    !quiet -> answer(false)
                    else -> met(pkg, windowClosed, answer)
                }
            }
        }
    }

    private fun met(pkg: String, constraints: InstallConstraints, answer: (Boolean) -> Unit) = try {
        installer.checkInstallConstraints(listOf(pkg), constraints, context.mainExecutor) {
            Log.i("AppStore", "unused $pkg: ${it.areAllConstraintsSatisfied()}")
            answer(it.areAllConstraintsSatisfied())
        }
    } catch (_: SecurityException) {
        answer(false)
    }
}
