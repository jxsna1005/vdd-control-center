# ============================================================
# Disable (turn off) the VDD virtual display screen
# Right-click -> "Run with PowerShell" (self-elevates via UAC)
# Driver stays installed; you can re-enable anytime.
# ============================================================

$dev = "ROOT\DISPLAY\0001"

# --- Self-elevate ---
$id = [Security.Principal.WindowsIdentity]::GetCurrent()
$p  = New-Object Security.Principal.WindowsPrincipal($id)
if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "Requesting administrator rights (UAC)..."
    Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    exit
}

Write-Host "=== Disabling VDD virtual display ==="
$s = Get-PnpDevice -InstanceId $dev -ErrorAction SilentlyContinue
if (-not $s) { Write-Host "Device $dev not found. Is VDD installed?"; Read-Host "Enter to exit"; exit 1 }
Write-Host "Before: Status=$($s.Status) Problem=$($s.Problem)"

try {
    Disable-PnpDevice -InstanceId $dev -Confirm:$false -ErrorAction Stop
    Write-Host "Disable command: OK"
} catch {
    Write-Host "Disable command FAILED: $($_.Exception.Message)"
}
Start-Sleep -Seconds 3

Write-Host ""
Write-Host "=== After ==="
$s2 = Get-PnpDevice -InstanceId $dev -ErrorAction SilentlyContinue
Write-Host "Device: Status=$($s2.Status) Problem=$($s2.Problem)"

Write-Host ""
Write-Host "=== Active monitors ==="
Get-CimInstance -Namespace root\wmi -ClassName WmiMonitorBasicDisplayParams -ErrorAction SilentlyContinue | ForEach-Object {
    Write-Host "  [$($_.InstanceName)] Active=$($_.Active)"
}
Write-Host ""
Write-Host "If MTT1337 shows Active=False or disappeared, the virtual screen is OFF."
Write-Host "To turn it back ON later: Device Manager -> right-click the disabled"
Write-Host "'Virtual Display Driver' -> Enable device."
Read-Host "Press Enter to close"
