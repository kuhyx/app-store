package com.kuhy.app_store

import android.app.Activity
import android.content.Context
import android.content.pm.PackageInstaller.InstallConstraints
import android.media.AudioManager
import android.os.BatteryManager
import android.os.Build
import android.os.PowerManager

/**
 * Whether an update, which closes the app, may go in with nobody asked. Only the app itself counts, not the
 * screen: waiting for a dark screen kept updates back for hours (kuhy, 2026-12-22).
 */
class InUse(private val context: Context) {
    private val installer = context.packageManager.packageInstaller
    private val windowClosed get() = InstallConstraints.Builder().setAppNotTopVisibleRequired().build()

    companion object {
        /** In the manifest of an app that starts again by itself after an update (`shelf/apk.py` reads it too). */
        const val RESTARTS = "com.kuhy.app_store.RESTARTS"
    }

    /** `restarts`: the new build is marked [RESTARTS]. */
    fun free(pkg: String, restarts: Boolean, answer: (Boolean) -> Unit) {
        val screenOn = context.getSystemService(PowerManager::class.java).isInteractive
        // kuhy may have left the window while its updates go on.
        val inFront = context is Activity && MainActivity.onScreen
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
            answer(it.areAllConstraintsSatisfied())
        }
    } catch (_: SecurityException) {
        answer(false)
    }
}
