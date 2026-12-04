@echo off
setlocal
cd /d "%~dp0"
py -3 -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
pyinstaller --noconfirm --clean --windowed --name Noticias --collect-all google.genai main.py
echo.
echo Listo. Ejecutable: dist\Noticias\Noticias.exe
pause
