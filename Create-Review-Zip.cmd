@echo off
setlocal
cd /d "%~dp0"
where uv >nul 2>nul
if errorlevel 1 (
  echo The owner build needs uv, used by the workbench development environment.
  echo Install or restore that environment, then open this file again.
  echo Reviewers do not need uv, Python, or Bash.
  pause
  exit /b 1
)
echo Creating a portable ZIP of the currently selected saved review project.
echo This may take several minutes on the first build.
uv --system-certs run --project "%~dp0python-parser" --locked --group packaging python -B "%~dp0tools\review_package\build.py" --open-folder
set "BUILD_RESULT=%ERRORLEVEL%"
if not "%BUILD_RESULT%"=="0" pause
endlocal & exit /b %BUILD_RESULT%
