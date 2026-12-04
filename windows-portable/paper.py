import json
import threading
import time
import socket
from http.server import BaseHTTPRequestHandler, HTTPServer
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox
from PIL import Image, ImageTk
import cv2
from google import genai
from google.genai import types
from pynput import mouse, keyboard

APP_DIR = Path(__file__).resolve().parent
CONFIG = APP_DIR / "paper-settings.json"
CAPTURES = APP_DIR / "capturas"
DEFAULT_PROMPT = (
    "Analiza esta fotografía con atención. Describe qué se ve, transcribe el texto "
    "importante y explica los conceptos relevantes de forma clara para estudiar. "
    "Si hay una pregunta, explica cómo razonarla y señala cualquier ambigüedad."
)

def load_settings():
    data = {"api_key": "", "model": "gemini-3.5-flash-lite", "prompt": DEFAULT_PROMPT, "camera": 0, "remote_token": "", "remote_port": 9000}
    try:
        data.update(json.loads(CONFIG.read_text(encoding="utf-8")))
    except Exception:
        pass
    return data

class PaperApp:
    def __init__(self, root):
        self.root = root
        self.root.title("PAPER — Capturador y analizador")
        self.root.geometry("1040x760")
        self.root.minsize(820, 620)
        self.settings = load_settings()
        self.cap = None
        self.camera_index = int(self.settings.get("camera", 0))
        self.running = True
        self.busy = False
        self.last_frame = None
        self.photo = None
        self.ctrl_down = False
        self.middle_down = False
        self.hotkey_fired = False
        self.remote_server = None
        self._build()
        self.refresh_cameras()
        self._start_hotkeys()
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def _build(self):
        outer = ttk.Frame(self.root, padding=12)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="PAPER", font=("Segoe UI", 22, "bold")).pack(anchor="w")
        ttk.Label(outer, text="Capturá una imagen, analizala con Gemini y consultá el resultado.",
                  foreground="#555").pack(anchor="w", pady=(0, 10))

        config = ttk.LabelFrame(outer, text="Configuración", padding=8)
        config.pack(fill="x")
        row = ttk.Frame(config); row.pack(fill="x", pady=3)
        ttk.Label(row, text="Clave API Gemini", width=18).pack(side="left")
        self.api = ttk.Entry(row, show="•"); self.api.pack(side="left", fill="x", expand=True)
        self.api.insert(0, self.settings.get("api_key", ""))
        row = ttk.Frame(config); row.pack(fill="x", pady=3)
        ttk.Label(row, text="Modelo", width=18).pack(side="left")
        self.model = ttk.Entry(row); self.model.pack(side="left", fill="x", expand=True)
        self.model.insert(0, self.settings.get("model", "gemini-3.5-flash-lite"))
        row = ttk.Frame(config); row.pack(fill="x", pady=3)
        ttk.Label(row, text="Cámara", width=18).pack(side="left")
        self.camera_var = tk.StringVar()
        self.camera_box = ttk.Combobox(row, textvariable=self.camera_var, state="readonly", width=35)
        self.camera_box.pack(side="left")
        self.camera_box.bind("<<ComboboxSelected>>", self.select_camera)
        ttk.Button(row, text="Buscar cámaras", command=self.refresh_cameras).pack(side="left", padx=8)

        remote = ttk.LabelFrame(outer, text="Control remoto por red local", padding=8)
        remote.pack(fill="x", pady=(8, 0))
        row = ttk.Frame(remote); row.pack(fill="x", pady=2)
        ttk.Label(row, text="Puerto", width=18).pack(side="left")
        self.remote_port = ttk.Entry(row, width=8); self.remote_port.pack(side="left")
        self.remote_port.insert(0, str(self.settings.get("remote_port", 9000)))
        ttk.Label(row, text="Token compartido", padding=(12, 0, 0, 0)).pack(side="left")
        self.remote_token = ttk.Entry(row, show="•"); self.remote_token.pack(side="left", fill="x", expand=True)
        self.remote_token.insert(0, self.settings.get("remote_token", ""))
        self.remote_button = ttk.Button(row, text="Activar recepción", command=self.start_remote)
        self.remote_button.pack(side="left", padx=8)
        self.remote_info = tk.StringVar(value="Recepción remota desactivada.")
        ttk.Label(remote, textvariable=self.remote_info, foreground="#555").pack(anchor="w")

        body = ttk.Panedwindow(outer, orient="horizontal")
        body.pack(fill="both", expand=True, pady=10)
        left = ttk.Frame(body); right = ttk.Frame(body)
        body.add(left, weight=1); body.add(right, weight=1)
        ttk.Label(left, text="Vista previa de cámara", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        self.preview = ttk.Label(left, text="Seleccioná una cámara para iniciar la vista previa",
                                 anchor="center", relief="solid")
        self.preview.pack(fill="both", expand=True, pady=5)
        actions = ttk.Frame(left); actions.pack(fill="x", pady=5)
        ttk.Button(actions, text="Tomar fotografía", command=self.capture).pack(side="left")
        ttk.Button(actions, text="Analizar última foto", command=self.analyze_last).pack(side="left", padx=8)
        ttk.Label(left, text="Atajo: mantené Ctrl y presioná la ruedita del mouse.",
                  foreground="#555").pack(anchor="w", pady=3)

        ttk.Label(right, text="Imagen capturada", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        self.image_view = ttk.Label(right, text="Todavía no hay fotografía", anchor="center", relief="solid")
        self.image_view.pack(fill="both", expand=True, pady=5)
        ttk.Label(right, text="Instrucciones para el análisis").pack(anchor="w")
        self.prompt = tk.Text(right, height=5, wrap="word", font=("Segoe UI", 9))
        self.prompt.pack(fill="x", pady=4)
        self.prompt.insert("1.0", self.settings.get("prompt", DEFAULT_PROMPT))
        ttk.Label(right, text="Resultado de Gemini", font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(8, 2))
        self.result = tk.Text(right, height=10, wrap="word", font=("Segoe UI", 10))
        self.result.pack(fill="both", expand=True)
        self.status = tk.StringVar(value="Listo. Buscá una cámara para comenzar.")
        ttk.Label(outer, textvariable=self.status, wraplength=980).pack(anchor="w", pady=(5, 0))

    def save_settings(self):
        self.settings = {
            "api_key": self.api.get().strip(),
            "model": self.model.get().strip() or "gemini-3.5-flash-lite",
            "prompt": self.prompt.get("1.0", "end").strip(),
            "camera": self.camera_index,
            "remote_token": self.remote_token.get().strip(),
            "remote_port": int(self.remote_port.get().strip() or "9000")
        }
        CONFIG.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8")

    def refresh_cameras(self):
        found = []
        for index in range(10):
            cap = cv2.VideoCapture(index, cv2.CAP_DSHOW if hasattr(cv2, "CAP_DSHOW") else 0)
            if cap.isOpened():
                ok, _ = cap.read()
                if ok:
                    found.append(index)
            cap.release()
        self.camera_box["values"] = [f"Cámara {i}" for i in found]
        if found:
            selected = self.camera_index if self.camera_index in found else found[0]
            self.camera_index = selected
            self.camera_var.set(f"Cámara {selected}")
            self.open_camera(selected)
            self.status.set(f"Se encontraron {len(found)} cámara(s).")
        else:
            self.camera_var.set("")
            self.status.set("No se detectaron cámaras. Conectá una webcam y volvé a buscar.")

    def select_camera(self, _event=None):
        try:
            index = int(self.camera_var.get().split()[-1])
            self.camera_index = index
            self.open_camera(index)
        except Exception:
            pass

    def open_camera(self, index):
        if self.cap:
            self.cap.release()
        backend = cv2.CAP_DSHOW if hasattr(cv2, "CAP_DSHOW") else 0
        self.cap = cv2.VideoCapture(index, backend)
        if not self.cap.isOpened():
            self.status.set(f"No se pudo abrir la cámara {index}.")
            self.cap = None
            return
        self.settings["camera"] = index
        self.update_preview()

    def update_preview(self):
        if not self.running:
            return
        if self.cap and self.cap.isOpened():
            ok, frame = self.cap.read()
            if ok:
                self.last_frame = frame
                self._show_frame(frame, self.preview, (500, 380))
        self.root.after(40, self.update_preview)

    def _show_frame(self, frame, target, bounds):
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        image = Image.fromarray(rgb)
        image.thumbnail(bounds)
        photo = ImageTk.PhotoImage(image)
        target.configure(image=photo, text="")
        if target is self.preview:
            self.photo = photo
        else:
            self.captured_photo = photo

    def capture(self):
        if self.busy:
            return
        if self.last_frame is None:
            self.status.set("No hay imagen de cámara disponible.")
            return
        CAPTURES.mkdir(exist_ok=True)
        self.last_path = CAPTURES / ("PAPER_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".jpg")
        cv2.imwrite(str(self.last_path), self.last_frame, [int(cv2.IMWRITE_JPEG_QUALITY), 94])
        self._show_frame(self.last_frame, self.image_view, (500, 330))
        self.status.set(f"Fotografía guardada: {self.last_path.name}")
        self.analyze_last()

    def analyze_last(self):
        if self.busy:
            return
        if not hasattr(self, "last_path") or not self.last_path.exists():
            self.status.set("Primero tomá una fotografía.")
            return
        api_key = self.api.get().strip()
        if not api_key:
            messagebox.showwarning("PAPER", "Ingresá la clave API de Gemini.")
            return
        self.save_settings()
        self.busy = True
        self.result.delete("1.0", "end")
        self.result.insert("end", "Analizando imagen…")
        threading.Thread(target=self._analyze_worker, args=(str(self.last_path), api_key,
                            self.model.get().strip() or "gemini-3.5-flash-lite",
                            self.prompt.get("1.0", "end").strip()), daemon=True).start()

    def _analyze_worker(self, path, api_key, model, prompt):
        try:
            data = Path(path).read_bytes()
            client = genai.Client(api_key=api_key)
            response = client.models.generate_content(
                model=model,
                contents=[types.Part.from_bytes(data=data, mime_type="image/jpeg"), prompt]
            )
            answer = (response.text or "").strip() or "Gemini no devolvió texto."
            self.root.after(0, lambda: self._show_result(answer))
        except Exception as exc:
            error = str(exc)
            self.root.after(0, lambda: self._show_result("Error al analizar: " + error))
        finally:
            self.busy = False

    def _show_result(self, text):
        self.result.delete("1.0", "end")
        self.result.insert("1.0", text)
        self.status.set("Análisis terminado.")

    def _start_hotkeys(self):
        def key_down(key):
            if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
                self.ctrl_down = True
        def key_up(key):
            if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
                self.ctrl_down = False
                self.hotkey_fired = False
        def click(x, y, button, pressed):
            if button == mouse.Button.middle:
                self.middle_down = pressed
                if pressed and self.ctrl_down and not self.hotkey_fired:
                    self.hotkey_fired = True
                    self.root.after(0, self.capture)
        self.key_listener = keyboard.Listener(on_press=key_down, on_release=key_up)
        self.mouse_listener = mouse.Listener(on_click=click)
        self.key_listener.start()
        self.mouse_listener.start()

    def start_remote(self):
        if self.remote_server:
            return
        token = self.remote_token.get().strip()
        if len(token) < 8:
            messagebox.showwarning("PAPER", "Usá un token compartido de al menos 8 caracteres.")
            return
        try:
            port = int(self.remote_port.get().strip())
            if not 1 <= port <= 65535:
                raise ValueError("Puerto fuera de rango.")
            app = self
            class CaptureHandler(BaseHTTPRequestHandler):
                def do_POST(self):
                    if self.path != "/capture":
                        self.send_error(404)
                        return
                    if self.headers.get("Authorization", "") != "Bearer " + token:
                        self.send_error(401)
                        return
                    app.root.after(0, app.capture)
                    self.send_response(202)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"accepted":true}')
                def log_message(self, *_args):
                    pass
            self.save_settings()
            self.remote_server = HTTPServer(("0.0.0.0", port), CaptureHandler)
            threading.Thread(target=self.remote_server.serve_forever, daemon=True).start()
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.connect(("8.8.8.8", 80))
                local_ip = sock.getsockname()[0]
                sock.close()
            except Exception:
                local_ip = "IP-DE-PAPER"
            self.remote_info.set(f"ACTIVO: http://{local_ip}:{port}/capture | Esperando solicitudes autenticadas.")
            self.remote_button.configure(text="Desactivar recepción", command=self.stop_remote)
            self.status.set("PAPER listo para recibir capturas desde la red local.")
        except Exception as exc:
            self.remote_server = None
            messagebox.showerror("PAPER", "No se pudo activar la recepción: " + str(exc))

    def stop_remote(self):
        if self.remote_server:
            self.remote_server.shutdown()
            self.remote_server.server_close()
            self.remote_server = None
        self.remote_info.set("Recepción remota desactivada.")
        self.remote_button.configure(text="Activar recepción", command=self.start_remote)

    def close(self):
        self.stop_remote()
        self.running = False
        for name in ("key_listener", "mouse_listener"):
            listener = getattr(self, name, None)
            if listener:
                listener.stop()
        if self.cap:
            self.cap.release()
        self.root.destroy()

if __name__ == "__main__":
    root = tk.Tk()
    PaperApp(root)
    root.mainloop()
