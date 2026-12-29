package com.kuhy.app_store

import android.content.Context
import android.content.Intent
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import org.json.JSONObject
import java.io.Closeable
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

/**
 * One line to the Realtime Database that listens on `root`, opened again for as long as [close] is not called.
 * Each child of `root` is the last event for one app, `<package with "-" for "."> = {id, at, data}`: a state, so the
 * first answer of a new connection also brings what the phone missed, and the kept `id`s say what is new.
 *
 * Log only what kind of fault it was: the text of an error can hold the address, and with it the token.
 */
class WakeStream(
    private val context: Context,
    val login: Push.Login,
    val root: String,
    private val onRefused: (WakeStream) -> Unit,
) : Thread("wake-stream") {
    companion object {
        private const val WAKE = "com.kuhy.action.WAKE"
        private const val PERMISSION = "com.kuhy.permission.WAKE"
        private const val TOKEN_URL = "https://securetoken.googleapis.com/v1/token"

        // [beat] makes the database speak every 100 s.
        private const val SILENCE_MS = 130_000
        private const val ANSWER_MS = 20_000L
        private const val CONNECT_MS = 15_000
        private val BACKOFF_MS = longArrayOf(1_000, 2_000, 5_000, 10_000, 30_000, 60_000)

        // The database's rules refuse the login: nothing that waiting a minute would cure.
        private const val CANCELLED_MS = 10 * 60_000L

        // A connection that held this long was a good one: the next fault starts the backoff anew.
        private const val HELD_MS = 60_000L
        private const val EARLY_MS = 5 * 60_000L
        private const val CONNECT_AWAKE_MS = 60_000L
        private const val EVENT_AWAKE_MS = 10_000L

        // The numbers of the two requests, which come back in their answers.
        private const val AUTH = 1
        private const val LISTEN = 2
        private val GOOGLE = Regex("[a-z0-9.-]+\\.(firebaseio\\.com|firebasedatabase\\.app)")

        // A message from the PC for kuhy himself, one node for each kind. A new install reads all of them again, so
        // an old one says nothing.
        private const val NOTE = "com.kuhy.app_store.note."
        private const val NOTE_MS = 4 * 24 * 3_600_000L
        private val OURS = Regex("com\\.kuhy(\\.[A-Za-z0-9_]+)+")
    }

    private enum class End { CLOSED, REVOKED, CANCELLED }

    private class Refused : Exception()

    private val gate = Object()

    // Under `gate`. Each [drop] begins a new round, and what belongs to an older one ends: a connection that is only
    // being made cannot be broken off, so it has to see for itself that nobody wants it any more.
    private var over = false
    private var round = 0
    private var failures = 0
    private var connection: Closeable? = null
    private var line: DatabaseLine? = null // The same, once it is open.

    @Volatile private var lastHeard = SystemClock.elapsedRealtime()

    // Only this thread's.
    private var mine = 0
    private var token: String? = null
    private var tokenUntil = 0L
    private var host: String? = null // Where the database sent this one.

    private val awake = context.getSystemService(PowerManager::class.java)
        .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "AppStore:wake").apply { setReferenceCounted(false) }
    private val asking = context.getSystemService(PowerManager::class.java)
        .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "AppStore:beat").apply { setReferenceCounted(false) }

    fun close() = drop { over = true }

    /** The network changed: whatever this one waits for, a new connection is the way. */
    fun again() {
        awake.acquire(CONNECT_AWAKE_MS)
        drop { failures = 0 }
    }

    /** From the alarm. This thread's own clocks stand still while the phone sleeps; elapsedRealtime does not. */
    fun check() {
        if (SystemClock.elapsedRealtime() - lastHeard > SILENCE_MS) again()
    }

    /** From the other alarm. The database hangs up after two silent minutes; a line without an answer is a dead one. */
    fun beat() {
        val asked = synchronized(gate) { line } ?: return
        asking.acquire(ANSWER_MS + 1_000)
        Thread {
            val from = SystemClock.elapsedRealtime()
            runCatching { asked.ping() }
            val dead = synchronized(gate) {
                var left = ANSWER_MS
                while (left > 0 && line === asked && lastHeard < from) {
                    gate.wait(left)
                    left = from + ANSWER_MS - SystemClock.elapsedRealtime()
                }
                line === asked && lastHeard < from
            }
            if (dead) again()
            if (asking.isHeld) asking.release()
        }.start()
    }

    private fun drop(change: () -> Unit) {
        val old = synchronized(gate) {
            change()
            round++
            gate.notifyAll()
            connection
        }
        // It can wait for the socket, and callers are on the main thread.
        if (old != null) Thread { runCatching { old.close() } }.start()
    }

    private fun wanted() = synchronized(gate) { !over && round == mine }

    override fun run() {
        while (synchronized(gate) { mine = round; !over }) {
            val from = SystemClock.elapsedRealtime()
            lastHeard = from
            val end = try {
                awake.acquire(CONNECT_AWAKE_MS)
                listen()
            } catch (_: Refused) {
                onRefused(this)
                return
            } catch (e: Exception) {
                Log.w("AppStore", "wake stream: ${e.javaClass.simpleName}")
                host = null
                End.CLOSED
            } finally {
                val old = synchronized(gate) {
                    line = null
                    gate.notifyAll()
                    connection.also { connection = null }
                }
                old?.close()
                if (awake.isHeld) awake.release()
            }
            val held = SystemClock.elapsedRealtime() - from > HELD_MS
            if (end == End.REVOKED) token = null
            if (end == End.REVOKED && held) continue
            synchronized(gate) {
                if (held) failures = 0
                val backoff = BACKOFF_MS[failures.coerceAtMost(BACKOFF_MS.size - 1)]
                failures++
                val wait = if (end == End.CANCELLED) CANCELLED_MS else backoff
                if (wanted()) gate.wait(wait)
            }
        }
    }

    private fun listen(): End {
        val old = token
        val now = idToken()
        val home = URL(login.databaseUrl).host
        val opened = DatabaseLine(host ?: home, home.substringBefore('.'))
        hold(opened)
        opened.open(CONNECT_MS, SILENCE_MS)
        opened.send(request(AUTH, "auth", JSONObject().put("cred", now)))
        opened.send(request(LISTEN, "q", JSONObject().put("p", "/${root.trim('/')}").put("h", "")))
        while (true) {
            val message = opened.next() ?: return End.CLOSED
            synchronized(gate) {
                if (!wanted()) return End.CLOSED
                lastHeard = SystemClock.elapsedRealtime()
                line = opened
                gate.notifyAll()
            }
            val body = message.optJSONObject("d") ?: continue
            val end = if (message.optString("t") == "c") control(body) else told(body, now != old)
            if (end != null) return end
        }
    }

    private fun request(number: Int, what: String, body: JSONObject) =
        JSONObject().put("t", "d").put("d", JSONObject().put("r", number).put("a", what).put("b", body))

    /** About the line itself: "r" is another host, "s" an end. */
    private fun control(body: JSONObject): End? {
        val kind = body.optString("t")
        if (kind == "r") host = body.optString("d").takeIf(GOOGLE::matches)
        return if (kind == "r" || kind == "s") End.CLOSED else null
    }

    private fun told(body: JSONObject, fresh: Boolean): End? {
        val what = body.optJSONObject("b") ?: return null
        val fault = what.optString("s") != "ok"
        when (body.optString("a")) {
            "d", "m" -> {
                awake.acquire(EVENT_AWAKE_MS)
                changed(what)
            }
            "ac" -> return End.REVOKED.also { Log.i("AppStore", "wake stream: token over") }
            // The database's rules, or only the end of the token.
            "c" -> return (if (SystemClock.elapsedRealtime() < tokenUntil) End.CANCELLED else End.REVOKED)
                .also { Log.w("AppStore", "wake stream: cancelled") }
        }
        when (body.optInt("r")) {
            // A token fresh from Google and still refused: that is the rules.
            AUTH -> if (fault) return if (fresh) End.CANCELLED else End.REVOKED
            LISTEN -> if (fault) return End.CANCELLED else Log.i("AppStore", "wake stream: open")
        }
        return null
    }

    /** `p` is `root` with every child, or `root/<key>` with one; a part of a child or a deleted one says nothing. */
    private fun changed(change: JSONObject) {
        val data = change.optJSONObject("d") ?: return
        val key = change.getString("p").trim('/').removePrefix(root.trim('/')).trim('/')
        if (key.isNotEmpty()) return happened(key, data)
        for (child in data.keys()) data.optJSONObject(child)?.let { happened(child, it) }
    }

    private fun happened(key: String, event: JSONObject) {
        val app = key.replace('-', '.')
        val id = event.optString("id")
        if (id.isEmpty() || !OURS.matches(app)) return
        val seen = context.getSharedPreferences("wake_ids", Context.MODE_PRIVATE)
        if (seen.getString(key, null) == id) return
        if (app == context.packageName) {
            AutoUpdateJob.now(context)
        } else if (app.startsWith(NOTE)) {
            val age = System.currentTimeMillis() - event.optLong("at")
            if (age < NOTE_MS) TapNote.message(context, app, event.optJSONObject("data") ?: JSONObject())
        } else {
            val intent = Intent(WAKE).setPackage(app).addFlags(Intent.FLAG_RECEIVER_FOREGROUND)
                .putExtra("id", id)
                .putExtra("data", (event.optJSONObject("data") ?: JSONObject()).toString())
            context.sendBroadcast(intent, PERMISSION)
        }
        // Last: told twice is better than never.
        seen.edit().putString(key, id).commit()
        Log.i("AppStore", "wake $app")
    }

    /** The login's token for the next hour. Google answers 400 for a login that is over; no other fault drops it. */
    private fun idToken(): String {
        token?.let { if (SystemClock.elapsedRealtime() < tokenUntil) return it }
        val from = SystemClock.elapsedRealtime()
        val ask = open("$TOKEN_URL?key=${URLEncoder.encode(login.apiKey, "UTF-8")}")
        ask.doOutput = true
        val form = "grant_type=refresh_token&refresh_token=${URLEncoder.encode(login.refreshToken, "UTF-8")}"
        ask.outputStream.use { it.write(form.toByteArray()) }
        if (ask.responseCode == HttpURLConnection.HTTP_BAD_REQUEST) throw Refused()
        if (ask.responseCode != HttpURLConnection.HTTP_OK) {
            note(ask)
            throw IOException()
        }
        val answer = JSONObject(ask.inputStream.bufferedReader().use { it.readText() })
        tokenUntil = from + answer.getLong("expires_in") * 1000 - EARLY_MS
        return answer.getString("id_token").also { token = it }
    }

    private fun note(answer: HttpURLConnection) = Log.w("AppStore", "wake stream: HTTP ${answer.responseCode}")

    private fun open(url: String): HttpURLConnection {
        val opened = URL(url).openConnection() as HttpURLConnection
        opened.connectTimeout = CONNECT_MS
        opened.readTimeout = CONNECT_MS
        opened.useCaches = false
        hold { opened.disconnect() }
        return opened
    }

    /** Kept as `connection`, so that [drop] can break it off whatever it waits for. */
    private fun hold(opened: Closeable) = synchronized(gate) {
        if (!wanted()) throw IOException()
        connection = opened
    }
}
