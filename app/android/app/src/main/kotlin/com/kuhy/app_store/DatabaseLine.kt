package com.kuhy.app_store

import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.Closeable
import java.io.DataInputStream
import java.io.IOException
import java.io.OutputStream
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.Socket
import java.security.SecureRandom
import javax.net.ssl.SSLSocket
import javax.net.ssl.SSLSocketFactory

/**
 * One line to the database [name] on [host], in the websocket protocol of Google's own libraries (version 5). The
 * event stream over HTTP says "keep-alive" every 30 s, and each word keeps a phone's radio on for some 10 s. Here
 * nobody speaks while nothing happens, but the database hangs up after 120 s without a word from this side ([ping]).
 */
class DatabaseLine(private val host: String, private val name: String) : Closeable {
    companion object {
        private const val TEXT = 1
        private const val HANG_UP = 8
        private const val PING = 9
        private const val PONG = 10
        private const val LAST = 128
        private const val MASKED = 128

        // The state is some kB. More than this is not a message.
        private const val MOST = 16L shl 20
        private const val HEAD_LINES = 100
        private const val HEAD_LINE = 8_192
        private const val COUNT_DIGITS = 6
    }

    private val random = SecureRandom()
    private lateinit var input: DataInputStream
    private lateinit var output: OutputStream

    @Volatile private var over = false

    @Volatile private var raw: Socket? = null

    /** The raw socket: closing the one over it can wait for a dead network. */
    override fun close() {
        over = true
        runCatching { raw?.close() }
    }

    /** After [silenceMs] without a word [next] gives up. */
    fun open(connectMs: Int, silenceMs: Int) {
        val plain = connect(connectMs)
        plain.soTimeout = connectMs
        val socket = (SSLSocketFactory.getDefault() as SSLSocketFactory).createSocket(plain, host, 443, true) as SSLSocket
        // Else nobody compares the certificate with the name.
        socket.sslParameters = socket.sslParameters.apply { endpointIdentificationAlgorithm = "HTTPS" }
        socket.startHandshake()
        input = DataInputStream(socket.inputStream.buffered())
        output = socket.outputStream
        output.write(
            ("GET /.ws?v=5&ns=$name HTTP/1.1\r\nHost: $host\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n" +
                "Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: ${key()}\r\n\r\n").toByteArray(),
        )
        if (headLine().split(' ').getOrNull(1) != "101") throw IOException()
        repeat(HEAD_LINES) {
            if (headLine().isEmpty()) {
                plain.soTimeout = silenceMs
                return
            }
        }
        throw IOException()
    }

    /** A name has an address for each kind of network, and not each works everywhere. */
    private fun connect(connectMs: Int): Socket {
        var fault = IOException()
        for (address in InetAddress.getAllByName(host)) {
            val socket = Socket()
            raw = socket
            if (over) break
            try {
                socket.connect(InetSocketAddress(address, 443), connectMs)
                return socket
            } catch (e: IOException) {
                fault = e
                socket.close()
            }
        }
        throw fault
    }

    /** Sixteen random bytes in base64, which java.util has only since Android 8: any such text will do. */
    private fun key() = (1..21).map { ('A' + random.nextInt(26)) }.joinToString("") + "A=="

    private fun headLine(): String {
        val line = StringBuilder()
        while (line.length < HEAD_LINE) {
            val next = input.readUnsignedByte().toChar()
            if (next == '\n') return line.trimEnd().toString()
            line.append(next)
        }
        throw IOException()
    }

    fun send(message: JSONObject) = write(TEXT, message.toString().toByteArray())

    /** Asks for an answer, any one. */
    fun ping() = send(JSONObject("""{"t":"c","d":{"t":"p","d":{}}}"""))

    /** The next message, or null when the database hangs up. A long one comes in parts, after their number. */
    fun next(): JSONObject? {
        while (true) {
            val first = text() ?: return null
            if (first.length > COUNT_DIGITS || !first.all { it in '0'..'9' }) return JSONObject(first)
            val whole = StringBuilder()
            repeat(first.toInt()) { whole.append(text() ?: return null) }
            if (whole.isNotEmpty()) return JSONObject(whole.toString())
        }
    }

    private fun text(): String? {
        val whole = ByteArrayOutputStream()
        while (true) {
            val head = input.readUnsignedByte()
            val length = when (val short = input.readUnsignedByte() and 127) {
                126 -> input.readUnsignedShort().toLong()
                127 -> input.readLong()
                else -> short.toLong()
            }
            if (length !in 0..MOST - whole.size()) throw IOException()
            val data = ByteArray(length.toInt()).also { input.readFully(it) }
            when (head and 15) {
                HANG_UP -> return null
                PING -> write(PONG, data)
                PONG -> Unit
                else -> {
                    whole.write(data)
                    if (head and LAST != 0) return whole.toString("UTF-8")
                }
            }
        }
    }

    /** In one piece, as [ping] comes from another thread. */
    @Synchronized
    private fun write(kind: Int, data: ByteArray) {
        val frame = ByteArrayOutputStream(data.size + 8)
        frame.write(LAST or kind)
        if (data.size < 126) {
            frame.write(MASKED or data.size)
        } else {
            if (data.size > 0xFFFF) throw IOException()
            frame.write(MASKED or 126)
            frame.write(data.size shr 8)
            frame.write(data.size and 255)
        }
        val mask = ByteArray(4).also(random::nextBytes)
        frame.write(mask)
        for (i in data.indices) frame.write(data[i].toInt() xor mask[i % 4].toInt())
        output.write(frame.toByteArray())
        output.flush()
    }
}
