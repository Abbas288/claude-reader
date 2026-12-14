#requires -Version 7.0
param([switch]$TestsOnly)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $framework = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319'
    $compiler = Join-Path $framework 'csc.exe'
    $wpf = Join-Path $framework 'WPF'
    $common = @('/nologo', '/target:exe', '/optimize+', '/codepage:65001', '/reference:System.Web.Extensions.dll')
    & $compiler @common /reference:System.Management.dll "/reference:$wpf/UIAutomationClient.dll" "/reference:$wpf/UIAutomationTypes.dll" "/reference:$wpf/WindowsBase.dll" /out:las_upp_terminal.exe las_upp_terminal.cs
    if ($LASTEXITCODE) { throw 'Terminal bridge build failed.' }
    & $compiler @common '/out:webb\LasMarkering.exe' 'webb\LasMarkering.cs'
    if ($LASTEXITCODE) { throw 'Browser host build failed.' }
    if ($TestsOnly) { return }
    python -m PyInstaller --noconfirm --onefile --windowed --name Claude-reader --icon Claude-upplasning.ico --add-data "Claude-upplasning.ico:." --collect-data edge_tts --version-file version.txt las_upp_gui.pyw
    if ($LASTEXITCODE) { throw 'Application build failed.' }
    Get-Item dist/Claude-reader.exe
} finally {
    Pop-Location
}
