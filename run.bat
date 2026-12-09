@echo off
setlocal
set "HERE=%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
  py -3 -m pip install -q -r "%HERE%requirements.txt"
) else (
  python -m pip install -q -r "%HERE%requirements.txt"
)

where pyw >nul 2>nul
if %errorlevel%==0 (
  start "" pyw "%HERE%main.pyw"
  exit /b
)
where pythonw >nul 2>nul
if %errorlevel%==0 (
  start "" pythonw "%HERE%main.pyw"
  exit /b
)

rem No windowless launcher was found; fall back to a normal console run.
python "%HERE%main.py"
