import base64
import io
import json
import re
import threading
import time
import json
import socket
from http.server import BaseHTTPRequestHandler, HTTPServer
import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path

import mss
from PIL import Image
import requests
from pynput import mouse, keyboard
from google import genai
from google.genai import types

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "settings.json"
DEFAULT_PROMPT = """Analiza la captura de pantalla. Si contiene una pregunta de opción múltiple, identifica la opción correcta.
Respondé ÚNICAMENTE con una letra mayúscula: A, B, C, D o E.
No agregues explicaciones, signos ni ningún otro texto.
Si no podés determinar una opción con seguridad, respondé únicamente E."""

def load_config():
    defaults = {
        "gemini_api_key": "",
        "gemini_model": "gemini-3.5-flash-lite",
        "phone_url": "http://192.168.1.100:8765/command",
        "phone_token": "",
        "paper_url": "http://192.168.1.100:9000/capture",
        "paper_token": "",
        "paper_return_port": 9001,
        "prompt": DEFAULT_PROMPT
    }
    try:
        saved = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        defaults.update(saved)
    except Exception:
        pass
    if defaults.get("gemini_model") in ("", "gemini-2.5-flash"):
        defaults["gemini_model"] = "gemini-3.5-flash-lite"
    return defaults

def save_config(cfg):
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

