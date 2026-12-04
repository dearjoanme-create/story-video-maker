# 建立「Story Video Maker」捷徑（桌面＋程式資料夾），帶自訂圖示
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\pythonw.exe"
$app = Join-Path $root "engine\app.py"
$ico = Join-Path $root "app.ico"
$sh = New-Object -ComObject WScript.Shell
$targets = @((Join-Path ([Environment]::GetFolderPath("Desktop")) "Story Video Maker.lnk"),
             (Join-Path $root "Story Video Maker.lnk"))
foreach ($t in $targets) {
  $s = $sh.CreateShortcut($t)
  $s.TargetPath = $py
  $s.Arguments = "-X utf8 `"$app`""
  $s.WorkingDirectory = $root
  $s.IconLocation = "$ico,0"
  $s.Description = "Story Video Maker"
  $s.Save()
}
Write-Host "Shortcut created on Desktop: Story Video Maker"
