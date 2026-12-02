<#
Создаёт на рабочем столе ярлыки AKB (интерфейс) и AKB Обучение (Streamlit).
Запуск из папки проекта:  powershell -ExecutionPolicy Bypass -File scripts\make_shortcut.ps1
#>
$root = Split-Path $PSScriptRoot -Parent
$desktop = [Environment]::GetFolderPath("Desktop")
$shell = New-Object -ComObject WScript.Shell
foreach ($item in @(@("AKB.lnk", "web.cmd"), @("AKB Обучение.lnk", "learn.cmd"))) {
    $target = Join-Path $root $item[1]
    if (-not (Test-Path $target)) { Write-Host "Нет файла $target, пропуск"; continue }
    $link = $shell.CreateShortcut((Join-Path $desktop $item[0]))
    $link.TargetPath = $target
    $link.WorkingDirectory = $root
    $link.WindowStyle = 7
    $link.Save()
    Write-Host "Ярлык: $(Join-Path $desktop $item[0])"
}
