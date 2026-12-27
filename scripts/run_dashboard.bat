@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
    echo [ERRO] Ambiente virtual nao encontrado.
    echo Execute primeiro: scripts\setup_windows.bat
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m streamlit run app.py
