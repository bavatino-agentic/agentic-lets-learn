# Build the Windows installer.  Run from project root:  powershell -File packaging\build_windows.ps1
# Requires: Python 3.12, Inno Setup 6 (ISCC.exe) for the installer step (required when REQUIRE_INSTALLER=1).
$ErrorActionPreference = "Stop"
$py = if (Test-Path .venv\Scripts\python.exe) { ".venv\Scripts\python.exe" } else { "python" }

& $py -m pip install -r requirements.txt -r packaging\requirements-build.txt
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$env:PYTHONPATH = (Get-Location).Path
& $py packaging\prefetch_models.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& $py -m PyInstaller packaging\lets-learn.spec --noconfirm --distpath dist --workpath build\pyi
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$iscc = Get-Command iscc -ErrorAction SilentlyContinue
if (-not $iscc) {
    $candidates = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles}\Inno Setup 6\ISCC.exe",
        "${env:LOCALAPPDATA}\Programs\Inno Setup 6\ISCC.exe"
    )
    $iscc = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
}

if ($iscc) {
    & $iscc packaging\lets-learn.iss
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Inno Setup failed with exit code $LASTEXITCODE."
        exit $LASTEXITCODE
    }
    $installer = "dist\Lets-Learn-Setup.exe"
    if (-not (Test-Path $installer) -or ((Get-Item $installer).Length -le 0)) {
        Write-Error "Expected installer $installer was not produced or is empty."
        exit 1
    }
    Write-Host "Installer: $installer"
} elseif ($env:REQUIRE_INSTALLER -eq "1") {
    Write-Error "Inno Setup (ISCC.exe) not found, and REQUIRE_INSTALLER=1."
    exit 1
} else {
    Write-Warning "Inno Setup not found - portable build only: dist\Lets Learn\Lets Learn.exe"
}
