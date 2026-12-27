@echo off
chcp 65001 >nul
set PYTHONUTF8=1
REM Rotina diaria: busca vagas, pontua, sincroniza respostas e sugere acoes. NUNCA envia e-mails.
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
    echo [ERRO] Ambiente virtual nao encontrado. Execute scripts\setup_windows.bat primeiro.
    exit /b 1
)
if not exist data mkdir data
".venv\Scripts\python.exe" cli.py daily >> data\daily.log 2>&1
