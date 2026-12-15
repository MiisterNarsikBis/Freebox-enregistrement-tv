@echo off
cd /d "%~dp0"
py -m rec_recurrent || python -m rec_recurrent
pause
