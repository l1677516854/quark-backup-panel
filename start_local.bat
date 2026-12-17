@echo off
cd /d "%~dp0"
set DATA_DIR=%~dp0data
set BACKUP_ROOT=%~dp0demo-backup
set PANEL_PORT=8600
rem Local preview: OpenList container must be running first; password must match OPENLIST_ADMIN_PASSWORD
set OPENLIST_URL=http://127.0.0.1:5244
set OPENLIST_ADMIN_PASS=quark-panel-local
if not exist "%~dp0demo-backup" mkdir "%~dp0demo-backup"
echo Panel URL: http://127.0.0.1:8600
echo Login: admin / the password you set yourself
start "" http://127.0.0.1:8600
python -m uvicorn app.main:app --host 127.0.0.1 --port 8600
pause
