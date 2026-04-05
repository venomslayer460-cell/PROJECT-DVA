@echo off
taskkill /F /IM python.exe /T 2>nul
echo Starting Desktop Voice Assistant...
.\.venv\Scripts\python.exe main.py
pause