class NoticiasPortable:
    def __init__(self, root):
        self.root = root
        self.root.title("Noticias")
        self.root.geometry("620x590")
        self.root.minsize(560, 520)
        self.cfg = load_config()
        self.listener = None
        self.hotkey_listener = None
        self.hotkey_keys = set()
        self.hotkey_fired = False
        self.ctrl_down = False
        self.remote_fired = False
        self.pressed = set()
        self.busy = False
        self.enabled = False
        self.paper_return_server = None
        self.paper_return_thread = None
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.hotkey_listener = keyboard.Listener(on_press=self.on_key_press, on_release=self.on_key_release)
        self.hotkey_listener.start()

    def _build_ui(self):
        pad = {"padx": 10, "pady": 5}
        outer = ttk.Frame(self.root, padding=12)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="NOTICIAS", font=("Segoe UI", 19, "bold")).pack(anchor="w")
        ttk.Label(outer, text="Captura → Gemini → respuesta al celular", foreground="#555").pack(anchor="w", pady=(0, 8))

        form = ttk.Frame(outer)
        form.pack(fill="x")
        self.api = self._field(form, "Clave API de Gemini", self.cfg["gemini_api_key"], show="•")
        self.model = self._field(form, "Modelo Gemini", self.cfg["gemini_model"])
        self.phone = self._field(form, "Dirección del celular (URL)", self.cfg["phone_url"])
        self.token = self._field(form, "Token del celular", self.cfg["phone_token"], show="•")
        self.paper_url = self._field(form, "PAPER remoto (URL)", self.cfg["paper_url"])
        self.paper_token = self._field(form, "Token compartido PAPER", self.cfg["paper_token"], show="•")
        self.paper_return_port = self._field(form, "Puerto de retorno PAPER", str(self.cfg["paper_return_port"]))

        ttk.Label(outer, text="Prompt de análisis").pack(anchor="w", **pad)
        self.prompt = tk.Text(outer, height=7, wrap="word", font=("Segoe UI", 9))
        self.prompt.pack(fill="x", padx=10)
        self.prompt.insert("1.0", self.cfg["prompt"])

        row = ttk.Frame(outer)
        row.pack(fill="x", pady=10)
        self.start_btn = ttk.Button(row, text="Guardar y comenzar", command=self.start)
        self.start_btn.pack(side="left")
        ttk.Button(row, text="Detener", command=self.stop).pack(side="left", padx=8)
        ttk.Button(row, text="Probar vibración (A)", command=lambda: self.send_answer("A")).pack(side="left")
        ttk.Button(row, text="Ocultar", command=self.hide_window).pack(side="right")

        ttk.Label(outer, text="Captura local: clic izquierdo + central. PAPER remoto: Ctrl + clic central. Mostrar ventana: Ctrl + Alt + Mayús.").pack(anchor="w", padx=10, pady=4)
        self.status = tk.StringVar(value="Detenido. Configurá la API y la dirección del celular.")
        ttk.Label(outer, textvariable=self.status, wraplength=580).pack(anchor="w", padx=10, pady=5)
        ttk.Label(outer, text="Registro").pack(anchor="w", padx=10)
        self.logbox = tk.Text(outer, height=8, state="disabled", wrap="word", font=("Consolas", 9))
        self.logbox.pack(fill="both", expand=True, padx=10, pady=(2, 8))

    def hide_window(self):
        self.root.withdraw()
        self.log("Ventana ocultada. Para mostrarla: Ctrl + Alt + Mayús.")

    def show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self.set_status("Ventana visible. El capturador sigue funcionando si estaba iniciado.")

    def _modifier_name(self, key):
        if key in (keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
            return "ctrl"
        if key in (keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr):
            return "alt"
        if key in (keyboard.Key.shift, keyboard.Key.shift_l, keyboard.Key.shift_r):
            return "shift"
        return None

    def on_key_press(self, key):
        if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
            self.ctrl_down = True
        name = self._modifier_name(key)
        if name:
            self.hotkey_keys.add(name)
        if {"ctrl", "alt", "shift"}.issubset(self.hotkey_keys) and not self.hotkey_fired:
            self.hotkey_fired = True
            self.root.after(0, self.show_window)

    def on_key_release(self, key):
        if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
            self.ctrl_down = False
            self.remote_fired = False
        name = self._modifier_name(key)
        if name:
            self.hotkey_keys.discard(name)
            self.hotkey_fired = False

    def _field(self, parent, label, value, show=None):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=3)
        ttk.Label(row, text=label, width=27).pack(side="left")
        entry = ttk.Entry(row, show=show)
        entry.pack(side="left", fill="x", expand=True)
        entry.insert(0, value)
        return entry

    def log(self, msg):
        def write():
            self.logbox.configure(state="normal")
            self.logbox.insert("end", time.strftime("[%H:%M:%S] ") + msg + "\n")
            self.logbox.see("end")
            self.logbox.configure(state="disabled")
        self.root.after(0, write)

    def set_status(self, msg):
        self.root.after(0, lambda: self.status.set(msg))

    def collect(self):
        self.cfg = {
            "gemini_api_key": self.api.get().strip(),
            "gemini_model": self.model.get().strip() or "gemini-3.5-flash-lite",
            "phone_url": self.phone.get().strip(),
            "phone_token": self.token.get().strip(),
            "paper_url": self.paper_url.get().strip(),
            "paper_token": self.paper_token.get().strip(),
            "paper_return_port": int(self.paper_return_port.get().strip() or "9001"),
            "prompt": self.prompt.get("1.0", "end").strip()
        }
        save_config(self.cfg)

    def start(self):
        try:
            self.collect()
            if not self.cfg["gemini_api_key"]:
                raise ValueError("Ingresá la clave API de Gemini.")
            if not self.cfg["phone_url"].startswith(("http://", "https://")):
                raise ValueError("La URL del celular debe comenzar con http:// o https://.")
            if self.listener:
                self.listener.stop()
            self.enabled = True
            self.listener = mouse.Listener(on_click=self.on_click)
            self.listener.start()
            self.start_paper_return_server()
            self.set_status("ACTIVO. Esperando capturas y devoluciones de PAPER.")
            self.log("Capturador iniciado. Atajo: izquierdo + central.")
        except Exception as exc:
            messagebox.showerror("Noticias", str(exc))

    def start_paper_return_server(self):
        token = self.cfg.get("paper_token", "").strip()
        if not token or not self.cfg.get("paper_url", "").strip():
            self.log("Retorno PAPER desactivado: configurá URL y token de PAPER para habilitarlo.")
            return
        if self.paper_return_server:
            return
        port = int(self.cfg.get("paper_return_port", 9001))
        app = self
        class ResultHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path != "/result":
                    self.send_error(404)
                    return
                if self.headers.get("Authorization", "") != "Bearer " + token:
                    self.send_error(401)
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if length <= 0 or length > 262144:
                        self.send_error(413)
                        return
                    payload = json.loads(self.rfile.read(length).decode("utf-8"))
                    result_text = str(payload.get("text", ""))[:20000]
                    signal = str(payload.get("signal", "")).strip().upper()
                    if signal not in ("A", "B", "C", "D", "E"):
                        text_match = re.search(r"\\bSEÑAL\\s*:\\s*([ABCDE])\\b", result_text, re.IGNORECASE)
                        signal = text_match.group(1).upper() if text_match else ""
                    if not result_text:
                        self.send_error(400, "Missing result text")
                        return
                    self.send_response(202)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"received":true}')
                    app.log("Resultado recibido desde PAPER: " + result_text[:500].replace("\n", " "))
                    if signal in ("A", "B", "C", "D", "E"):
                        app.log("Señal de PAPER: " + signal + ". Enviando al celular.")
                        app.send_answer(signal)
                    else:
                        app.log("PAPER devolvió el análisis sin señal A–E; no se envió vibración.")
                        app.set_status("PAPER devolvió el análisis, pero no una señal A–E.")
                except Exception as exc:
                    app.log("Error procesando devolución de PAPER: " + str(exc))
                    self.send_error(400, "Invalid result payload")
            def log_message(self, *_args):
                pass
        self.paper_return_server = HTTPServer(("0.0.0.0", port), ResultHandler)
        self.paper_return_thread = threading.Thread(target=self.paper_return_server.serve_forever, daemon=True)
        self.paper_return_thread.start()
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.connect(("8.8.8.8", 80))
            local_ip = sock.getsockname()[0]
            sock.close()
        except Exception:
            local_ip = "IP-DE-NOTICIAS"
        self.log(f"Retorno PAPER activo: http://{local_ip}:{port}/result")

    def stop_paper_return_server(self):
        if self.paper_return_server:
            self.paper_return_server.shutdown()
            self.paper_return_server.server_close()
            self.paper_return_server = None
            self.log("Servidor de retorno PAPER detenido.")

    def stop(self):
        self.enabled = False
        self.stop_paper_return_server()
        if self.listener:
            self.listener.stop()
            self.listener = None
        self.set_status("Detenido.")
        self.log("Capturador detenido.")

    def on_click(self, x, y, button, pressed):
        if button == mouse.Button.middle:
            if pressed and self.ctrl_down and not self.remote_fired:
                self.remote_fired = True
                threading.Thread(target=self.send_paper_capture, daemon=True).start()
            if not pressed:
                self.remote_fired = False
        if button not in (mouse.Button.left, mouse.Button.middle):
            return
        if pressed:
            self.pressed.add(button)
            if (not self.ctrl_down and self.enabled and not self.busy
                    and mouse.Button.left in self.pressed and mouse.Button.middle in self.pressed):
                self.busy = True
                threading.Thread(target=self.process_capture, daemon=True).start()
        else:
            self.pressed.discard(button)

    def send_paper_capture(self):
        try:
            url = self.cfg.get("paper_url", "").strip()
            token = self.cfg.get("paper_token", "").strip()
            if not url.startswith(("http://", "https://")) or not token:
                raise ValueError("Configurá la URL y el token compartido de PAPER.")
            response = requests.post(url, headers={"Authorization": "Bearer " + token}, timeout=5)
            response.raise_for_status()
            self.log("Solicitud de captura enviada a PAPER.")
            self.set_status("PAPER recibió la solicitud de captura.")
        except Exception as exc:
            self.log("No se pudo solicitar captura a PAPER: " + str(exc))
            self.set_status("Error al contactar PAPER. Revisá IP, puerto, token y firewall.")

    def process_capture(self):
        try:
            self.set_status("Capturando pantalla…")
            time.sleep(0.15)
            with mss.mss() as sct:
                shot = sct.grab(sct.monitors[1])
                img = Image.frombytes("RGB", shot.size, shot.rgb)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=88)
            self.log(f"Captura realizada ({img.width}×{img.height}). Enviando a Gemini…")
            client = genai.Client(api_key=self.cfg["gemini_api_key"])
            response = None
            for attempt, wait_seconds in enumerate((0, 3, 8), start=1):
                if wait_seconds:
                    self.log(f"Gemini ocupado. Reintentando en {wait_seconds} segundos ({attempt}/3)…")
                    time.sleep(wait_seconds)
                try:
                    response = client.models.generate_content(
                        model=self.cfg["gemini_model"],
                        contents=[
                            types.Part.from_bytes(data=buf.getvalue(), mime_type="image/jpeg"),
                            self.cfg["prompt"]
                        ]
                    )
                    break
                except Exception as api_error:
                    error_text = str(api_error).upper()
                    temporary = any(marker in error_text for marker in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "500", "INTERNAL"))
                    if not temporary or attempt == 3:
                        raise
            if response is None:
                raise RuntimeError("Gemini no devolvió respuesta después de los reintentos.")
            raw = (response.text or "").strip().upper()
            match = re.search(r"\b([ABCDE])\b", raw)
            if not match:
                raise ValueError("Gemini no devolvió una letra A–E. Respuesta: " + raw[:120])
            answer = match.group(1)
            self.log("Gemini respondió: " + answer)
            self.set_status("Gemini respondió " + answer + ". Enviando al celular…")
            self.send_answer(answer)
        except Exception as exc:
            self.log("ERROR: " + str(exc))
            self.set_status("Error: " + str(exc)[:180])
        finally:
            self.busy = False

    def send_answer(self, answer):
        try:
            headers = {"Content-Type": "application/json"}
            if self.cfg["phone_token"]:
                headers["Authorization"] = "Bearer " + self.cfg["phone_token"]
            response = requests.post(
                self.cfg["phone_url"],
                json={"command": answer},
                headers=headers,
                timeout=5
            )
            response.raise_for_status()
            self.log(f"Orden {answer} enviada al celular (HTTP {response.status_code}).")
            self.set_status(f"Orden {answer} enviada al celular.")
        except Exception as exc:
            self.log("No se pudo enviar al celular: " + str(exc))
            self.set_status("No se pudo enviar al celular. Revisá IP, puerto y token.")

    def close(self):
        self.stop()
        self.stop_paper_return_server()
        if self.hotkey_listener:
            self.hotkey_listener.stop()
            self.hotkey_listener = None
        self.root.destroy()

if __name__ == "__main__":
    root = tk.Tk()
    app = NoticiasPortable(root)
    root.mainloop()
