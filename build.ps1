$ErrorActionPreference = "Stop"

$python = Join-Path $PSScriptRoot ".venv-win\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    throw "Python virtual environment not found. Create .venv-win and install requirements-dev.txt first."
}

Push-Location $PSScriptRoot
try {
    & $python -c "import tkinter as tk; root = tk.Tk(); root.withdraw(); root.update_idletasks(); root.destroy()"
    if ($LASTEXITCODE -ne 0) {
        throw "Tkinter is not usable in this Python installation. Install a regular Python build from python.org before packaging KillEcho."
    }

    & $python -m PyInstaller --noconfirm --clean KillEcho.spec
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller failed with exit code $LASTEXITCODE."
    }

    $output = Join-Path $PSScriptRoot "dist\KillEcho.exe"
    if (-not (Test-Path -LiteralPath $output)) {
        throw "Build completed without producing $output."
    }
    Write-Host "KillEcho release executable: $output" -ForegroundColor Green
}
finally {
    Pop-Location
}
