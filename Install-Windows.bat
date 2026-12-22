@echo off
cd /d "%~dp0"
where py >nul 2>nul && (py -3 install.py %* & goto done)
where python >nul 2>nul && (python install.py %* & goto done)
echo Python 3 was not found. Install it from python.org (tick "Add Python to PATH"), then run this again.
:done
if errorlevel 1 pause
