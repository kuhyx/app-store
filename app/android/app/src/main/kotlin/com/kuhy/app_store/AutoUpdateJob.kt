package com.kuhy.app_store

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import io.flutter.FlutterInjector
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.embedding.engine.dart.DartExecutor

/**
 * About every 15 minutes (the least Android allows) on an unmetered network: runs Dart's `autoUpdateMain` in an
 * engine with no window, which downloads, checks and installs what the shelf has newer. Android delays it while
 * the phone sleeps.
 */
class AutoUpdateJob : JobService() {
    companion object {
        private const val ID = 1
        private const val REST_ID = 2
        private const val PERIOD_MS = 15 * 60 * 1000L
        private const val AGAIN_ID = 3
        private const val AGAIN_MS = 5 * 60 * 1000L

        /** Idempotent: scheduling again would restart the period, so a job already there stays. */
        fun schedule(context: Context) {
            val scheduler = context.getSystemService(JobScheduler::class.java)
            if (scheduler.getPendingJob(ID)?.intervalMillis == PERIOD_MS) return
            scheduler.schedule(
                JobInfo.Builder(ID, ComponentName(context, AutoUpdateJob::class.java))
                    .setPeriodic(PERIOD_MS)
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_UNMETERED)
                    .setPersisted(true)
                    .build(),
            )
        }

        /** The rest of an update run that began with the store itself, soon; `metered`: kuhy started it. */
        fun rest(context: Context, metered: Boolean) {
            val network = if (metered) JobInfo.NETWORK_TYPE_ANY else JobInfo.NETWORK_TYPE_UNMETERED
            context.getSystemService(JobScheduler::class.java).schedule(
                JobInfo.Builder(REST_ID, ComponentName(context, AutoUpdateJob::class.java))
                    .setRequiredNetworkType(network)
                    .setOverrideDeadline(10_000L)
                    .build(),
            )
        }
    }

    /** An app was in use: try again soon, not only at the next period. */
    private fun again() {
        getSystemService(JobScheduler::class.java).schedule(
            JobInfo.Builder(AGAIN_ID, ComponentName(this, AutoUpdateJob::class.java))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_UNMETERED)
                .setMinimumLatency(AGAIN_MS)
                .build(),
        )
    }

    private var engine: FlutterEngine? = null

    override fun onStartJob(params: JobParameters): Boolean {
        if (engine != null) return false // Two of the jobs at once: one does it all.
        val loader = FlutterInjector.instance().flutterLoader()
        loader.startInitialization(applicationContext)
        loader.ensureInitializationComplete(applicationContext, null)
        val e = FlutterEngine(applicationContext)
        engine = e
        PmChannel(applicationContext) { again ->
            // Not inside the engine's own channel call.
            mainHandler().post {
                if (engine === e) {
                    stopEngine()
                    jobFinished(params, false)
                    if (again) again()
                }
            }
        }.attach(e)
        e.dartExecutor.executeDartEntrypoint(DartExecutor.DartEntrypoint(loader.findAppBundlePath(), "autoUpdateMain"))
        return true
    }

    /** Out of time or off the network: the next run starts with the apps still old. */
    override fun onStopJob(params: JobParameters): Boolean {
        stopEngine()
        return true
    }

    override fun onDestroy() {
        stopEngine()
        super.onDestroy()
    }

    private fun mainHandler() = android.os.Handler(mainLooper)

    private fun stopEngine() {
        engine?.destroy()
        engine = null
    }
}

/** A new build of the store keeps the updates coming before anyone opens it. */
class ReplacedReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
        AutoUpdateJob.schedule(context)
        // Written by Dart (lib/store/auto_update.dart) before the store updated itself; Dart also clears it.
        val rest = context.getSharedPreferences("FlutterSharedPreferences", Context.MODE_PRIVATE)
            .getString("flutter.rest_of_updates", null) ?: return
        val window = rest.startsWith("window")
        if (!window || !Owner.reopen(context)) AutoUpdateJob.rest(context, metered = rest.startsWith("window all"))
    }
}
