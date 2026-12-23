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
  start "" pyw "%HERE%lyric_editor.pyw"
  exit /b
)
where pythonw >nul 2>nul
if %errorlevel%==0 (
  start "" pythonw "%HERE%lyric_editor.pyw"
  exit /b
)

python "%HERE%lyric_editor.py"
