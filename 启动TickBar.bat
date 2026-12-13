@echo off
cd /d "%~dp0"
set "PYW="
for %%V in (313 312 311 310) do (
    if not defined PYW if exist "%LocalAppData%\Programs\Python\Python%%V\pythonw.exe" set "PYW=%LocalAppData%\Programs\Python\Python%%V\pythonw.exe"
)
if defined PYW (
    start "" "%PYW%" "%~dp0TickBar.pyw"
    exit /b 0
)
where pyw >nul 2>nul
if %errorlevel%==0 (
    start "" pyw "%~dp0TickBar.pyw"
    exit /b 0
)
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw "%~dp0TickBar.pyw"
    exit /b 0
)
echo Python not found. Please install Python 3.10+ first: https://www.python.org/downloads/
pause
