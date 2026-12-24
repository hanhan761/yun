# Keep the caller's project and argv. No Profile hook or global PATH changes.
$entry = Join-Path $HOME '.codex\skills\yun\scripts\yun.py'
$runtime = Join-Path (Split-Path -Parent $entry) 'Initialize-NativeCommands.ps1'
$oldEncoding = [Console]::OutputEncoding
$code = 2
try {
    $ErrorActionPreference = 'Stop'
    & $runtime
    $python = (Get-Command python.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
    & $python -X utf8 -B $entry @args
    $code = $LASTEXITCODE
} finally {
    [Console]::OutputEncoding = $oldEncoding
}
exit $code
