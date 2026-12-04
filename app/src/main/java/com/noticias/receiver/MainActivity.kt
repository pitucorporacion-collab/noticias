package com.noticias.receiver

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.view.Gravity
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView

class MainActivity : Activity() {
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
            setText(getSharedPreferences("receiver", MODE_PRIVATE).getString("token", ""))
        }
        layout.addView(tokenInput)
        layout.addView(Button(this).apply {
            text = "Iniciar receptor"
            setOnClickListener { startReceiver() }
        })
        status = TextView(this).apply {
            textSize = 15f
            setPadding(0, 22, 0, 0)
            text = "El receptor funciona como servicio independiente."
        }
        layout.addView(status)
        setContentView(layout)
    }

    private fun startReceiver() {
        val token = tokenInput.text.toString().trim()
        if (token.length < 16) {
            status.text = "Ingresá el mismo token de la PC (mínimo 16 caracteres)."
            return
        }
        getSharedPreferences("receiver", MODE_PRIVATE).edit().putString("token", token).apply()
        val intent = Intent(this, ReceiverService::class.java).apply {
            action = ReceiverService.ACTION_START
        }
        try {
            startForegroundService(intent)
            status.text = "Receptor iniciado en segundo plano. Podés bloquear el celular."
        } catch (e: Exception) {
            status.text = "No se pudo iniciar el servicio: ${e.message}"
        }
    }
}
