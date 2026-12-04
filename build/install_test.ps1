# 在自己電腦試裝 MSIX 測試版：安裝測試憑證（需要系統管理員權限），再安裝程式。
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
  Start-Process powershell -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
  exit
}
$cer = Join-Path $here "cert\test_cert.cer"
$pkg = Get-ChildItem (Join-Path $here "msix") -Filter "*_test.msix" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not (Test-Path $cer) -or -not $pkg) {
  Write-Host "找不到測試憑證或測試版 MSIX，請先執行 build.bat。"
  Read-Host "按 Enter 結束"
  exit 1
}
Import-Certificate -FilePath $cer -CertStoreLocation "Cert:\LocalMachine\TrustedPeople" | Out-Null
Write-Host "已安裝測試憑證。"
try {
  Add-AppxPackage -Path $pkg.FullName -ForceUpdateFromAnyVersion
  Write-Host "✔ 已安裝 $($pkg.Name)，可以從開始選單打開「Story Video Maker」。" -ForegroundColor Green
} catch {
  Write-Host "安裝失敗：$($_.Exception.Message)" -ForegroundColor Red
}
Read-Host "按 Enter 結束"
