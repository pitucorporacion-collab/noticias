import json
import threading
import time
import socket
import urllib.request
import re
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
    "Analiza la fotografía y responde de forma MUY CONCISA. "
    "Si es una pregunta de opción múltiple, indica solamente la letra correcta. "
    "Si es verdadero/falso, responde solamente VERDADERO o FALSO. "
    "No describas la imagen, no copies el enunciado ni expliques el razonamiento."
)

def load_settings():
    data = {"api_key": "", "model": "gemini-3.5-flash-lite", "prompt": DEFAULT_PROMPT, "camera": 0, "remote_token": "", "remote_port": 9000, "return_url": ""}
    try:
        data.update(json.loads(CONFIG.read_text(encoding="utf-8")))
    except Exception:
        pass
    # Migra la instrucción anterior, extensa, al nuevo formato conciso.
    old_prompt = (
        "Analiza esta fotografía con atención. Describe qué se ve, transcribe el texto "
        "importante y explica los conceptos relevantes de forma clara para estudiar. "
        "Si hay una pregunta, explica cómo razonarla y señala cualquier ambigüedad."
    )
    if data.get("prompt", "").strip() == old_prompt:
        data["prompt"] = DEFAULT_PROMPT
    return data

class PaperApp:
    def __init__(self, root):
        self.root = root
        self.root.title("PAPER — Capturador y analizador")
        self.root.geometry("900x620")
        self.root.minsize(760, 520)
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
        outer = ttk.Frame(self.root, padding=9)
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer); header.pack(fill="x")
        ttk.Label(header, text="PAPER", font=("Segoe UI", 19, "bold")).pack(side="left")
        self.api_status = tk.StringVar(value="API: esperando una captura")
        ttk.Label(header, textvariable=self.api_status, foreground="#245a9a").pack(side="right")

        config = ttk.LabelFrame(outer, text="Gemini y cámara", padding=6)
        config.pack(fill="x", pady=(5, 4))
        row = ttk.Frame(config); row.pack(fill="x", pady=2)
        ttk.Label(row, text="Clave API", width=12).pack(side="left")
        self.api = ttk.Entry(row, show="•"); self.api.pack(side="left", fill="x", expand=True)
        self.api.insert(0, self.settings.get("api_key", ""))
        ttk.Label(row, text="Modelo", padding=(8, 0, 0, 0)).pack(side="left")
        self.model = ttk.Entry(row, width=25); self.model.pack(side="left")
        self.model.insert(0, self.settings.get("model", "gemini-3.5-flash-lite"))
        row = ttk.Frame(config); row.pack(fill="x", pady=2)
        ttk.Label(row, text="Cámara", width=12).pack(side="left")
        self.camera_var = tk.StringVar()
        self.camera_box = ttk.Combobox(row, textvariable=self.camera_var, state="readonly", width=24)
        self.camera_box.pack(side="left")
        self.camera_box.bind("<<ComboboxSelected>>", self.select_camera)
        ttk.Button(row, text="Buscar cámaras", command=self.refresh_cameras).pack(side="left", padx=6)
        ttk.Label(row, text="Atajo: Ctrl + ruedita", foreground="#555").pack(side="right")

        remote = ttk.LabelFrame(outer, text="Recepción remota", padding=6)
        remote.pack(fill="x")
        row = ttk.Frame(remote); row.pack(fill="x")
        ttk.Label(row, text="Puerto").pack(side="left")
        self.remote_port = ttk.Entry(row, width=7); self.remote_port.pack(side="left", padx=(4, 10))
        self.remote_port.insert(0, str(self.settings.get("remote_port", 9000)))
        ttk.Label(row, text="Token").pack(side="left")
        self.remote_token = ttk.Entry(row, show="•"); self.remote_token.pack(side="left", fill="x", expand=True, padx=5)
        self.remote_token.insert(0, self.settings.get("remote_token", ""))
        self.remote_button = ttk.Button(row, text="Activar recepción", command=self.start_remote)
        self.remote_button.pack(side="right")
        self.remote_info = tk.StringVar(value="Recepción remota desactivada.")
        ttk.Label(remote, textvariable=self.remote_info, foreground="#555").pack(anchor="w", pady=(3, 0))
        return_row = ttk.Frame(remote); return_row.pack(fill="x", pady=(4, 0))
        ttk.Label(return_row, text="Devolver resultado a NOTICIAS", width=27).pack(side="left")
        self.return_url = ttk.Entry(return_row)
        self.return_url.pack(side="left", fill="x", expand=True)
        self.return_url.insert(0, self.settings.get("return_url", ""))

        body = ttk.Panedwindow(outer, orient="horizontal")
        body.pack(fill="both", expand=True, pady=6)
        left = ttk.Frame(body, padding=(0, 0, 5, 0))
        right = ttk.Frame(body, padding=(5, 0, 0, 0))
        body.add(left, weight=1); body.add(right, weight=1)
        ttk.Label(left, text="Cámara en vivo", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.preview = ttk.Label(left, text="Buscando cámara…", anchor="center", relief="solid")
        self.preview.pack(fill="both", expand=True, pady=3)
        ttk.Button(left, text="Tomar fotografía y analizar", command=self.capture).pack(anchor="w", pady=3)
        ttk.Label(right, text="Última captura", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.image_view = ttk.Label(right, text="Todavía no hay fotografía", anchor="center", relief="solid")
        self.image_view.pack(fill="both", expand=True, pady=3)
        ttk.Label(right, text="Resultado de Gemini", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(4, 1))
        self.result = tk.Text(right, height=8, wrap="word", font=("Segoe UI", 10))
        self.result.pack(fill="both", expand=True)
        self.result.insert("1.0", "El resultado del análisis aparecerá aquí.")

        prompt_frame = ttk.LabelFrame(outer, text="Instrucciones para Gemini (opcional)", padding=4)
        prompt_frame.pack(fill="x", pady=(3, 0))
        self.prompt = tk.Text(prompt_frame, height=2, wrap="word", font=("Segoe UI", 8))
        self.prompt.pack(fill="x")
        self.prompt.insert("1.0", self.settings.get("prompt", DEFAULT_PROMPT))
        self.status = tk.StringVar(value="Listo. Configurá Gemini y activá la recepción si vas a usar otra PC.")
        ttk.Label(outer, textvariable=self.status, wraplength=860, foreground="#333").pack(anchor="w", pady=(4, 0))

    def save_settings(self):
        self.settings = {
            "api_key": self.api.get().strip(),
            "model": self.model.get().strip() or "gemini-3.5-flash-lite",
            "prompt": self.prompt.get("1.0", "end").strip(),
            "camera": self.camera_index,
            "remote_token": self.remote_token.get().strip(),
            "remote_port": int(self.remote_port.get().strip() or "9000"),
            "return_url": self.return_url.get().strip()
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
                self._show_frame(frame, self.preview, (390, 250))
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
        self._show_frame(self.last_frame, self.image_view, (390, 210))
        self.status.set(f"Fotografía guardada: {self.last_path.name}")
        self.api_status.set("API: preparando imagen para Gemini…")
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
        self.api_status.set("API: enviando imagen a " + (self.model.get().strip() or "gemini-3.5-flash-lite") + "…")
        self.result.delete("1.0", "end")
        self.result.insert("end", "Esperando respuesta de Gemini…")
        threading.Thread(target=self._analyze_worker, args=(str(self.last_path), api_key,
                            self.model.get().strip() or "gemini-3.5-flash-lite",
                            self.prompt.get("1.0", "end").strip()), daemon=True).start()

    def _analyze_worker(self, path, api_key, model, prompt):
        started = time.monotonic()
        self.root.after(0, lambda: self.status.set("Enviando fotografía a Gemini…"))
        try:
            data = Path(path).read_bytes()
            client = genai.Client(api_key=api_key)
            response = client.models.generate_content(
                model=model,
                contents=[
                    types.Part.from_bytes(data=data, mime_type="image/jpeg"),
                    prompt + "\n\nFORMATO OBLIGATORIO, SIN EXPLICACIONES: devolvé exactamente dos líneas. Para opción múltiple A: RESPUESTA: A / SEÑAL: A; B: RESPUESTA: B / SEÑAL: B; C: RESPUESTA: C / SEÑAL: C; D: RESPUESTA: D / SEÑAL: D; E: RESPUESTA: E / SEÑAL: E. Para verdadero/falso verdadero: RESPUESTA: VERDADERO / SEÑAL: A. Para falso: RESPUESTA: FALSO / SEÑAL: B. Si no podés determinar la respuesta con claridad: RESPUESTA: INDETERMINADA / SEÑAL: N. No agregues títulos, descripción, razonamiento ni texto adicional."
                ]
            )
            answer = (response.text or "").strip() or "Gemini no devolvió texto."
            elapsed = time.monotonic() - started
            callback_status = self._send_result_to_noticias(answer)
            usage = getattr(response, "usage_metadata", None)
            usage_text = ""
            if usage:
                total = getattr(usage, "total_token_count", None)
                if total is not None:
                    usage_text = f" | tokens: {total}"
            self.root.after(0, lambda: self._show_result(answer, model, elapsed, usage_text, callback_status))
        except Exception as exc:
            error = str(exc)
            elapsed = time.monotonic() - started
            self.root.after(0, lambda: self._show_error(error, model, elapsed))
        finally:
            self.busy = False

    def _send_result_to_noticias(self, answer):
        url = self.settings.get("return_url", "").strip()
        token = self.settings.get("remote_token", "").strip()
        if not url:
            return "sin configurar: falta URL de retorno"
        if not url.startswith(("http://", "https://")) or len(token) < 8:
            return "configuración incompleta: revisá URL y token compartido"
        match = re.search(r"^\s*SEÑAL\s*:\s*([ABCDE])\s*$", answer, re.IGNORECASE | re.MULTILINE)
        signal = match.group(1).upper() if match else None
        payload = json.dumps({"text": answer, "signal": signal}).encode("utf-8")
        request = urllib.request.Request(url, data=payload, headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + token
        }, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                if response.status not in (200, 202):
                    raise RuntimeError("NOTICIAS respondió HTTP " + str(response.status))
            return "devolución enviada a NOTICIAS"
        except Exception as exc:
            return "falló devolución a NOTICIAS: " + str(exc)[:120]

    def _show_result(self, text, model, elapsed, usage_text="", callback_status="sin configurar"):
        self.result.delete("1.0", "end")
        self.result.insert("1.0", text)
        self.api_status.set(f"API: respuesta recibida · {model} · {elapsed:.1f} s{usage_text}")
        self.status.set("Análisis terminado; " + callback_status + ".")

    def _show_error(self, error, model, elapsed):
        self.result.delete("1.0", "end")
        self.result.insert("1.0", "No se pudo completar el análisis.\\n\\n" + error)
        self.api_status.set(f"API: ERROR · {model} · {elapsed:.1f} s")
        self.status.set("Falló la consulta a Gemini. Revisá conexión, clave, cuota y modelo.")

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
                    app.root.after(0, lambda: app.status.set("Solicitud remota recibida desde NOTICIAS."))
                    app.root.after(0, lambda: app.api_status.set("API: captura remota recibida; esperando análisis…"))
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
