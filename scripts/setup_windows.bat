@echo off
chcp 65001 >nul
set PYTHONUTF8=1
REM Instalacao no Windows (executar na raiz do projeto ou via duplo clique)
cd /d "%~dp0.."

set "NO_PAUSE=0"
if /I "%~1"=="--no-pause" (
    set "NO_PAUSE=1"
    shift
)

set "PY_CMD="
where py >nul 2>nul && (
    py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "PY_CMD=py -3"
)
if not defined PY_CMD (
    where python >nul 2>nul && (
        python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "PY_CMD=python"
    )
)
if not defined PY_CMD (
    echo [ERRO] Python 3.11+ nao encontrado no PATH.
    echo Instale em https://www.python.org/downloads/ marcando "Add Python to PATH"
    echo ou via terminal: winget install Python.Python.3.13
    if "%NO_PAUSE%"=="0" pause
    exit /b 1
)

%PY_CMD% scripts\setup.py %*
if errorlevel 1 (
    echo.
    echo [ERRO] A instalacao falhou. Verifique as mensagens acima.
    if "%NO_PAUSE%"=="0" pause
    exit /b 1
)
if "%NO_PAUSE%"=="0" pause
