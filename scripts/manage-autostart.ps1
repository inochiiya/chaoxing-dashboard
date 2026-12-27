param(
    [ValidateSet("menu", "status", "enable", "pause")]
    [string]$Action = "menu",
    [string]$StartupDirectory = [Environment]::GetFolderPath("Startup")
)

$ErrorActionPreference = "Stop"
$projectRoot = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
$target = Join-Path $PSHOME "powershell.exe"
$arguments = '-NoProfile -WindowStyle Hidden -Command "& ''.\start.bat'' --autostart-run"'
$sha = [Security.Cryptography.SHA256]::Create()
try {
    $rootBytes = [Text.Encoding]::UTF8.GetBytes($projectRoot.ToUpperInvariant())
    $installId = [BitConverter]::ToString($sha.ComputeHash($rootBytes)).Replace("-", "").Substring(0, 16)
}
finally {
    $sha.Dispose()
}
$description = "Chaoxing Dashboard autostart ($installId)"

function Get-DashboardShortcutState {
    $entry = Get-Item -LiteralPath $shortcutPath -Force -ErrorAction SilentlyContinue
    if (!$entry) { return "paused" }
    if ($entry.PSIsContainer -or ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        return "conflict"
    }
    try {
        $shortcut = $shell.CreateShortcut($entry.FullName)
        if ($shortcut.TargetPath -ieq $target -and
            $shortcut.Arguments -ceq $arguments -and
            $shortcut.WorkingDirectory -ieq $projectRoot -and
            $shortcut.Description -ceq $description) {
            return "enabled"
        }
    }
    catch {
        return "conflict"
    }
    return "conflict"
}

try {
    if (!$StartupDirectory -or !(Test-Path -LiteralPath $StartupDirectory -PathType Container)) {
        throw "The current user's Windows Startup folder is unavailable."
    }
    $shortcutPath = Join-Path $StartupDirectory "Chaoxing Dashboard ($installId).lnk"
    $shell = New-Object -ComObject WScript.Shell
    if ($Action -eq "menu") {
        $status = Get-DashboardShortcutState
        if ($status -eq "conflict") {
            throw "A shortcut exists but does not belong to this installation. It was left unchanged."
        }
        Write-Host "Autostart is $status for this installation."
        Write-Host "[1] Enable autostart"
        Write-Host "[2] Pause autostart"
        Write-Host "[Q] Cancel"
        $selection = Read-Host "Select an option"
        switch ($selection) {
            "1" { $Action = "enable" }
            "2" { $Action = "pause" }
            "Q" { exit 0 }
            default { throw "Invalid option." }
        }
    }

    $status = Get-DashboardShortcutState
    if ($status -eq "conflict") {
        throw "A shortcut exists but does not belong to this installation. It was left unchanged."
    }
    if ($Action -eq "enable" -and $status -eq "paused") {
        $temporaryShortcut = Join-Path ([IO.Path]::GetTempPath()) ("chaoxing-" + [guid]::NewGuid().ToString() + ".lnk")
        try {
            $shortcut = $shell.CreateShortcut($temporaryShortcut)
            $shortcut.TargetPath = $target
            $shortcut.Arguments = $arguments
            $shortcut.WorkingDirectory = $projectRoot
            $shortcut.Description = $description
            $shortcut.WindowStyle = 7
            $shortcut.Save()
            # File.Move refuses to overwrite a shortcut that appeared after the check.
            [IO.File]::Move($temporaryShortcut, $shortcutPath)
        }
        finally {
            if (Test-Path -LiteralPath $temporaryShortcut -PathType Leaf) {
                Remove-Item -LiteralPath $temporaryShortcut
            }
        }
        $status = "enabled"
    }
    if ($Action -eq "pause" -and $status -eq "enabled") {
        if ((Get-DashboardShortcutState) -ne "enabled") {
            throw "The shortcut changed before removal. It was left unchanged."
        }
        Remove-Item -LiteralPath $shortcutPath
        $status = "paused"
    }
    Write-Host "Autostart is $status for this installation."
    exit 0
}
catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
