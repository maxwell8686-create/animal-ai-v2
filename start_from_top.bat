@echo off
setlocal

cd /d "%~dp0"

echo.
echo Animal AI v2 - full startup
echo ===========================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo ERROR: Could not find .venv\Scripts\python.exe
    echo Run this from the Animal AI v2 folder after setting up the virtual environment.
    pause
    exit /b 1
)

echo [1/3] Full rescan of all videos, keeping confirmed detections...
".venv\Scripts\python.exe" -m animal_ai.cli detect --config configs\development.yaml --full-rescan
if errorlevel 1 (
    echo.
    echo ERROR: Full rescan failed.
    pause
    exit /b 1
)

echo.
echo [2/3] Rebuilding tracked animal fingerprints...
".venv\Scripts\python.exe" -m animal_ai.cli embeddings --config configs\development.yaml
if errorlevel 1 (
    echo.
    echo ERROR: Fingerprint rebuild failed.
    pause
    exit /b 1
)

echo.
echo [3/3] Starting dashboard...
echo Open http://127.0.0.1:5050 in your browser.
echo Press Ctrl+C in this window to stop the dashboard.
echo.
".venv\Scripts\python.exe" -m animal_ai.cli serve --config configs\development.yaml

endlocal

