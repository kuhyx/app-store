package com.kuhy.app_store

import android.app.Application
import android.content.Context
import com.google.firebase.FirebaseApp
import com.google.firebase.FirebaseOptions
import com.google.firebase.messaging.FirebaseMessaging
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import org.json.JSONObject

/**
 * The shelf says when it changed (`shelf/push.py`), so a new build goes in at once. The Firebase ids come from
 * `push.json` on the private shelf, read by Dart, and stay on the phone: this repo is public.
 */
object Push {
    private const val CONFIG = "config"

    private fun prefs(context: Context) = context.getSharedPreferences("push", Context.MODE_PRIVATE)

    fun ready(context: Context): Boolean = prefs(context).contains(CONFIG)

    fun configure(context: Context, json: String) {
        val app = context.applicationContext
        if (json != prefs(app).getString(CONFIG, null)) {
            options(JSONObject(json)) // Not a push.json: throws, and the old one stays.
            FirebaseApp.getApps(app).forEach { it.delete() }
            prefs(app).edit().putString(CONFIG, json).apply()
        }
        start(app)
        follow(app)
    }

    /** At every start of the process: a message may start it with no window and no Dart. */
    fun start(context: Context) {
        val config = config(context) ?: return
        if (FirebaseApp.getApps(context).isEmpty()) FirebaseApp.initializeApp(context, options(config))
    }

    /** Firebase keeps trying on its own while the phone is offline. */
    fun follow(context: Context) {
        val config = config(context) ?: return
        FirebaseMessaging.getInstance().subscribeToTopic(config.getString("topic"))
    }

    private fun config(context: Context) = prefs(context).getString(CONFIG, null)?.let { JSONObject(it) }

    private fun options(config: JSONObject): FirebaseOptions {
        config.getString("topic")
        return FirebaseOptions.Builder()
            .setApplicationId(config.getString("app_id"))
            .setApiKey(config.getString("api_key"))
            .setProjectId(config.getString("project_id"))
            .setGcmSenderId(config.getString("sender_id"))
            .build()
    }
}

class PushService : FirebaseMessagingService() {
    override fun onMessageReceived(message: RemoteMessage) = AutoUpdateJob.now(this)

    /** A new token follows no topic yet. */
    override fun onNewToken(token: String) = Push.follow(this)
}

class StoreApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        Push.start(this)
    }
}
