package com.kuhy.app_store

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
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
    }

    override fun onStop() {
        onScreen = false
        super.onStop()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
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
