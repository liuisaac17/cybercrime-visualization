# Shared setup used by start.ps1 and update.ps1 (Windows PowerShell 5.1 and PowerShell 7).
# Finds a usable Python, installs packages once, and returns how to run the app:
#   1. a virtual environment in backend\.venv (preferred), or
#   2. if a virtual environment can't be created on this machine, packages installed
#      into backend\.pydeps and run with the system Python (no venv needed).
# Everything is logged to backend\setup.log.

$ErrorActionPreference = "Continue"   # pip/python write normal output to stderr; exit codes are checked instead
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Backend = Join-Path $Root "backend"
$Venv = Join-Path $Backend ".venv"
$PyDeps = Join-Path $Backend ".pydeps"
$PyPathFile = Join-Path $Backend ".python-path.txt"
$Log = Join-Path $Backend "setup.log"
$Req = Join-Path $Backend "requirements.txt"

function Write-Log([string]$msg, [string]$color = "") {
    if ($color) { Write-Host $msg -ForegroundColor $color } else { Write-Host $msg }
    Add-Content -LiteralPath $Log -Value $msg -ErrorAction SilentlyContinue
}

# Run a program, show + log its output, return its exit code.
function Invoke-Logged([string]$exe, [string[]]$argList) {
    Add-Content -LiteralPath $Log -Value ("> " + $exe + " " + ($argList -join " ")) -ErrorAction SilentlyContinue
    $out = & $exe @argList 2>&1 | ForEach-Object { "$_" }
    $code = $LASTEXITCODE
    foreach ($line in $out) { Write-Host "    $line" }
    if ($out) { Add-Content -LiteralPath $Log -Value $out -ErrorAction SilentlyContinue }
    Add-Content -LiteralPath $Log -Value ("  exit code: " + $code) -ErrorAction SilentlyContinue
    return $code
}

function Get-VenvPython {
    foreach ($p in @("Scripts\python.exe", "bin\python.exe", "bin/python")) {
        $full = Join-Path $Venv $p
        if (Test-Path -LiteralPath $full) { return $full }
    }
    return $null
}

function Test-AppImports([string]$exe, [hashtable]$envVars) {
    $saved = $env:PYTHONPATH
    if ($envVars -and $envVars.ContainsKey("PYTHONPATH")) { $env:PYTHONPATH = $envVars["PYTHONPATH"] }
    & $exe -c "import fastapi, uvicorn, sqlalchemy, httpx" 2>$null | Out-Null
    $ok = ($LASTEXITCODE -eq 0)
    $env:PYTHONPATH = $saved
    return $ok
}

# Returns @{ Exe = <python path>; Pre = @(<args>) } for a Python 3.10+, or $null.
# Prefers well-supported versions (3.12, 3.13, 3.11, ...) so binary packages have wheels.
function Find-SystemPython {
    $cands = @(
        @("py", "-3.12"), @("py", "-3.13"), @("py", "-3.11"), @("py", "-3.14"), @("py", "-3.10"),
        @("py", "-3"), @("python"), @("python3")
    )
    $check = "import sys; print(sys.version_info >= (3,10)); print(sys.executable); print(sys.version.split()[0]); print(sys.platform)"
    foreach ($c in $cands) {
        $cand = $c[0]; $candArgs = @($c | Select-Object -Skip 1)
        $cmd = Get-Command $cand -ErrorAction SilentlyContinue
        if (-not $cmd) { continue }
        try { $lines = @(& $cand @candArgs -c $check 2>$null) } catch { continue }
        if ($LASTEXITCODE -ne 0 -or $lines.Count -lt 4) { continue }
        Add-Content -LiteralPath $Log -Value ("found: " + $cand + " " + ($candArgs -join " ") + " -> " + ($lines -join " | ")) -ErrorAction SilentlyContinue
        if ("$($lines[0])".Trim() -ne "True") { continue }
        if ("$($lines[3])".Trim() -in @("msys", "cygwin")) { continue }   # MSYS2/Cygwin Pythons make broken venvs here
        return @{ Exe = "$($lines[1])".Trim(); Pre = @(); Version = "$($lines[2])".Trim(); Label = ($cand + " " + ($candArgs -join " ")).Trim() }
    }
    return $null
}

function Show-SetupHelp {
    Write-Log ""
    Write-Log "Setup could not finish. Things that commonly cause this on Windows:" "Red"
    Write-Log "  - The folder is still inside the .zip. Right-click the zip > Extract All, then run start.bat from the extracted folder."
    Write-Log "  - Windows Security 'Controlled folder access' or OneDrive is blocking writes in Documents/Desktop."
    Write-Log "    Move the folder somewhere simple like C:\cybercrime-dashboard and try again."
    Write-Log "  - No internet connection (packages are downloaded on the first run only)."
    Write-Log "  - Python came from Anaconda/MSYS2. Install Python 3.12 from https://www.python.org/downloads/ and try again."
    Write-Log ""
    Write-Log "Full details are saved in: $Log" "Yellow"
}

