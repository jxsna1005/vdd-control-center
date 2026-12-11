# ============================================================
# VDD uninstall helper  (English only - avoids PowerShell 5.1 encoding issues)
#
# Modes:
#   scan - list system components that are installed (no elevation, no changes)
#   run  - remove ONLY the components selected by the Do* switches
#
# Switches (run mode): 1 = remove, 0 = leave alone
#   -DoTasks   scheduled tasks VDD_Enable / VDD_Disable
#   -DoDevice  virtual display device ROOT\DISPLAY\0001
#   -DoDriver  MikeTheTech MttVdd driver package
#   Program files are always removed by the GUI itself (safe file-by-file list).
#
# Progress is written line-by-line to -LogPath so the GUI can show it live:
#   RUN|<text>                     started
#   STEP|<id>|<state>|<detail>     one operation finished (state = OK|SKIP|FAIL)
#   DONE|OK|<text>                 all finished
#   DONE|FAIL|<text>               something failed
#
# Driver detection matches INF file NAME / provider, never a hardcoded oem number,
# so other software (e.g. UU remote GameViewer) is never touched.
# ============================================================

param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("scan", "run")]
    [string]$Mode,

    [string]$LogPath = "",
    [string]$DoTasks = "1",
    [string]$DoDevice = "1",
    [string]$DoDriver = "1"
)

function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $pr = New-Object Security.Principal.WindowsPrincipal($id)
    return $pr.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

if (-not $LogPath) {
    $LogPath = Join-Path $env:TEMP "vdd_uninstall_result.txt"
}

# "run" self-elevates via UAC; "scan" needs no admin.
if ($Mode -eq "run" -and -not (Test-Admin)) {
    $argLine = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Mode run -LogPath `"$LogPath`" -DoTasks $DoTasks -DoDevice $DoDevice -DoDriver $DoDriver"
    try {
        Start-Process powershell.exe -Verb RunAs -ArgumentList $argLine -ErrorAction Stop | Out-Null
    } catch {
        # UAC declined - elevated instance will not run; GUI will time out and report.
    }
    exit 0
}

# Append one structured line (UTF-8) so the GUI can follow progress live.
function L([string]$line) {
    try {
        $line | Out-File -FilePath $LogPath -Append -Encoding utf8
    } catch {
    }
}

function Get-MttDrivers {
    $oems = @()
    try {
        $enum = pnputil /enum-drivers 2>&1 | Out-String
        $blocks = $enum -split '\r?\n\s*\r?\n'
        foreach ($b in $blocks) {
            $isMtt = ($b -match '(?i)MttVdd\.inf') -or ($b -match '(?i)MikeTheTech')
            if ($isMtt -and $b -match '(?i)oem\d+\.inf') {
                $oems += $Matches[0]
            }
        }
    } catch {
    }
    return @($oems | Select-Object -Unique)
}

function Task-Exists([string]$n) {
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

# ---------------- run ----------------
try { Remove-Item -LiteralPath $LogPath -Force -ErrorAction SilentlyContinue } catch {}
L "RUN|Uninstall started (elevated)"

$failed = 0

# 1) scheduled tasks
if ($DoTasks -eq "1") {
    foreach ($t in @("VDD_Enable", "VDD_Disable")) {
        if (-not (Task-Exists $t)) {
            L "STEP|task|SKIP|$t (not found)"
            continue
        }
        try {
            Disable-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue | Out-Null
            Unregister-ScheduledTask -TaskName $t -Confirm:$false -ErrorAction Stop
            L "STEP|task|OK|$t"
        } catch {
            $failed++
            L "STEP|task|FAIL|$t ($($_.Exception.Message))"
        }
    }
}

# 2) virtual display device
if ($DoDevice -eq "1") {
    $dev = Get-VddDevice
    if (-not $dev) {
        L "STEP|device|SKIP|ROOT\DISPLAY\0001 (not found)"
    } else {
        try {
            Disable-PnpDevice -InstanceId 'ROOT\DISPLAY\0001' -Confirm:$false -ErrorAction SilentlyContinue | Out-Null
            Start-Sleep -Milliseconds 400
            Remove-PnpDevice -InstanceId 'ROOT\DISPLAY\0001' -Confirm:$false -ErrorAction Stop
            L "STEP|device|OK|ROOT\DISPLAY\0001"
        } catch {
            $failed++
            L "STEP|device|FAIL|ROOT\DISPLAY\0001 ($($_.Exception.Message))"
        }
    }
}

# 2b) leftover scripts in C:\VirtualDisplayDriver
if ($DoDevice -eq "1") {
    try {
        $vddDir = "C:\VirtualDisplayDriver"
        if (Test-Path -LiteralPath $vddDir) {
            $leftovers = Get-ChildItem -LiteralPath $vddDir -File -ErrorAction SilentlyContinue |
                Where-Object { $_.Name -match '(?i)\.(ps1|bat|inf|cat|sys)$' }
            foreach ($f in $leftovers) {
                try {
                    Remove-Item -LiteralPath $f.FullName -Force -ErrorAction Stop
                    L "STEP|vddfile|OK|$([System.IO.Path]::GetFileName($f.FullName))"
                } catch {
                    L "STEP|vddfile|SKIP|$([System.IO.Path]::GetFileName($f.FullName)) (in use)"
                }
            }
        }
    } catch {
    }
}

# 3) MttVdd driver package
if ($DoDriver -eq "1") {
    $oems = Get-MttDrivers
    if ($oems.Count -eq 0) {
        L "STEP|driver|SKIP|MttVdd driver (not found)"
    } else {
        foreach ($o in $oems) {
            try {
                pnputil /delete-driver $o /uninstall /force 2>&1 | Out-Null
                if ($LASTEXITCODE -eq 0) {
                    L "STEP|driver|OK|$o"
                } else {
                    pnputil /delete-driver $o /force 2>&1 | Out-Null
                    if ($LASTEXITCODE -eq 0) {
                        L "STEP|driver|OK|$o (from store)"
                    } else {
                        $failed++
                        L "STEP|driver|FAIL|$o"
                    }
                }
            } catch {
                $failed++
                L "STEP|driver|FAIL|$o ($($_.Exception.Message))"
            }
        }
    }
}

if ($failed -eq 0) {
    L "DONE|OK|System components removed"
} else {
    L "DONE|FAIL|$failed item(s) could not be removed"
}
