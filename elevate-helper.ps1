# ============================================================
# 提权包装器：用 Start-Process -Verb RunAs 启动 vdd_admin.ps1
# 由 GUI 调用（普通权限），本脚本只负责发起提权，不等待结果。
# 用法：powershell -File elevate-helper.ps1 -Action disable -LogPath "..."
# ============================================================
param(
    [Parameter(Mandatory=$true)]
    [ValidateSet("enable","disable","install")]
    [string]$Action,

    [string]$LogPath = "",
    [string]$InfPath = ""
)

$helper = Join-Path $PSScriptRoot "vdd_admin.ps1"
if (-not (Test-Path $helper)) {
    Write-Error "helper not found: $helper"
    exit 1
}

$argLine = '-NoProfile -ExecutionPolicy Bypass -File "{0}" -Action {1} -LogPath "{2}"' -f $helper, $Action, $LogPath
if ($InfPath) {
    $argLine += ' -InfPath "{0}"' -f $InfPath
}

try {
    # -Verb RunAs 会弹 UAC（普通桌面，已改设置）；不等待提权进程结束
    Start-Process powershell.exe -Verb RunAs -ArgumentList $argLine -ErrorAction Stop
    Write-Output "ELEVATE_REQUESTED"
    exit 0
} catch {
    Write-Output ("ELEVATE_DENIED: " + $_.Exception.Message)
    exit 2
}
