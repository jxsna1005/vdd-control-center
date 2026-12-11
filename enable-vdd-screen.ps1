# ============================================================
# Enable (turn ON) the VDD virtual display device
# Right-click -> "Run with PowerShell" (self-elevates via UAC)
# Driver and config are preserved; only the device node is enabled.
# ============================================================

$dev = "ROOT\DISPLAY\0001"

# --- Self-elevate (same path that worked for disable) ---
$id = [Security.Principal.WindowsIdentity]::GetCurrent()
$p  = New-Object Security.Principal.WindowsPrincipal($id)
if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "Requesting administrator rights (UAC)..."
    Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    exit
}

Write-Host "=== Enabling VDD virtual display device (admin) ==="
$s = Get-PnpDevice -InstanceId $dev -ErrorAction SilentlyContinue
if (-not $s) { Write-Host "Device $dev not found. Is VDD installed?"; Read-Host "Press Enter to exit"; exit 1 }
Write-Host "Before: Status=$($s.Status) Problem=$($s.Problem)"

try {
    Enable-PnpDevice -InstanceId $dev -Confirm:$false -ErrorAction Stop
    Write-Host "Enable command: OK"
} catch {
    Write-Host "Enable command FAILED: $($_.Exception.Message)"
}
Start-Sleep -Seconds 4

Write-Host ""
Write-Host "=== After ==="
$s2 = Get-PnpDevice -InstanceId $dev -ErrorAction SilentlyContinue
Write-Host "Device: Status=$($s2.Status) Problem=$($s2.Problem)"

Write-Host ""
Write-Host "=== Named pipe (driver alive?) ==="
$pipe = Get-ChildItem "\\.\pipe\" -ErrorAction SilentlyContinue | Where-Object { $_.Name -match 'MTT' }
if ($pipe) { Write-Host "  Pipe present: $($pipe.Name)" } else { Write-Host "  Pipe NOT present - driver may still be starting" }

Write-Host ""
Write-Host "=== Active monitors ==="
Get-CimInstance -Namespace root\wmi -ClassName WmiMonitorBasicDisplayParams -ErrorAction SilentlyContinue | ForEach-Object {
    Write-Host ("  [{0}] Active={1}" -f (($_.InstanceName -split '\\')[1]), $_.Active)
}
Write-Host ""
Write-Host "If device shows Status=OK above, the enable succeeded."
Write-Host "The wake command (SETDISPLAYCOUNT 1) is sent separately."
Read-Host "Press Enter to close"
