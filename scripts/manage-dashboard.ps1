param(
    [Parameter(Mandatory)]
    [ValidateSet("console", "background", "stop", "status")]
    [string]$Action
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$appPath = Join-Path $projectRoot "app.py"
$appArgument = [regex]::Escape($appPath)
$appCommand = '(?:^|\s)(?:"' + $appArgument + '"|' + $appArgument + ')\s*$'

function Get-DashboardProcess {
    Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" |
        Where-Object { $_.CommandLine -match $appCommand }
}

try {
    $instances = @(Get-DashboardProcess)
    if ($Action -eq "stop" -and $instances.Count) {
        foreach ($instance in $instances) {
            $process = Get-Process -Id $instance.ProcessId -ErrorAction SilentlyContinue
            if ($process -and [Math]::Abs(($process.StartTime - $instance.CreationDate).TotalSeconds) -lt 1) {
                Stop-Process -InputObject $process
                if (!$process.WaitForExit(5000)) { throw "Dashboard did not stop." }
                Write-Host "Dashboard stopped (PID $($instance.ProcessId))."
            }
        }
        exit 0
    }

    if ($instances.Count) {
        Write-Host "This dashboard is already running (PID $($instances.ProcessId -join ', '))."
        exit 0
    }

    $pythonArguments = @()
    if ($env:PYTHON_ARGS) { $pythonArguments += $env:PYTHON_ARGS }
    $python = & $env:PYTHON_EXE @pythonArguments -c "import sys; print(sys.executable)"
    if ($LASTEXITCODE -ne 0 -or !$python) { throw "Cannot resolve Python executable." }
    $port = & $python -c "from backend.settings import load_settings; print(load_settings()['port'])"
    if ($LASTEXITCODE -ne 0) { throw "Cannot read dashboard settings." }

    $probe = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, [int]$port)
    try {
        $probe.ExclusiveAddressUse = $true
        $probe.Start()
    }
    catch {
        if ($Action -eq "stop") {
            throw "Port $port is occupied or unavailable, but no process was verified for this directory. If started with an older launcher, stop it from its original console or launcher."
        }
        throw "Port $port is occupied or unavailable. Check the process using it or change the configured port."
    }
    finally {
        $probe.Stop()
    }

    if ($Action -in "status", "stop") {
        Write-Host "Dashboard is stopped. Port $port is available."
        exit 0
    }

    $dependencyCheck = @'
try:
    import flask, requests, bs4
except ImportError:
    raise SystemExit(1)
'@
    & $python -c $dependencyCheck
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Installing dependencies from requirements.txt..."
        & $python -m pip install -r requirements.txt
        if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }
    }

    if ($Action -eq "console") {
        Write-Host "Starting Chaoxing Dashboard. Press Ctrl+C to stop."
        & $python $appPath
        exit $LASTEXITCODE
    }

    $server = Start-Process -FilePath $python -ArgumentList ('"' + $appPath + '"') -WindowStyle Hidden -PassThru
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        if ($server.HasExited) {
            throw "Dashboard exited with code $($server.ExitCode). Check logs or start with the console visible."
        }
        $listener = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $port -State Listen -ErrorAction SilentlyContinue
        $listeningPids = @($listener | ForEach-Object OwningProcess)
        $started = if ($listeningPids.Count) {
            Get-DashboardProcess | Where-Object {
                $_.ProcessId -in $listeningPids -and
                    ($_.ProcessId -eq $server.Id -or $_.ParentProcessId -eq $server.Id)
            }
        }
        if ($started) {
            Write-Host "Dashboard running in background at http://127.0.0.1:$port/ (PID $($started.ProcessId))."
            exit 0
        }
        Start-Sleep -Milliseconds 200
    }
    throw "Could not confirm startup. Use --status or check logs."
}
catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
