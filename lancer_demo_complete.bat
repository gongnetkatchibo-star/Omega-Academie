@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY=..\venv_local\Scripts\python.exe
if not exist "%PY%" (
  echo Premiere fois : lance d abord installer_et_lancer.bat pour installer Python et les bibliotheques.
  pause
  exit /b 1
)
"%PY%" -m pip install -q -r requirements.txt
start "" http://127.0.0.1:5050
"%PY%" demo_locale.py
pause
