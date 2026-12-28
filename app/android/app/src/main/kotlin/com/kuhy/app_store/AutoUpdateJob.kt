package com.kuhy.app_store

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.util.Log
import io.flutter.FlutterInjector
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.embedding.engine.dart.DartExecutor

/**
 * About every 15 minutes (the least Android allows): runs Dart's `autoUpdateMain` in an engine with no window,
 * which downloads, checks and installs what the shelf has newer. Android delays it while the phone sleeps.
 * On mobile data too (kuhy, 2026-12-24: away from Wi-Fi each update waited for him to open the store and tap),
 * but not while roaming.
 */
class AutoUpdateJob : JobService() {
    companion object {
        private const val ID = 1
        private const val REST_ID = 2
        private const val PERIOD_MS = 15 * 60 * 1000L
        private const val AGAIN_ID = 3
        private const val AGAIN_MS = 5 * 60 * 1000L
        private const val NOW_ID = 4
        private const val NETWORK = JobInfo.NETWORK_TYPE_NOT_ROAMING

        // Only touched on the main thread: a run is going, and what it had already read has changed since.
        private var running = false
        private var missed = false

        /** Idempotent: scheduling again would restart the period, so a job already there stays, unless it is an old
         *  build's: Android keeps those through an update of the store. */
        fun schedule(context: Context) {
            val scheduler = context.getSystemService(JobScheduler::class.java)
            val there = scheduler.getPendingJob(ID)
            @Suppress("DEPRECATION") // Its successor only says what a job needs, not which type it was built with.
            if (there?.intervalMillis == PERIOD_MS && there.networkType == NETWORK) return
            scheduler.schedule(
                JobInfo.Builder(ID, ComponentName(context, AutoUpdateJob::class.java))
                    .setPeriodic(PERIOD_MS)
                    .setRequiredNetworkType(NETWORK)
                    .setPersisted(true)
                    .build(),
            )
        }

        /**
         * The shelf just changed: look at once, dozing or not. Scheduling a job that runs would stop it, so a run
         * that is going is followed by another one.
         */
        fun now(context: Context) {
            val app = context.applicationContext
            Handler(Looper.getMainLooper()).post { if (running) missed = true else start(app) }
        }

        private fun start(context: Context) {
            missed = false
            val job = JobInfo.Builder(NOW_ID, ComponentName(context, AutoUpdateJob::class.java))
                .setRequiredNetworkType(NETWORK)
            val scheduler = context.getSystemService(JobScheduler::class.java)
            val expedited = Build.VERSION.SDK_INT >= Build.VERSION_CODES.S &&
                scheduler.schedule(job.setExpedited(true).build()) == JobScheduler.RESULT_SUCCESS
            if (expedited) return
            // Its quota of expedited jobs is used up.
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) job.setExpedited(false)
            scheduler.schedule(job.build())
        }

        /** The rest of an update run that began with the store itself, soon; `anyNetwork`: kuhy started it. */
        fun rest(context: Context, anyNetwork: Boolean) {
            val network = if (anyNetwork) JobInfo.NETWORK_TYPE_ANY else NETWORK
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
        applicationContext.getSystemService(JobScheduler::class.java).schedule(
            JobInfo.Builder(AGAIN_ID, ComponentName(applicationContext, AutoUpdateJob::class.java))
                .setRequiredNetworkType(NETWORK)
                .setMinimumLatency(AGAIN_MS)
                .build(),
        )
    }

    private var engine: FlutterEngine? = null

    override fun onStartJob(params: JobParameters): Boolean {
        WakeService.start(applicationContext)
        if (running) { // Two of the jobs at once: one does it all.
            missed = missed || params.jobId == NOW_ID
            return false
        }
        runCatching { InstallReceiver.dropLeftovers(applicationContext) }
            .onFailure { Log.w("AppStore", "leftover sessions", it) }
        val loader = FlutterInjector.instance().flutterLoader()
        loader.startInitialization(applicationContext)
        loader.ensureInitializationComplete(applicationContext, null)
        val e = FlutterEngine(applicationContext)
        engine = e
        running = true
        PmChannel(applicationContext) { again ->
            // Not inside the engine's own channel call.
            mainHandler().post {
                if (engine === e) {
                    stopEngine()
                    jobFinished(params, false)
                    // jobFinished is a message on this same handler: the job has to be over before it is scheduled.
                    mainHandler().post { if (missed) start(applicationContext) else if (again) again() }
                }
            }
        }.attach(e)
        e.dartExecutor.executeDartEntrypoint(DartExecutor.DartEntrypoint(loader.findAppBundlePath(), "autoUpdateMain"))
        return true
    }

    /** Out of time or off the network: the next run starts with the apps still old. */
    override fun onStopJob(params: JobParameters): Boolean {
        stopEngine()
        missed = false // The run that Android repeats reads the shelf again.
        return true
    }

    override fun onDestroy() {
        stopEngine()
        super.onDestroy()
    }

    private fun mainHandler() = Handler(mainLooper)

    private fun stopEngine() {
        if (engine == null) return
        engine?.destroy()
        engine = null
        running = false
    }
}

/** The phone started, or a new build of the store came: both go on before anyone opens the store. */
class ReplacedReceiver : BroadcastReceiver() {
    companion object {
        private const val PREFS = "replaced"
        private const val OPEN = "open"

        /** The store's own update goes in now: its window opens again only if it is on screen. */
        fun note(context: Context) {
            context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putBoolean(OPEN, MainActivity.onScreen).commit()
        }
    }

    override fun onReceive(context: Context, intent: Intent) {
        WakeService.start(context)
        if (intent.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
        AutoUpdateJob.schedule(context)
        // Written by Dart (lib/store/auto_update.dart) before the store updated itself; Dart also clears it.
        val rest = context.getSharedPreferences("FlutterSharedPreferences", Context.MODE_PRIVATE)
            .getString("flutter.rest_of_updates", null) ?: return
        val window = rest.startsWith("window") &&
            context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean(OPEN, true)
        if (!window || !Owner.reopen(context)) AutoUpdateJob.rest(context, anyNetwork = rest.startsWith("window all"))
    }
}
