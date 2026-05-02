@echo off
echo ============================================
echo  EMERGE Tools - Windows Executable Builder
echo ============================================

:: Check Python
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python not found. Install Python 3.10+ and add to PATH.
    pause & exit /b 1
)

:: Install dependencies
echo Installing dependencies...
pip install -r requirements.txt --quiet
if errorlevel 1 (
    echo ERROR: Failed to install dependencies.
    pause & exit /b 1
)

:: Clean previous builds
if exist build rmdir /s /q build
if exist dist  rmdir /s /q dist

:: Build executable
echo Building EmergeTools.exe ...
pyinstaller emerge_tools.spec

if errorlevel 1 (
    echo ERROR: Build failed. Check output above.
    pause & exit /b 1
)

echo.
echo BUILD COMPLETE
echo Executable: dist\EmergeTools.exe
echo.
pause
