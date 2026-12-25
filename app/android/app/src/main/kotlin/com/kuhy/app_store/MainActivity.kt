package com.kuhy.app_store

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.window.OnBackInvokedCallback
import android.window.OnBackInvokedDispatcher
import android.window.SystemOnBackInvokedCallbacks
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine

/** The store's window: serves `app_store/pm` (PmChannel) and keeps the background updates scheduled. */
class MainActivity : FlutterActivity() {
    companion object {
        /** The window can be seen: AutoUpdateJob, in this same process, then leaves the store's own update for later. */
        @Volatile
        var onScreen = false
            private set
    }

    override fun onStart() {
        super.onStart()
        onScreen = true
        InstallReceiver.ask(this)
    }

    override fun onStop() {
        onScreen = false
        super.onStop()
    }

    /**
     * Back leaves the store as the home gesture does: closing the window would end its installs. Android closes it
     * when the store was not opened from the home screen, and does not ask Flutter then ([popSystemNavigator]).
     */
    private fun leaveOnBack() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return
        val leave = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.BAKLAVA) {
            SystemOnBackInvokedCallbacks.moveTaskToBackCallback(this)
        } else {
            OnBackInvokedCallback { moveTaskToBack(true) }
        }
        onBackInvokedDispatcher.registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT, leave)
    }

    /** The same before Android 13. */
    override fun popSystemNavigator(): Boolean {
        moveTaskToBack(true)
        return true
    }

    override fun onDestroy() {
        DownloadService.drop(this)
        super.onDestroy()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        leaveOnBack() // First: Flutter's own, which closes a page of the store, is added later and goes before it.
        super.onCreate(savedInstanceState)
        AutoUpdateJob.schedule(this)
        // For "these updates need a tap"; Android stops asking by itself after a second no.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && savedInstanceState == null &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1)
        }
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        PmChannel(this).attach(flutterEngine)
    }
}
