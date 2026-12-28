package com.kuhy.app_store

import android.app.Application
import android.content.Context
import android.content.Intent
import org.json.JSONObject
import java.io.File

/**
 * What the store's own connection (WakeService.kt) needs. Where to listen comes from `push.json` on the private shelf,
 * read by Dart; no such file, no connection. The login comes from TodoImpl, which hands over its own.
 */
object Push {
    private const val ROOT = "root"

    // The same as in shelf/push.py.
    private const val DEFAULT_ROOT = "wake/v1"
    private val PATH = Regex("[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*")

    /** What TodoImpl hands over, all of it secret: never log it. */
    data class Login(val apiKey: String, val databaseUrl: String, val refreshToken: String) {
        override fun toString() = "Login"
    }

    private fun prefs(context: Context) = context.getSharedPreferences("push", Context.MODE_PRIVATE)

    // No backup takes it along.
    private fun file(context: Context) = File(context.noBackupFilesDir, "wake_login.json")

    fun ready(context: Context): Boolean = root(context) != null

    fun root(context: Context): String? = prefs(context).getString(ROOT, null)

    fun configure(context: Context, json: String) {
        val root = JSONObject(json).optString(ROOT, DEFAULT_ROOT).trim('/')
        require(PATH.matches(root)) { "push.json: bad root" } // The old one stays.
        // `clear`: an older build kept its Firebase ids here.
        if (root != root(context)) prefs(context).edit().clear().putString(ROOT, root).apply()
        WakeService.start(context)
    }

    fun login(context: Context): Login? = runCatching {
        val json = JSONObject(file(context).readText())
        Login(json.getString("api_key"), json.getString("database_url"), json.getString("refresh_token"))
    }.getOrNull()

    /** Keeps the login in `intent`; true if it is a new one. An incomplete one changes nothing. */
    fun signIn(context: Context, intent: Intent): Boolean {
        fun extra(name: String) = intent.getStringExtra(name)?.takeIf { it.isNotBlank() }
        val login = Login(
            extra("api_key") ?: return false,
            extra("database_url")?.trimEnd('/')?.takeIf { it.startsWith("https://") } ?: return false,
            extra("refresh_token") ?: return false,
        )
        if (login == login(context)) return false
        val json = JSONObject()
            .put("api_key", login.apiKey)
            .put("database_url", login.databaseUrl)
            .put("refresh_token", login.refreshToken)
        val part = File(context.noBackupFilesDir, "wake_login.part")
        part.writeText(json.toString())
        return part.renameTo(file(context))
    }

    fun signOut(context: Context) {
        file(context).delete()
    }
}

class StoreApplication : Application() {
    /** Whatever started the process: an alarm, a job, the window. */
    override fun onCreate() {
        super.onCreate()
        WakeService.start(this)
    }
}
