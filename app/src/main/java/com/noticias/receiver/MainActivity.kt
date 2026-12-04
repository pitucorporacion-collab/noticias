package com.noticias.receiver

import android.app.Activity
import android.os.Bundle
import android.os.VibrationEffect
import android.os.Vibrator
import android.content.Context
import android.view.Gravity
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import java.net.Inet4Address
import java.net.NetworkInterface
import java.net.ServerSocket
import java.net.Socket
import java.nio.charset.Charset
import java.util.concurrent.atomic.AtomicBoolean
import org.json.JSONObject
import kotlin.concurrent.thread

class MainActivity : Activity() {
    private val running = AtomicBoolean(false)
    private var server: ServerSocket? = null
    private lateinit var status: TextView
    private lateinit var tokenInput: EditText

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(28, 36, 28, 28)
        }
        layout.addView(TextView(this).apply { text = "Noticias"; textSize = 28f })
        layout.addView(TextView(this).apply {
            text = "Receptor de comandos A–E por la red local"
            textSize = 16f
            setPadding(0, 12, 0, 18)
        })
        tokenInput = EditText(this).apply {
            hint = "Token compartido con la PC"
            setSingleLine(true)
            setText("CAMBIAR-ESTE-TOKEN")
        }
        layout.addView(tokenInput)
        layout.addView(Button(this).apply {
            text = "Iniciar receptor"
            setOnClickListener { startServer() }
        })
        status = TextView(this).apply {
            textSize = 15f
            setPadding(0, 22, 0, 0)
            text = "Receptor detenido"
        }
        layout.addView(status)
        setContentView(layout)
    }

    private fun startServer() {
        if (running.get()) return
        val token = tokenInput.text.toString().trim()
        if (token.length < 16 || token == "CAMBIAR-ESTE-TOKEN") {
            status.text = "Ingresá un token propio de al menos 16 caracteres."
            return
        }
        running.set(true)
        status.text = "Iniciando en el puerto 8765…"
        thread(name = "NoticiasHttpServer") {
            try {
                server = ServerSocket(8765)
                runOnUiThread {
                    status.text = "Escuchando en ${localIpv4()}:8765\nPOST /command"
                }
                while (running.get()) {
                    val client = server!!.accept()
                    thread { handleClient(client, token) }
                }
            } catch (e: Exception) {
                running.set(false)
                runOnUiThread { status.text = "Error del receptor: ${e.message}" }
            }
        }
    }

    private fun handleClient(socket: Socket, expectedToken: String) {
        socket.use { client ->
            client.soTimeout = 5000
            val input = client.getInputStream()
            val headerBytes = ArrayList<Byte>()
            var matched = 0
            val delimiter = byteArrayOf(13, 10, 13, 10)
            while (matched < 4) {
                val b = input.read()
                if (b < 0) return
                headerBytes.add(b.toByte())
                matched = if (b.toByte() == delimiter[matched]) matched + 1 else if (b.toByte() == 13.toByte()) 1 else 0
                if (headerBytes.size > 8192) return
            }
            val headerText = headerBytes.toByteArray().toString(Charset.forName("UTF-8"))
            val lines = headerText.split("\r\n")
            val requestLine = lines.firstOrNull().orEmpty()
            val auth = lines.firstOrNull { it.startsWith("Authorization:", true) }
                ?.substringAfter(":")?.trim().orEmpty()
            val length = lines.firstOrNull { it.startsWith("Content-Length:", true) }
                ?.substringAfter(":")?.trim()?.toIntOrNull() ?: 0
            if (length !in 1..16) return
            val body = ByteArray(length)
            var offset = 0
            while (offset < length) {
                val count = input.read(body, offset, length - offset)
                if (count < 0) break
                offset += count
            }
            val command = try {\n                JSONObject(body.toString(Charsets.UTF_8)).optString("command").trim().uppercase()\n            } catch (_: Exception) { "" }
            val valid = requestLine.startsWith("POST /command ") &&
                auth == "Bearer $expectedToken" && command in listOf("A", "B", "C", "D", "E")
            val response = if (valid) "200 OK" else "401 Unauthorized"
            val message = if (valid) "OK: $command" else "Comando no autorizado o inválido"
            if (valid) {
                runOnUiThread {
                    status.text = "Último comando recibido: $command"
                    vibratePhone(command[0] - 'A' + 1)
                }
            }
            val bytes = "HTTP/1.1 $response\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: ${message.toByteArray().size}\r\nConnection: close\r\n\r\n$message"
                .toByteArray(Charsets.UTF_8)
            client.getOutputStream().apply { write(bytes); flush() }
        }
    }

    private fun vibratePhone(count: Int) {
        val vibrator = getSystemService(Context.VIBRATOR_SERVICE) as Vibrator
        val timings = LongArray(count * 2) { index -> if (index % 2 == 0) 120L else 180L }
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

    override fun onDestroy() {
        running.set(false)
        try { server?.close() } catch (_: Exception) {}
        super.onDestroy()
    }
}
