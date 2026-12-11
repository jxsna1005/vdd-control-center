# ============================================================
# 一次性配置：创建 VDD_Enable / VDD_Disable 计划任务（最高权限）
# 之后 GUI 用 schtasks /run 触发，开关虚拟屏不再弹 UAC。
# 用法：右键本文件 -> "使用 PowerShell 运行"（会弹一次 UAC，点“是”）
# 卸载：以管理员运行 "schtasks /delete /tn VDD_Enable /f" 和 VDD_Disable
# ============================================================

$id = [Security.Principal.WindowsIdentity]::GetCurrent()
$p  = New-Object Security.Principal.WindowsPrincipal($id)
if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "Requesting administrator rights (UAC)..."
    Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    exit
}

$batDisable = Join-Path $PSScriptRoot "vdd-task-disable.bat"
$batEnable  = Join-Path $PSScriptRoot "vdd-task-enable.bat"

foreach ($pair in @(@("VDD_Disable", $batDisable), @("VDD_Enable", $batEnable))) {
    $name = $pair[0]
    $bat  = $pair[1]
    if (-not (Test-Path $bat)) { Write-Host "MISSING: $bat"; continue }
    try {
        $action = New-ScheduledTaskAction -Execute $bat
        $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
        Register-ScheduledTask -TaskName $name -Action $action -Settings $settings -RunLevel Highest -Force | Out-Null
        Write-Host "OK: $name created"
    } catch {
        Write-Host "FAIL: $name - $($_.Exception.Message)"
    }
}

Write-Host ""
Write-Host "Done. You can now toggle the virtual screen from the GUI without UAC."
Write-Host ""
Read-Host "Press Enter to close"
