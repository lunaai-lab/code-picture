# Install, upgrade or uninstall codepicture on Windows.
#   powershell -ExecutionPolicy Bypass -File install.ps1               install the latest release
#   powershell -ExecutionPolicy Bypass -File install.ps1 --upgrade     move to the latest release
#   powershell -ExecutionPolicy Bypass -File install.ps1 --uninstall   remove it
# Thin wrapper: finds Python 3.11+ and runs install.py (next to this file) with the same
# arguments. If scripts are blocked, run install.py directly:  py -3 install.py
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$script = Join-Path $here 'install.py'
if (-not (Test-Path -LiteralPath $script)) {
    [Console]::Error.WriteLine("install.ps1: install.py not found next to this script ($here)")
    exit 2
}
$candidates = @(@('py', '-3'), @('py', '-3.14'), @('py', '-3.13'), @('py', '-3.12'), @('py', '-3.11'), @('python3'), @('python'))
foreach ($c in $candidates) {
    $exe = $c[0]
    if (-not (Get-Command $exe -CommandType Application -ErrorAction SilentlyContinue)) { continue }
    $extra = @($c | Select-Object -Skip 1)
    & $exe @extra -c "import sys; sys.exit(sys.version_info < (3, 11))" 2>$null
    if ($LASTEXITCODE -eq 0) {
        & $exe @extra -I $script @args
        exit $LASTEXITCODE
    }
}
[Console]::Error.WriteLine('install.ps1: Python 3.11 or newer not found. Install it from https://www.python.org/downloads/')
exit 2
