# Creates .venv and installs the dependencies. Run from this folder:
#   powershell -ExecutionPolicy Bypass -File install.ps1
Set-Location $PSScriptRoot

$python = $null
foreach ($c in @(@('py', '-3'), @('python'))) {
    if (-not (Get-Command $c[0] -ErrorAction SilentlyContinue)) { continue }
    $rest = @($c | Select-Object -Skip 1)
    & $c[0] @rest -c "import sys; sys.exit(not (sys.version_info >= (3, 10) and sys.maxsize > 2**32))"
    if ($LASTEXITCODE -eq 0) { $python = $c; break }
}
if (-not $python) { Write-Host "64-bit Python 3.10 or newer is required: https://www.python.org/downloads/"; exit 1 }

$rest = @($python | Select-Object -Skip 1)
& $python[0] @rest -m venv .venv
if ($LASTEXITCODE -ne 0) { Write-Host "Could not create .venv"; exit 1 }

$req = @('-r', 'requirements.txt')
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    Write-Host "NVIDIA GPU found: installing the CUDA libraries too (large download)"
    $req += @('-r', 'requirements-gpu.txt')
} else {
    Write-Host "No NVIDIA GPU found: transcription will run on the CPU"
}
& .\.venv\Scripts\python.exe -m pip install @req
if ($LASTEXITCODE -ne 0) { Write-Host "Installing the dependencies failed (see above)"; exit 1 }
Write-Host ""
Write-Host "Done. Double-click start.cmd. The first start downloads the speech model."
