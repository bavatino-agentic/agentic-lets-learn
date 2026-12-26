# Build the Windows installer.  Run from project root:  powershell -File packaging\build_windows.ps1
# Requires: Python 3.12, Inno Setup 6 (ISCC.exe) for the installer step (optional).
$ErrorActionPreference = "Stop"
$py = if (Test-Path .venv\Scripts\python.exe) { ".venv\Scripts\python.exe" } else { "python" }

& $py -m pip install -r requirements.txt -r packaging\requirements-build.txt
$env:PYTHONPATH = (Get-Location).Path
& $py packaging\prefetch_models.py
& $py -m PyInstaller packaging\lets-learn.spec --noconfirm --distpath dist --workpath build\pyi

$iscc = Get-Command iscc -ErrorAction SilentlyContinue
if (-not $iscc) {
    $candidates = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles}\Inno Setup 6\ISCC.exe",
        "${env:LOCALAPPDATA}\Programs\Inno Setup 6\ISCC.exe"
    )
    $iscc = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if ($iscc) { & $iscc packaging\lets-learn.iss; Write-Host "Installer: dist\Lets-Learn-Setup.exe" }
else { Write-Warning "Inno Setup not found - portable build only: dist\Lets Learn\Lets Learn.exe" }
