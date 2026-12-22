@echo off
cd /d "%~dp0"
py demo.py --open %*
if errorlevel 1 pause
