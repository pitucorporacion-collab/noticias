package com.noticias.receiver

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.os.VibrationEffect
import android.os.Vibrator
import java.net.Inet4Address
import java.net.NetworkInterface
import java.net.ServerSocket
import java.net.Socket
import java.nio.charset.Charset
import org.json.JSONObject
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread

class ReceiverService : Service() {
    companion object {
        const val ACTION_START = "com.noticias.receiver.START"
        private const val CHANNEL_ID = "noticias_receiver"
        private const val NOTIFICATION_ID = 8765
    }

    private val running = AtomicBoolean(false)
    @Volatile private var server: ServerSocket? = null
    private var wakeLock: PowerManager.WakeLock? = null

    override fun onCreate() {
        super.onCreate()
        createNotificationChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForeground(NOTIFICATION_ID, buildNotification("Preparando receptor…"))
        if (running.compareAndSet(false, true)) {
            val power = getSystemService(Context.POWER_SERVICE) as PowerManager
            wakeLock = power.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "Noticias:Receiver").apply {
                setReferenceCounted(false)
                acquire()
            }
            val token = getSharedPreferences("receiver", MODE_PRIVATE).getString("token", "").orEmpty()
            if (token.length < 16) {
                updateNotification("Falta configurar el token. Abrí Noticias.")
                running.set(false)
                stopSelf()
                return START_NOT_STICKY
            }
            thread(name = "NoticiasReceiverServer") { runServer(token) }
        }
        return START_STICKY
    }

    private fun runServer(token: String) {
        try {
            val socket = ServerSocket(8765)
            server = socket
            updateNotification("Escuchando en ${localIpv4()}:8765")
            while (running.get()) {
                val client = socket.accept()
                thread(name = "NoticiasClient") { handleClient(client, token) }
            }
        } catch (e: Exception) {
            if (running.get()) updateNotification("Error del receptor: ${e.message}")
            running.set(false)
            stopSelf()
        }
    }

    private fun handleClient(client: Socket, expectedToken: String) {
        client.use { socket ->
            socket.soTimeout = 5000
            val input = socket.getInputStream()
            val header = ArrayList<Byte>()
            var matched = 0
            val delimiter = byteArrayOf(13, 10, 13, 10)
            while (matched < 4) {
                val value = input.read()
                if (value < 0) return
                val b = value.toByte()
                header.add(b)
                matched = if (b == delimiter[matched]) matched + 1 else if (b == 13.toByte()) 1 else 0
                if (header.size > 8192) return
            }
            val lines = header.toByteArray().toString(Charset.forName("UTF-8")).split("\r\n")
            val requestLine = lines.firstOrNull().orEmpty()
            val auth = lines.firstOrNull { it.startsWith("Authorization:", true) }
                ?.substringAfter(":")?.trim().orEmpty()
            val length = lines.firstOrNull { it.startsWith("Content-Length:", true) }
                ?.substringAfter(":")?.trim()?.toIntOrNull() ?: 0

            if (auth != "Bearer $expectedToken") {
                respond(socket, "401 Unauthorized", "Token incorrecto")
                return
            }
            if (!requestLine.startsWith("POST /command ") || length !in 1..128) {
                respond(socket, "400 Bad Request", "Solicitud inválida")
                return
            }
            val body = ByteArray(length)
            var offset = 0
            while (offset < length) {
                val count = input.read(body, offset, length - offset)
                if (count < 0) break
                offset += count
            }
            val command = try {
                JSONObject(body.toString(Charsets.UTF_8)).optString("command").trim().uppercase()
            } catch (_: Exception) { "" }
            if (command !in listOf("A", "B", "C", "D", "E")) {
                respond(socket, "400 Bad Request", "Comando inválido")
                return
            }
            vibratePhone(command[0] - 'A' + 1)
            getSharedPreferences("receiver", MODE_PRIVATE).edit().putString("last_command", command).apply()
            respond(socket, "200 OK", "OK: $command")
            updateNotification("Última respuesta: $command · Escuchando en ${localIpv4()}:8765")
        }
    }

    private fun respond(socket: Socket, status: String, message: String) {
        val body = message.toByteArray(Charsets.UTF_8)
        val headers = "HTTP/1.1 $status\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: ${body.size}\r\nConnection: close\r\n\r\n"
            .toByteArray(Charsets.UTF_8)
        socket.getOutputStream().apply { write(headers); write(body); flush() }
    }

    private fun vibratePhone(count: Int) {
        val vibrator = getSystemService(Context.VIBRATOR_SERVICE) as Vibrator
        if (!vibrator.hasVibrator()) return

        // Android interpreta la primera posición como tiempo APAGADO.
        // Patrón: inicio inmediato, pulso de 180 ms y pausa de 350 ms.
        // Así cada letra produce exactamente 1 a 5 pulsos claramente separados.
        val timings = LongArray(count * 2) { index ->
            when {
                index == 0 -> 0L
                index % 2 == 1 -> 180L
                else -> 350L
            }
        }
        vibrator.vibrate(VibrationEffect.createWaveform(timings, -1))
    }

    private fun localIpv4(): String {
        return try {
            NetworkInterface.getNetworkInterfaces().toList()
                .flatMap { it.inetAddresses.toList() }
                .firstOrNull { it is Inet4Address && !it.isLoopbackAddress && it.isSiteLocalAddress }
                ?.hostAddress ?: "IP-no-disponible"
        } catch (_: Exception) { "IP-no-disponible" }
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(CHANNEL_ID, "Receptor Noticias", NotificationManager.IMPORTANCE_LOW)
            getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
        }
    }

    private fun buildNotification(message: String): Notification {
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, CHANNEL_ID)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        return builder.setContentTitle("Noticias · receptor activo")
            .setContentText(message)
            .setSmallIcon(android.R.drawable.stat_sys_data_bluetooth)
            .setOngoing(true)
            .build()
    }

    private fun updateNotification(message: String) {
        getSystemService(NotificationManager::class.java).notify(NOTIFICATION_ID, buildNotification(message))
    }

    override fun onDestroy() {
        running.set(false)
        try { server?.close() } catch (_: Exception) {}
        try { wakeLock?.let { if (it.isHeld) it.release() } } catch (_: Exception) {}
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null
}
