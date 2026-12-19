#requires -Version 7.0
param([switch]$TestsOnly, [switch]$Installer, [string]$CompilerPath = 'ISCC.exe')
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $framework = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319'
    $compiler = Join-Path $framework 'csc.exe'
    $wpf = Join-Path $framework 'WPF'
    $common = @('/nologo', '/target:exe', '/optimize+', '/codepage:65001', '/reference:System.Web.Extensions.dll')
    & $compiler @common /reference:System.Management.dll "/reference:$wpf/UIAutomationClient.dll" "/reference:$wpf/UIAutomationTypes.dll" "/reference:$wpf/WindowsBase.dll" /out:TerminalBridge.exe TerminalBridge.cs
    if ($LASTEXITCODE) { throw 'Terminal bridge build failed.' }
    & $compiler @common "/reference:$wpf/UIAutomationClient.dll" "/reference:$wpf/UIAutomationTypes.dll" "/reference:$wpf/WindowsBase.dll" /out:SelectionBridge.exe SelectionBridge.cs
    if ($LASTEXITCODE) { throw 'Selection bridge build failed.' }
    & $compiler @common '/out:browser\ReadSelection.exe' 'browser\ReadSelection.cs'
    if ($LASTEXITCODE) { throw 'Browser host build failed.' }
    if ($TestsOnly) { return }
    python -m PyInstaller --noconfirm --onefile --windowed --name Claude-reader --icon Claude-reader.ico --add-binary "SelectionBridge.exe:." --add-data "Claude-reader.ico:." --add-data "speech_sv.json:." --add-data "speech_en.json:." --collect-data edge_tts --version-file version.txt reader_widget.pyw
    if ($LASTEXITCODE) { throw 'Application build failed.' }
    Get-Item dist/Claude-reader.exe
    if ($Installer) {
        python -B installer/notices.py
        if ($LASTEXITCODE) { throw 'Could not collect third-party notices.' }
        # A folder build avoids extracting a Python runtime on every Claude response.
        python -m PyInstaller --noconfirm --onedir --console --name ReaderHook --icon Claude-reader.ico --add-data "speech_sv.json:." --add-data "speech_en.json:." --exclude-module edge_tts --exclude-module aiohttp hook_entry.py
        if ($LASTEXITCODE) { throw 'Stop hook build failed.' }
        & $CompilerPath /Q installer/reader.iss
        if ($LASTEXITCODE) { throw 'Setup build failed.' }
        Get-Item dist/Claude-Reader-Setup.exe
    }
} finally {
    Pop-Location
}
