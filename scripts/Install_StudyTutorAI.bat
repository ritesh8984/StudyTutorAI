@echo off
setlocal EnableExtensions

set "SCRIPT_DIR=%~dp0"
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"

if exist "%SCRIPT_DIR%\StudyTutorAI\StudyTutorAI.exe" (
    set "ST_SRC=%SCRIPT_DIR%\StudyTutorAI"
) else if exist "%SCRIPT_DIR%\StudyTutorAI.exe" (
    set "ST_SRC=%SCRIPT_DIR%"
) else (
    echo [ERROR] Could not find StudyTutorAI\StudyTutorAI.exe next to this installer.
    echo Please extract the full zip archive before running Install_StudyTutorAI.bat.
    if /I not "%~1"=="/S" pause
    exit /b 1
)

set "ST_DST=%LOCALAPPDATA%\StudyTutorAI"

echo Installing StudyTutorAI to "%ST_DST%"...

taskkill /IM StudyTutorAI.exe /T >nul 2>&1
if not errorlevel 1 (
    ping 127.0.0.1 -n 2 >nul
    taskkill /IM StudyTutorAI.exe /F /T >nul 2>&1
)

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$ErrorActionPreference = 'Stop';" ^
    "$src = [System.IO.Path]::GetFullPath($env:ST_SRC);" ^
    "$dst = [System.IO.Path]::GetFullPath($env:ST_DST);" ^
    "if ($src -ieq $dst) { throw 'Source and destination folders are identical.' }" ^
    "if (Test-Path -LiteralPath $dst) { Remove-Item -LiteralPath $dst -Recurse -Force }" ^
    "New-Item -ItemType Directory -Path $dst -Force | Out-Null;" ^
    "Copy-Item -Path (Join-Path $src '*') -Destination $dst -Recurse -Force;" ^
    "$exePath = Join-Path $dst 'StudyTutorAI.exe';" ^
    "$icoInternal = Join-Path $dst '_internal\assets\icon.ico';" ^
    "$icoRoot = Join-Path $dst 'assets\icon.ico';" ^
    "if (Test-Path -LiteralPath $icoInternal) { $iconLoc = $icoInternal } elseif (Test-Path -LiteralPath $icoRoot) { $iconLoc = $icoRoot } else { $iconLoc = ($exePath + ',0') };" ^
    "$wsh = New-Object -ComObject WScript.Shell;" ^
    "$desktopDir = [Environment]::GetFolderPath('Desktop');" ^
    "$programsDir = [Environment]::GetFolderPath('Programs');" ^
    "New-Item -ItemType Directory -Path $programsDir -Force | Out-Null;" ^
    "foreach ($dir in @($desktopDir, $programsDir)) {" ^
    "    $lnk = $wsh.CreateShortcut((Join-Path $dir 'StudyTutorAI.lnk'));" ^
    "    $lnk.TargetPath = $exePath;" ^
    "    $lnk.WorkingDirectory = $dst;" ^
    "    $lnk.IconLocation = $iconLoc;" ^
    "    $lnk.Description = 'StudyTutorAI Offline Focus Monitor';" ^
    "    $lnk.Save();" ^
    "}" ^
    "Write-Host ('Installed executable : ' + $exePath);" ^
    "Write-Host ('Shortcut icon        : ' + $iconLoc);" ^
    "Write-Host ('Desktop shortcut     : ' + (Join-Path $desktopDir 'StudyTutorAI.lnk'));" ^
    "Write-Host ('Start Menu shortcut  : ' + (Join-Path $programsDir 'StudyTutorAI.lnk'));"

if errorlevel 1 (
    echo.
    echo [ERROR] Installation failed.
    if /I not "%~1"=="/S" pause
    exit /b 1
)

echo.
echo StudyTutorAI has been installed successfully.
echo Note: Your settings and logs stay preserved in "%%APPDATA%%\StudyTutorAI".
if /I not "%~1"=="/S" pause
exit /b 0
