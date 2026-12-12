@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  py -3 -m venv .venv
  if errorlevel 1 python -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
if not defined FAIR_VALUE_ADMIN_KEY (
  for /f %%i in ('powershell -NoProfile -Command "[guid]::NewGuid().ToString()"') do set FAIR_VALUE_ADMIN_KEY=%%i
)
if not defined APP_ENV set APP_ENV=development
echo.
echo FAIR VALUE va demarrer sur http://127.0.0.1:8000
echo Cle administrateur locale generee pour cette session : %FAIR_VALUE_ADMIN_KEY%
echo Conservez-la pour ouvrir FAIR DATA. Ne reutilisez pas cette cle en production.
echo.
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause
