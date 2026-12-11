# ============================================================
# VDD uninstall helper  (English only - avoids PowerShell 5.1 encoding issues)
# Modes:
#   scan  - list the system components that WOULD be removed (no elevation, no changes)
#   clean - remove scheduled tasks only (keep the driver installed)
#   full  - remove scheduled tasks + MttVDD driver package + virtual display device
#
# Notes:
#   - Program files are removed separately by the GUI (safe file-by-file list).
#   - Driver detection matches the INF file NAME / provider, never by oem number,
#     so other virtual-display software (e.g. UU remote GameViewer) is never touched.
#   - All output goes to -LogPath so the GUI can poll it.
# ============================================================

param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("scan", "clean", "full")]
    [string]$Mode,

    [string]$LogPath = ""
)

function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $pr = New-Object Security.Principal.WindowsPrincipal($id)
    return $pr.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

if (-not $LogPath) {
    $LogPath = Join-Path $env:TEMP "vdd_uninstall_result.txt"
}

# "scan" needs no admin; "clean"/"full" self-elevate via UAC.
if ($Mode -ne "scan" -and -not (Test-Admin)) {
    $argLine = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Mode $Mode -LogPath `"$LogPath`""
    try {
        Start-Process powershell.exe -Verb RunAs -ArgumentList $argLine -ErrorAction Stop | Out-Null
    } catch {
        # UAC declined - elevated instance will not run.
    }
    exit 0
}

function W([string]$m) {
    "$(Get-Date -Format HH:mm:ss) $m" | Out-File -FilePath $LogPath -Append -Encoding utf8
}

# Find driver packages that belong to MikeTheTech's Virtual Display Driver.
# We look for the invariant INF file name "MttVDD.inf" (or provider MikeTheTech)
# inside each pnputil block, then extract that block's oemNN.inf published name.
# This is language-independent and never matches another vendor's driver.
function Get-MttDrivers {
    $oems = @()
    try {
        $enum = pnputil /enum-drivers 2>&1 | Out-String
        $blocks = $enum -split '\r?\n\s*\r?\n'
        foreach ($b in $blocks) {
            $isMtt = ($b -match '(?i)MttVDD\.inf') -or ($b -match '(?i)MikeTheTech')
            if ($isMtt -and $b -match '(?i)oem\d+\.inf') {
                $oems += $Matches[0]
            }
        }
    } catch {
    }
    return @($oems | Select-Object -Unique)
}

function Task-Exists([string]$n) {
    # Use the PowerShell cmdlet (not schtasks.exe) so it works in restricted
    # environments and never spews native-command errors to the console.
    try {
        return [bool](Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue)
    } catch {
        return $false
    }
}

function Get-VddDevice {
    try {
        return Get-PnpDevice -InstanceId 'ROOT\DISPLAY\0001' -ErrorAction SilentlyContinue
    } catch {
        return $null
    }
}

# ---------------- scan ----------------
if ($Mode -eq "scan") {
    $found = @()
    if (Task-Exists "VDD_Enable")  { $found += "TASK:VDD_Enable" }
    if (Task-Exists "VDD_Disable") { $found += "TASK:VDD_Disable" }
    foreach ($o in (Get-MttDrivers)) { $found += "DRIVER:$o" }
    $dev = Get-VddDevice
    if ($dev) { $found += "DEVICE:ROOT\DISPLAY\0001:$($dev.Status)" }
    if ($found.Count -eq 0) { $found += "NONE" }
    $found | ForEach-Object { Write-Output $_ }
    exit 0
}

# ---------------- clean / full ----------------
"START" | Out-File -FilePath $LogPath -Encoding utf8

foreach ($t in @("VDD_Enable", "VDD_Disable")) {
    if (Task-Exists $t) {
        try {
            Unregister-ScheduledTask -TaskName $t -Confirm:$false -ErrorAction Stop
            W "TASK:$t:removed"
        } catch {
            W "TASK:$t:failed: $($_.Exception.Message)"
        }
    } else {
        W "TASK:$t:absent"
    }
}

if ($Mode -eq "full") {
    $oems = Get-MttDrivers
    if ($oems.Count -eq 0) {
        W "DRIVER:none:absent"
    } else {
        foreach ($o in $oems) {
            $r = pnputil /delete-driver $o /uninstall /force 2>&1 | Out-String
            if ($r -match '(?i)success|deleted|removed') {
                W "DRIVER:$o:removed"
            } else {
                W "DRIVER:$o:check: $($r.Trim())"
            }
        }
    }

    $dev = Get-VddDevice
    if ($dev) {
        try {
            Disable-PnpDevice -InstanceId 'ROOT\DISPLAY\0001' -Confirm:$false -ErrorAction SilentlyContinue
            Remove-PnpDevice -InstanceId 'ROOT\DISPLAY\0001' -Confirm:$false -ErrorAction Stop
            W "DEVICE:ROOT\DISPLAY\0001:removed"
        } catch {
            W "DEVICE:ROOT\DISPLAY\0001:failed: $($_.Exception.Message)"
        }
    } else {
        W "DEVICE:ROOT\DISPLAY\0001:absent"
    }
}

W "DONE:OK:mode=$Mode"
