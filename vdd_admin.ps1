# ============================================================
# VDD admin helper - elevated operations for the GUI
# Actions: enable | disable | install
# Result is written to -LogPath so the GUI can poll it.
# Self-elevates via UAC when not running as admin.
# ============================================================

param(
    [Parameter(Mandatory=$true)]
    [ValidateSet("enable","disable","install")]
    [string]$Action,

    [string]$InfPath = "",
    [string]$LogPath = ""
)

function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $pr = New-Object Security.Principal.WindowsPrincipal($id)
    return $pr.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

if (-not $LogPath) {
    $LogPath = Join-Path $env:TEMP "vdd_admin_result.txt"
}

# --- Self elevate (do NOT write log here; elevated instance will) ---
if (-not (Test-Admin)) {
    $argLine = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Action $Action -LogPath `"$LogPath`""
    if ($InfPath) { $argLine += " -InfPath `"$InfPath`"" }
    try {
        Start-Process powershell.exe -Verb RunAs -ArgumentList $argLine -ErrorAction Stop
    } catch {
        # If UAC was declined, nothing else can be done from here.
    }
    exit 0
}

# --- From here we are admin ---
function W([string]$m) {
    $line = "$(Get-Date -Format HH:mm:ss) $m"
    $line | Out-File -FilePath $LogPath -Append -Encoding utf8
}

"START" | Out-File -FilePath $LogPath -Encoding utf8

$DEV = "ROOT\DISPLAY\0001"

switch ($Action) {
    "enable" {
        try {
            Enable-PnpDevice -InstanceId $DEV -Confirm:$false -ErrorAction Stop
            W "DONE:OK: device enabled"
        } catch {
            W "DONE:FAIL: $($_.Exception.Message)"
        }
    }
    "disable" {
        try {
            Disable-PnpDevice -InstanceId $DEV -Confirm:$false -ErrorAction Stop
            W "DONE:OK: device disabled"
        } catch {
            W "DONE:FAIL: $($_.Exception.Message)"
        }
    }
    "install" {
        if (-not $InfPath -or -not (Test-Path $InfPath)) {
            W "DONE:FAIL: INF file not found: $InfPath"
            break
        }
        $addOk = $false
        try {
            $r = pnputil /add-driver "$InfPath" /install 2>&1 | Out-String
            W "pnputil: $($r.Trim())"
            # pnputil 失败时通常在输出里含 "failed" 或 "error"；成功会含 "successfully"/"added"
            if ($r -match '(?i)successfully|added') { $addOk = $true }
            elseif ($r -match '(?i)failed|error') { $addOk = $false }
            elseif ($LASTEXITCODE -eq 0) { $addOk = $true }
        } catch {
            W "pnputil error: $($_.Exception.Message)"
        }
        if (-not $addOk) {
            W "DONE:FAIL: pnputil add-driver did not report success (see line above)"
            break
        }
        $help = pnputil /? 2>&1 | Out-String
        if ($help -match '/add-device') {
            try {
                $r2 = pnputil /add-device "$InfPath" 2>&1 | Out-String
                W "add-device: $($r2.Trim())"
            } catch {
                W "add-device error: $($_.Exception.Message)"
            }
        } else {
            W "add-device: SKIPPED (this Windows pnputil has no /add-device)"
        }
        W "DONE:OK: driver added to store"
    }
}
