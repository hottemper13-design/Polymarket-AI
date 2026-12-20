@echo off
cd /d "%~dp0"
python -c "import PySide6, websockets, polymarket_us, requests" 2>nul || python -m pip install -r requirements.txt
start "" pythonw caller_app.py
