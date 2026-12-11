# ============================================================
# 让 UAC 弹窗显示在普通桌面（便于 UU 远程等远程软件看到并确认）
# 用法：右键本文件 -> "使用 PowerShell 运行"（会自动请求管理员）
# 可逆：如需恢复默认，把 PromptOnSecureDesktop 改回 1 即可
# ============================================================

$id = [Security.Principal.WindowsIdentity]::GetCurrent()
$p  = New-Object Security.Principal.WindowsPrincipal($id)
if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "Requesting administrator rights (UAC)..."
    Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    exit
}

$key = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System'
$old = (Get-ItemProperty $key).PromptOnSecureDesktop
Write-Host "Current PromptOnSecureDesktop = $old"

Set-ItemProperty -Path $key -Name PromptOnSecureDesktop -Value 0 -Type DWord
$new = (Get-ItemProperty $key).PromptOnSecureDesktop
Write-Host "New      PromptOnSecureDesktop = $new"
Write-Host ""

if ($new -eq 0) {
    Write-Host "SUCCESS: UAC will now show on the normal desktop."
    Write-Host "It becomes visible to UU remote / other remote tools immediately."
    Write-Host "No reboot needed."
} else {
    Write-Host "FAILED: value was not changed. Please run as administrator."
}
Write-Host ""
Read-Host "Press Enter to close"
