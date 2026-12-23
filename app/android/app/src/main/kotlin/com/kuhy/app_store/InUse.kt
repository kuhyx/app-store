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

    fun free(pkg: String, answer: (Boolean) -> Unit) {
        val screenOn = context.getSystemService(PowerManager::class.java).isInteractive
        val ours = Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE &&
            runCatching { context.packageManager.getInstallSourceInfo(pkg).installingPackageName }.getOrNull() ==
            context.packageName
        when {
            // From its window: in front by definition, and Focuser opens it again. The background job must not close
            // a window kuhy is looking at.
            pkg == context.packageName -> answer(context is Activity || !MainActivity.onScreen)
            // Android counts who holds a service of the app, and it holds Focuser's VPN for good: always "in use".
            // Focuser starts again on its own, so only its open window counts, and it knows that itself.
            pkg == Owner.PACKAGE -> answer(context is Activity || !screenOn || Owner.closed(context))
            // With the store in front, nothing else is on screen. Else: Android tells only the installer of record
            // whether an app is in use.
            !ours -> answer(context is Activity || !screenOn)
            else -> met(pkg, InstallConstraints.Builder().setAppNotForegroundRequired().build()) { unused ->
                // A foreground service is at work (music, a workout): it waits for a charging phone with a dark
                // screen and no sound.
                val quiet = !screenOn && context.getSystemService(BatteryManager::class.java).isCharging &&
                    !context.getSystemService(AudioManager::class.java).isMusicActive
                when {
                    unused -> answer(true)
                    !quiet -> answer(false)
                    else -> met(pkg, InstallConstraints.Builder().setAppNotTopVisibleRequired().build(), answer)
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
