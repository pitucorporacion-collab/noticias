# Noticias Portable para Windows

Primera versión del emisor de escritorio.

## Qué hace
- Detecta cuando mantenés presionado el clic izquierdo y, sin soltarlo, presionás el clic central (ruedita).
- Captura el monitor principal.
- Envía la imagen a Gemini mediante la API de Google usando el prompt configurable.
- Extrae una respuesta A, B, C, D o E.
- Envía esa letra al celular mediante HTTP POST.

## Preparación
1. Instalá Python 3.11 o superior en Windows.
2. Ejecutá `BUILD-PORTABLE.bat`.
3. El ejecutable queda en `dist\Noticias\Noticias.exe` (carpeta portable; no requiere instalar Python en la PC donde se use).
4. Abrí Noticias, cargá tu clave API de Gemini, el modelo, la URL del receptor del celular y el token compartido.
5. Presioná **Guardar y comenzar**.

## Configuración de comunicación
El emisor envía `POST` a la URL configurada, con JSON `{"command":"A"}` y, si se configuró, encabezado `Authorization: Bearer TOKEN`.

**Importante:** el endpoint del receptor Android todavía debe coincidir con este contrato. La URL inicial es solo un ejemplo; no se afirma que el receptor actual ya esté listo para recibirla. La clave API se guarda localmente en `settings.json`; no compartas ese archivo.

## Atajo de captura
Mantené apretado el botón izquierdo del mouse y, mientras lo mantenés, hacé clic en la ruedita. La captura se procesa una vez por pulsación conjunta.
