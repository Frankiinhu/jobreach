@echo off
REM Instalação no Windows (executar uma vez, na raiz do projeto ou via duplo clique)
cd /d "%~dp0.."
where py >nul 2>nul || (echo Python nao encontrado. Instale em python.org marcando "Add to PATH". & exit /b 1)
py -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
if not exist .env copy .env.example .env
if not exist profile.yaml copy profile.example.yaml profile.yaml
if not exist watchlist.yaml copy watchlist.example.yaml watchlist.yaml
python cli.py init
echo.
echo Pronto. Edite profile.yaml, watchlist.yaml e .env. Depois: scripts\run_dashboard.bat
