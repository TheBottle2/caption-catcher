@echo off
setlocal
set "DIR=%~dp0"
set "PY=%DIR%venv\Scripts\python.exe"

if not exist "%PY%" (
  echo HATA: venv bulunamadi: %PY% 1>&2
  echo Kurulum: cd "%DIR%" ^&^& python -m venv venv ^&^& venv\Scripts\python -m pip install -r requirements.txt 1>&2
  exit /b 1
)

"%PY%" "%DIR%main.py" %*