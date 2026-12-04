# 把 build\dist\StoryVideoMaker 包成 MSIX。由 build.bat 呼叫。
# 產生兩個檔案（在 build\msix）：
#   StoryVideoMaker_<版本>_x64_store.msix  ：上傳到 Partner Center 用（不簽章，微軟審核後會幫你簽）
#   StoryVideoMaker_<版本>_x64_test.msix   ：自己電腦試裝用（用測試憑證簽章）
param([switch]$NoTest)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $here

# 找 Windows SDK 的 makeappx.exe / signtool.exe
$kits = @("${env:ProgramFiles(x86)}\Windows Kits\10\bin", "$env:ProgramFiles\Windows Kits\10\bin")
$makeappx = $null; $signtool = $null
foreach ($k in $kits) {
  if (Test-Path $k) {
    $m = Get-ChildItem $k -Recurse -Filter makeappx.exe -ErrorAction SilentlyContinue | Where-Object { $_.FullName -match '\\x64\\' } | Sort-Object FullName -Descending | Select-Object -First 1
    $s = Get-ChildItem $k -Recurse -Filter signtool.exe -ErrorAction SilentlyContinue | Where-Object { $_.FullName -match '\\x64\\' } | Sort-Object FullName -Descending | Select-Object -First 1
    if ($m -and -not $makeappx) { $makeappx = $m.FullName }
    if ($s -and -not $signtool) { $signtool = $s.FullName }
  }
}
if (-not $makeappx) {
  Write-Host ""
  Write-Host "找不到 makeappx.exe（Windows SDK）。" -ForegroundColor Yellow
  Write-Host "請安裝 Windows SDK：在命令提示字元執行"
  Write-Host "  winget install -e --id Microsoft.WindowsSDK.10.0.26100"
  Write-Host "裝好後重新執行 build.bat。"
  exit 2
}

$id = Get-Content "$here\store_identity.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$dist = Join-Path $here "dist\StoryVideoMaker"
if (-not (Test-Path "$dist\StoryVideoMaker.exe")) { Write-Host "找不到 $dist\StoryVideoMaker.exe，請先完成 PyInstaller 打包。"; exit 1 }

$out = Join-Path $here "msix"
$layout = Join-Path $out "layout"
if (Test-Path $layout) { Remove-Item $layout -Recurse -Force }
New-Item -ItemType Directory -Force -Path "$layout\StoryVideoMaker" | Out-Null
Copy-Item "$dist\*" "$layout\StoryVideoMaker" -Recurse -Force

# 圖示
& "$root\.venv\Scripts\python.exe" "$here\make_assets.py" "$layout\Assets"
if ($LASTEXITCODE -ne 0) { throw "產生圖示失敗" }

# 套件說明檔
$xml = Get-Content "$here\msix_template\AppxManifest.xml" -Raw -Encoding UTF8
$xml = $xml.Replace("{IDENTITY_NAME}", $id.identity_name).Replace("{PUBLISHER}", $id.publisher)
$xml = $xml.Replace("{PUBLISHER_DISPLAY_NAME}", $id.publisher_display_name).Replace("{DISPLAY_NAME}", $id.display_name)
$xml = $xml.Replace("{VERSION}", $id.version)
[System.IO.File]::WriteAllText("$layout\AppxManifest.xml", $xml, (New-Object System.Text.UTF8Encoding($false)))

$v = $id.version
$store = Join-Path $out "StoryVideoMaker_${v}_x64_store.msix"
$test = Join-Path $out "StoryVideoMaker_${v}_x64_test.msix"
Remove-Item $store, $test -ErrorAction SilentlyContinue
& $makeappx pack /d $layout /p $store /o
if ($LASTEXITCODE -ne 0) { throw "makeappx 打包失敗" }
Write-Host "✔ 上傳用：$store" -ForegroundColor Green

if ($NoTest) { exit 0 }
if (-not $signtool) { Write-Host "找不到 signtool.exe，略過測試版簽章。"; exit 0 }

# 測試憑證（只用在自己電腦試裝；Subject 要跟 publisher 一樣）
$certDir = Join-Path $here "cert"
New-Item -ItemType Directory -Force -Path $certDir | Out-Null
$pfx = Join-Path $certDir "test_cert.pfx"
$cer = Join-Path $certDir "test_cert.cer"
$pw = ConvertTo-SecureString -String "svm-test" -Force -AsPlainText
if (-not (Test-Path $pfx)) {
  $c = New-SelfSignedCertificate -Type Custom -Subject $id.publisher -KeyUsage DigitalSignature `
       -FriendlyName "Story Video Maker test" -CertStoreLocation "Cert:\CurrentUser\My" `
       -TextExtension @("2.5.29.37={text}1.3.6.1.5.5.7.3.3", "2.5.29.19={text}")
  Export-PfxCertificate -Cert $c -FilePath $pfx -Password $pw | Out-Null
  Export-Certificate -Cert $c -FilePath $cer | Out-Null
}
Copy-Item $store $test
& $signtool sign /fd SHA256 /a /f $pfx /p "svm-test" $test
if ($LASTEXITCODE -ne 0) { throw "signtool 簽章失敗" }
Write-Host "✔ 試裝用：$test" -ForegroundColor Green
Write-Host "  第一次試裝前，請右鍵「install_test.ps1」→「用 PowerShell 執行」（會要求系統管理員權限，安裝測試憑證並裝好程式）。"
