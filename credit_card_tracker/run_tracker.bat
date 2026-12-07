@echo off
rem Start the card tracker (Windows). First run creates .venv and installs packages.
cd /d "%~dp0"
if not exist ".venv\Scripts\streamlit.exe" (
  python -m venv .venv || goto :error
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :error
)
start "" powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep 5; Start-Process 'http://localhost:8501'"
".venv\Scripts\streamlit.exe" run app.py %*
goto :eof
:error
echo Setup failed. Install Python 3.10+ from python.org (tick "Add python.exe to PATH") and try again.
pause