# Main entry. -NoSetup: only look for an existing install (used by update.ps1).
function Resolve-Runtime([switch]$NoSetup) {
    # 1) existing virtual environment
    $vpy = Get-VenvPython
    if ($vpy -and (Test-AppImports $vpy $null)) { return @{ Exe = $vpy; Env = @{} } }

    # 2) existing no-venv install
    if ((Test-Path -LiteralPath $PyPathFile) -and (Test-Path -LiteralPath $PyDeps)) {
        $sp = (Get-Content -LiteralPath $PyPathFile -TotalCount 1).Trim()
        $envVars = @{ PYTHONPATH = $PyDeps }
        if ($sp -and (Test-Path -LiteralPath $sp) -and (Test-AppImports $sp $envVars)) { return @{ Exe = $sp; Env = $envVars } }
    }
    if ($NoSetup) { return $null }

    # 3) first-time setup
    Set-Content -LiteralPath $Log -Value ("setup started " + (Get-Date -Format s) + " in " + $Root) -ErrorAction SilentlyContinue
    if (-not (Test-Path -LiteralPath $Req)) {
        Write-Log "Can't find backend\requirements.txt. Extract the whole zip first (right-click > Extract All), then run start.bat from the extracted folder." "Red"
        return $null
    }
    $sys = Find-SystemPython
    if (-not $sys) {
        Write-Log "Python 3.10 or newer was not found." "Red"
        Write-Log "Install Python 3.12 from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run start.bat again."
        return $null
    }
    Write-Log ("Using Python " + $sys.Version + " at " + $sys.Exe)

    # 3a) try a virtual environment
    if (Test-Path -LiteralPath $Venv) { Remove-Item -LiteralPath $Venv -Recurse -Force -ErrorAction SilentlyContinue }
    Write-Log "Creating virtual environment..."
    [void](Invoke-Logged $sys.Exe @("-m", "venv", $Venv))
    $vpy = Get-VenvPython
    if ($vpy) {
        $pipOk = ((Invoke-Logged $vpy @("-m", "pip", "--version")) -eq 0)
        if (-not $pipOk) { [void](Invoke-Logged $vpy @("-m", "ensurepip", "--upgrade")); $pipOk = ((Invoke-Logged $vpy @("-m", "pip", "--version")) -eq 0) }
        if ($pipOk) {
            Write-Log "Installing packages (first run only, about 1 minute)..."
            $code = Invoke-Logged $vpy @("-m", "pip", "install", "--disable-pip-version-check", "--quiet", "-r", $Req)
            if ($code -eq 0 -and (Test-AppImports $vpy $null)) { Write-Log "Setup complete." "Green"; return @{ Exe = $vpy; Env = @{} } }
            Write-Log "Package install into the virtual environment failed; trying without a virtual environment..." "Yellow"
        } else {
            Write-Log "The virtual environment has no working pip; trying without a virtual environment..." "Yellow"
        }
    } else {
        Write-Log "Could not create a virtual environment (output above); trying without one..." "Yellow"
    }
    Remove-Item -LiteralPath $Venv -Recurse -Force -ErrorAction SilentlyContinue

    # 3b) fallback: install packages into backend\.pydeps and use the system Python
    $pipOk = ((Invoke-Logged $sys.Exe @("-m", "pip", "--version")) -eq 0)
    if (-not $pipOk) { [void](Invoke-Logged $sys.Exe @("-m", "ensurepip", "--user")); $pipOk = ((Invoke-Logged $sys.Exe @("-m", "pip", "--version")) -eq 0) }
    if (-not $pipOk) { Write-Log "This Python has no pip." "Red"; Show-SetupHelp; return $null }
    if (Test-Path -LiteralPath $PyDeps) { Remove-Item -LiteralPath $PyDeps -Recurse -Force -ErrorAction SilentlyContinue }
    Write-Log "Installing packages into backend\.pydeps (first run only)..."
    $code = Invoke-Logged $sys.Exe @("-m", "pip", "install", "--disable-pip-version-check", "--quiet", "--target", $PyDeps, "-r", $Req)
    $envVars = @{ PYTHONPATH = $PyDeps }
    if ($code -eq 0 -and (Test-AppImports $sys.Exe $envVars)) {
        Set-Content -LiteralPath $PyPathFile -Value $sys.Exe
        Write-Log "Setup complete (running without a virtual environment)." "Green"
        return @{ Exe = $sys.Exe; Env = $envVars }
    }
    Show-SetupHelp
    return $null
}

# First free TCP port from 8000 upward (in case 8000 is already taken).
function Get-FreePort([int]$start = 8000) {
    for ($p = $start; $p -lt $start + 20; $p++) {
        try {
            $l = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, $p)
            $l.Start(); $l.Stop(); return $p
        } catch {}
    }
    return $start
}
