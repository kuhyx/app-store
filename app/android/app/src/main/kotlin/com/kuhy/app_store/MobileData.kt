package com.kuhy.app_store

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.os.Handler
import android.os.Looper

/**
 * The way around a Wi-Fi that blocks the store (kuhy, 2026-12-22): asks Android for the mobile network and sends
 * this whole process's traffic, Dart's sockets and DNS included, through it. The phone's focus filter VPN lets the
 * store do this because focus-owner exempts it. One per process, main thread only. Held by whoever is
 * reading or downloading, and let go shortly after the last one, so the mobile radio does not stay up.
 */
object MobileData {
    private const val WAIT_MS = 10_000L

    /** Long enough for the icons to load after the list. */
    private const val LINGER_MS = 30_000L

    private val handler = Handler(Looper.getMainLooper())
    private val letGo = Runnable { drop() }
    private var manager: ConnectivityManager? = null
    private var callback: ConnectivityManager.NetworkCallback? = null
    var bound = false
        private set
    private var holds = 0
    private val waiting = mutableListOf<(Boolean) -> Unit>()

    /** Answers true once traffic goes over mobile data; false (nothing held) off Wi-Fi or when Android refuses. */
    fun hold(context: Context, done: (Boolean) -> Unit) {
        handler.removeCallbacks(letGo)
        if (bound) {
            holds++
            done(true)
            return
        }
        val cm = context.applicationContext.getSystemService(ConnectivityManager::class.java)
        if (cm.getNetworkCapabilities(cm.activeNetwork)?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) != true) {
            done(false)
            return
        }
        waiting += done
        if (callback != null) return
        manager = cm
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                handler.post { if (callback === this && !bound) answer(cm.bindProcessToNetwork(network)) }
            }

            override fun onLost(network: Network) {
                handler.post { if (callback === this && bound) drop() }
            }
        }
        callback = cb
        cm.requestNetwork(
            NetworkRequest.Builder()
                .addTransportType(NetworkCapabilities.TRANSPORT_CELLULAR)
                .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
                .build(),
            cb,
        )
        // No SIM, or mobile data off: Android never calls back.
        handler.postDelayed({ if (callback === cb && !bound) answer(false) }, WAIT_MS)
    }

    fun release() {
        if (holds > 0) holds--
        if (holds == 0 && bound) {
            handler.removeCallbacks(letGo)
            handler.postDelayed(letGo, LINGER_MS)
        }
    }

    private fun answer(ok: Boolean) {
        bound = ok
        val asked = waiting.toList()
        waiting.clear()
        if (ok) holds += asked.size else drop()
        asked.forEach { it(ok) }
    }

    private fun drop() {
        handler.removeCallbacks(letGo)
        if (bound) manager?.bindProcessToNetwork(null)
        bound = false
        holds = 0
        callback?.let { manager?.unregisterNetworkCallback(it) }
        callback = null
    }
}
