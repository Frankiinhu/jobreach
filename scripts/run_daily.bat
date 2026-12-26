@echo off
REM Rotina diaria: busca vagas, pontua, sincroniza respostas e sugere acoes. NUNCA envia e-mails.
cd /d "%~dp0.."
call .venv\Scripts\activate.bat
python cli.py daily >> data\daily.log 2>&1
