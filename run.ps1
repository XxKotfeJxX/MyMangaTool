$ErrorActionPreference = "Stop"

$python = "D:\Student\Qt\Scripts\python.exe"
$env:PYTHONPATH = Join-Path $PSScriptRoot "src"

& $python -m my_manga_tool
