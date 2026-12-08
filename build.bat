@echo off
REM Creates a virtual environment, installs dependencies and builds the exe.
if not exist .venv python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
pyinstaller --noconfirm main.spec
echo.
echo Done: dist\BatteryDurabilityTester.exe
pause
