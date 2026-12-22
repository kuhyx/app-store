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
 * About every hour on an unmetered network: runs Dart's `autoUpdateMain` in an engine with no window, which
 * downloads, checks and installs what the shelf has newer. Android delays it while the phone sleeps.
 */
class AutoUpdateJob : JobService() {
    companion object {
        private const val ID = 1
        private const val PERIOD_MS = 60 * 60 * 1000L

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
    }

    private var engine: FlutterEngine? = null

    override fun onStartJob(params: JobParameters): Boolean {
        val loader = FlutterInjector.instance().flutterLoader()
        loader.startInitialization(applicationContext)
        loader.ensureInitializationComplete(applicationContext, null)
        val e = FlutterEngine(applicationContext)
        engine = e
        PmChannel(applicationContext) {
            // Not inside the engine's own channel call.
            mainHandler().post {
                if (engine === e) {
                    stopEngine()
                    jobFinished(params, false)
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
        if (intent.action == Intent.ACTION_MY_PACKAGE_REPLACED) AutoUpdateJob.schedule(context)
    }
}
