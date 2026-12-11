# ============================================================
# VDD virtual display controller - interactive menu
# Driver + config always preserved. Fully bypasses VDDControl.
# ============================================================

param([string]$Action = "menu")

$PIPE = "MTTVirtualDisplayPipe"
$DEV  = "ROOT\DISPLAY\0001"
$XML  = "C:\VirtualDisplayDriver\vdd_settings.xml"

function Write-Pipe([string]$msg) {
    try {
        $c = [System.IO.Pipes.NamedPipeClientStream]::new(".", $PIPE, [System.IO.Pipes.PipeDirection]::InOut)
        $c.Connect(3000)
        $b = [Text.Encoding]::Unicode.GetBytes($msg)
        $c.Write($b, 0, $b.Length); $c.Flush(); $c.Close()
        return $true
    } catch { Write-Host "  Pipe error: $($_.Exception.Message)"; return $false }
}

function Show-Status {
    $d = Get-PnpDevice -InstanceId $DEV -ErrorAction SilentlyContinue
    Write-Host "  Device   : $($d.Status) / $($d.Problem)"
    Get-CimInstance -Namespace root\wmi -ClassName WmiMonitorBasicDisplayParams -ErrorAction SilentlyContinue | ForEach-Object {
        $n = ($_.InstanceName -split '\\')[1]
        Write-Host ("    [{0}] Active={1}" -f $n, $_.Active)
    }
    $c = (Select-String -Path $XML -Pattern '<count>(\d+)</count>' | ForEach-Object { $_.Matches[0].Groups[1].Value })
    Write-Host "  Count    : $c"
}

function Enable-Device {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $pr = New-Object Security.Principal.WindowsPrincipal($id)
    if (-not $pr.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        Write-Host "  Needs admin - relaunching with UAC..."
        Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Action enable"
        exit
    }
    try { Enable-PnpDevice -InstanceId $DEV -Confirm:$false -ErrorAction Stop; Write-Host "  Device enabled." }
    catch { Write-Host "  Enable failed: $($_.Exception.Message)" }
}

function Disable-Device {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $pr = New-Object Security.Principal.WindowsPrincipal($id)
    if (-not $pr.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        Write-Host "  Needs admin - relaunching with UAC..."
        Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Action disable"
        exit
    }
    try { Disable-PnpDevice -InstanceId $DEV -Confirm:$false -ErrorAction Stop; Write-Host "  Device disabled." }
    catch { Write-Host "  Disable failed: $($_.Exception.Message)" }
}

if ($Action -eq "enable")  { Enable-Device; Start-Sleep 2; Show-Status; Read-Host "Enter to close"; exit }
if ($Action -eq "disable") { Disable-Device; Start-Sleep 2; Show-Status; Read-Host "Enter to close"; exit }

while ($true) {
    Write-Host ""
    Write-Host "========== VDD virtual display control =========="
    Write-Host "  Current status:"
    Show-Status
    Write-Host "------------------------------------------------"
    Write-Host "  [1] Wake screen   (SETDISPLAYCOUNT 1, no admin)"
    Write-Host "  [2] Turn off      (disable device, needs admin)"
    Write-Host "  [3] Enable device (needs admin)"
    Write-Host "  [4] Refresh status"
    Write-Host "  [0] Exit"
    Write-Host "------------------------------------------------"
    $c = Read-Host "  Choose"
    switch ($c) {
        "1" { if (Write-Pipe "SETDISPLAYCOUNT 1") { Write-Host "  Wake command sent." }; Start-Sleep 3 }
        "2" { Disable-Device; Start-Sleep 2 }
        "3" { Enable-Device;  Start-Sleep 2 }
        "4" { }
        "0" { exit }
        default { Write-Host "  Invalid choice." }
    }
}
