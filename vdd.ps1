# ============================================================
# VDD virtual display controller - no VDDControl needed
# Usage (in PowerShell):
#   .\vdd.ps1 status   - show current screen state
#   .\vdd.ps1 on       - wake the virtual screen (no admin needed)
#   .\vdd.ps1 off      - disable the virtual screen (needs admin / UAC)
# The driver and config are always preserved.
# ============================================================

param(
    [Parameter(Position=0)][ValidateSet("status","on","off")][string]$Action = "status"
)

$PIPE   = "MTTVirtualDisplayPipe"
$DEV    = "ROOT\DISPLAY\0001"

function Write-Pipe([string]$msg) {
    try {
        $client = [System.IO.Pipes.NamedPipeClientStream]::new(".", $PIPE, [System.IO.Pipes.PipeDirection]::InOut)
        $client.Connect(3000)
        $bytes = [Text.Encoding]::Unicode.GetBytes($msg)
        $client.Write($bytes, 0, $bytes.Length)
        $client.Flush()
        $client.Close()
        return $true
    } catch {
        Write-Host "  Pipe error: $($_.Exception.Message)"
        return $false
    }
}

function Show-Status {
    Write-Host "=== VDD virtual display status ==="
    $d = Get-PnpDevice -InstanceId $DEV -ErrorAction SilentlyContinue
    if ($d) {
        Write-Host "  Device   : $($d.Status) / $($d.Problem)  ($($d.FriendlyName))"
    } else {
        Write-Host "  Device   : NOT FOUND (is the driver installed?)"
    }
    Write-Host "  Monitors :"
    Get-CimInstance -Namespace root\wmi -ClassName WmiMonitorBasicDisplayParams -ErrorAction SilentlyContinue | ForEach-Object {
        $name = ($_.InstanceName -split '\\')[1]
        Write-Host ("    [{0}] Active={1}" -f $name, $_.Active)
    }
    Write-Host "  Config count : $((Select-String -Path 'C:\VirtualDisplayDriver\vdd_settings.xml' -Pattern '<count>(\d+)</count>' | ForEach-Object { $_.Matches[0].Groups[1].Value }))"
}

switch ($Action) {
    "status" { Show-Status }

    "on" {
        Write-Host "=== Waking VDD virtual screen ==="
        $d = Get-PnpDevice -InstanceId $DEV -ErrorAction SilentlyContinue
        if ($d -and $d.Status -ne 'OK') {
            Write-Host "  Device is disabled - re-enabling requires admin. Run: .\vdd.ps1 off -AdminHint (or enable in Device Manager)"
        }
        if (Write-Pipe "SETDISPLAYCOUNT 1") {
            Write-Host "  Sent SETDISPLAYCOUNT 1 -> driver will create the monitor."
        }
        Start-Sleep -Seconds 3
        Show-Status
    }

    "off" {
        # Self-elevate for device disable
        $id = [Security.Principal.WindowsIdentity]::GetCurrent()
        $pr = New-Object Security.Principal.WindowsPrincipal($id)
        if (-not $pr.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
            Write-Host "Requesting admin rights (needed to disable the device)..."
            Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Action off"
            exit
        }
        Write-Host "=== Turning OFF VDD virtual screen (admin) ==="
        try {
            Disable-PnpDevice -InstanceId $DEV -Confirm:$false -ErrorAction Stop
            Write-Host "  Device disabled."
        } catch {
            Write-Host "  Disable failed: $($_.Exception.Message)"
        }
        Start-Sleep -Seconds 3
        Show-Status
        Write-Host "  To wake it again: .\vdd.ps1 on  (may need to re-enable device first)"
    }
}
