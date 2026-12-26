@echo off
REM Cria tarefa no Agendador de Tarefas do Windows: todo dia as 08:30
schtasks /Create /SC DAILY /TN "JobOutreachDaily" /TR "\"%~dp0run_daily.bat\"" /ST 08:30 /F
echo Tarefa criada. Para remover: schtasks /Delete /TN "JobOutreachDaily" /F
