@echo off
setlocal
cd /d "%~dp0"
echo === BTC 15m Caller: building BTC15mCaller.exe ===
python --version || (echo Python was not found. Install it from python.org and tick "Add Python to PATH". & pause & exit /b 1)
python -m pip install -r requirements.txt pyinstaller || goto :err
python -m PyInstaller --noconfirm --clean --onefile --windowed --name BTC15mCaller --icon app.ico --add-data app.ico:. --collect-submodules websockets --collect-submodules polymarket_us --collect-all nacl --hidden-import _cffi_backend --hidden-import btc_engine --hidden-import updater --hidden-import phone_server --hidden-import five_m --hidden-import live_check --hidden-import tape_backtest --hidden-import look_font --hidden-import look_wood --hidden-import sounds --hidden-import sound_data --exclude-module tkinter --exclude-module matplotlib caller_app.py || goto :err
echo.
echo Done! Your app is at:  %~dp0dist\BTC15mCaller.exe
pause
exit /b 0
:err
echo Build failed. Scroll up for the error.
pause
exit /b 1
