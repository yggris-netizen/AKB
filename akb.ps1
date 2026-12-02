# Единая точка входа: .\akb.ps1 <команда> [аргументы]
# Примеры: .\akb.ps1 status | .\akb.ps1 ingest --dry-run | .\akb.ps1 ask "вопрос"
$root = $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host "Не найдено виртуальное окружение: $py" -ForegroundColor Red
    exit 2
}
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
& $py -m akb @args
exit $LASTEXITCODE