@echo off
rem Factu para Windows: doble clic. La primera vez instala lo necesario.
chcp 65001 >nul
setlocal
set "PYTHONUTF8=1"
set "FACTU_DATOS=%LOCALAPPDATA%\Factu"
set "PY=%FACTU_DATOS%\venv\Scripts\python.exe"
cd /d "%~dp0"

"%PY%" -c "import requests, reportlab, cryptography, pypdf" >nul 2>&1 && goto abrir
set "BASE=py -3"
%BASE% -c "import tomllib" >nul 2>&1 || set "BASE=python"
%BASE% -c "import tomllib" >nul 2>&1 || goto sinpython
echo Instalando lo necesario, solo la primera vez...
%BASE% -m venv --clear "%FACTU_DATOS%\venv" || goto fallo
"%PY%" -m pip install -q -r requirements.txt || goto fallo

:abrir
"%PY%" -B app_web.py %*
if errorlevel 1 goto fallo
exit /b 0

:sinpython
echo Falta Python 3.11 o mas nuevo. Instalalo desde https://www.python.org/downloads/
echo y marca la casilla "Add python.exe to PATH". Despues abri Factu.bat de nuevo.
pause
exit /b 1

:fallo
echo No se pudo abrir Factu. Revisa la conexion a internet y el mensaje de arriba.
pause
exit /b 1
