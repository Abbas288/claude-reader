#requires -Version 7.0
# Smoke build uses a temporary profile, with no Windows registration, shortcuts or UI.
param([string]$CompilerPath='ISCC.exe', [switch]$WithIntegrations)
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot)
$homeBefore = $env:USERPROFILE
$localBefore = $env:LOCALAPPDATA
$pathBefore = $env:PATH
try {
    $name = if ($WithIntegrations) { 'ReadOnCue-Extras' } else { 'ReadOnCue-Test' }
    & $CompilerPath /Q /DSmokeTest "/F$name" installer/reader.iss
    if ($LASTEXITCODE) {throw 'Could not compile the test installer'}
    $profileDir = Join-Path (Resolve-Path build) ('Test Åsa ' + [guid]::NewGuid().ToString('N'))
    $env:USERPROFILE = $profileDir
    $env:LOCALAPPDATA = Join-Path $profileDir 'Local'
    $folder = if ($WithIntegrations) { 'Claude Reader' } else { 'Read on Cue' }
    $root = Join-Path $env:LOCALAPPDATA $folder
    $prefs = Join-Path $root 'state/reader_preferences.json'
    $oldPlayer = Join-Path $root 'app/Claude-reader.exe'
    New-Item -ItemType Directory -Path (Split-Path $prefs),(Split-Path $oldPlayer) | Out-Null
    Set-Content -LiteralPath $prefs -Value '{"compact":true}'
    Set-Content -LiteralPath $oldPlayer -Value 'synthetic previous player'
    $log = Join-Path $profileDir 'setup.log'
    $setup = (Resolve-Path "build/$name.exe").Path
    $options = @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',('/DIR="'+$root+'"'),('/LOG="'+$log+'"'))
    # Simulate the old uninstall DisplayIcon only for the upgrade case.
    if ($WithIntegrations) { $options += '/TASKS="claude,browser"', ('/PreviousIcon="'+$oldPlayer+'"') }
    $p = Start-Process -FilePath $setup -Wait -WindowStyle Hidden -PassThru -ArgumentList $options
    if ($p.ExitCode) {throw "Setup failed ($($p.ExitCode)). See $log"}
    if ((Test-Path $oldPlayer) -eq $WithIntegrations.IsPresent) {throw 'Unexpected legacy player cleanup'}
    if (!(Get-Content $prefs -Raw | ConvertFrom-Json).compact) {throw 'Setup lost previous preferences'}
    foreach ($file in 'app/ReadOnCue.exe','app/notices.txt','app/edge_tts-7.4.2.tar.gz',
            'piper-nst/piper/piper.exe','piper-nst/piper/espeak-ng-data/phondata','tools/ffmpeg.exe') {
        if (!(Test-Path -LiteralPath (Join-Path $root $file) -PathType Leaf)) {throw "Missing $file"}
    }
    foreach ($file in $setup, "$root/app/ReadOnCue.exe") {
        if ((Get-Item -LiteralPath $file).VersionInfo.ProductName.Trim() -cne 'Read on Cue') {
            throw "Unexpected product name in $file"
        }
    }
    foreach ($file in 'app/TerminalBridge.exe','app/hook/ReaderHook.exe','app/browser/native-host.json',
            'app/browser/extension/manifest.json','app/browser/ReadSelection.exe') {
        if ((Test-Path -LiteralPath (Join-Path $root $file) -PathType Leaf) -ne $WithIntegrations.IsPresent) {
            throw "Unexpected integration state for $file"
        }
    }
    $python = (Get-Command python.exe).Source
    $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
    $hook = Join-Path $root 'app/hook/ReaderHook.exe'
    $settings = Join-Path $profileDir '.claude/settings.json'
    if ((Test-Path $settings) -ne $WithIntegrations.IsPresent) {throw 'Incorrect Claude integration state'}
    if ($WithIntegrations) {
        $command = (Get-Content $settings -Raw | ConvertFrom-Json).hooks.Stop[0].hooks[0].command
        if ($command -ne ('"' + $hook.Replace('\','/') + '"')) {throw 'Missing Stop hook'}
        '{"last_assistant_message":"This is a test.","cwd":"C:/demo","session_id":"fixture"}' | & $hook
        $files = @(Get-ChildItem (Join-Path $profileDir 'Desktop/Read on Cue') -Filter '*.txt')
        if ($LASTEXITCODE -or $files.Count -ne 1 -or (Get-Content $files[0].FullName) -notmatch 'This is a test') {
            throw 'No synthetic response'
        }
        # Exercise removal on upgrade, then reconnect so uninstall has work to do.
        foreach ($tasks in ('/TASKS=""', '/TASKS="claude,browser"')) {
            $upgrade = @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',('/DIR="'+$root+'"'),$tasks)
            $again = Start-Process -FilePath $setup -Wait -WindowStyle Hidden -PassThru -ArgumentList $upgrade
            $enabled = $tasks.Contains('claude')
            $registered = (Get-Content $settings -Raw | ConvertFrom-Json).hooks.Stop
            if ($again.ExitCode -or [bool]$registered -ne $enabled -or
                (Test-Path "$root/app/TerminalBridge.exe") -ne $enabled) {
                throw "Failed to apply $tasks on upgrade"
            }
        }
    }
    & $python -B tests/smoke_speech.py $root
    if ($LASTEXITCODE) {throw 'Speech validation failed'}
    $uninstall = (Get-ChildItem -LiteralPath $root -Filter 'unins*.exe' | Select-Object -First 1).FullName
    $p = Start-Process -FilePath $uninstall -Wait -WindowStyle Hidden -PassThru -ArgumentList '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
    if ($p.ExitCode -or (Test-Path $hook) -or (Test-Path "$root/app/ReadOnCue.exe") -or
        (Test-Path "$root/tools/ffmpeg.exe") -or !(Test-Path $prefs) -or
        ($WithIntegrations -and !(Test-Path $files[0].FullName))) {
        throw 'Uninstall did not preserve the expected files'
    }
    if ($WithIntegrations -and (Get-Content $settings -Raw | ConvertFrom-Json).hooks) {
        throw 'Setup left a broken Stop hook behind'
    }
    Write-Output "Installation, local speech and uninstall passed. Integrations: $WithIntegrations. Log at $log"
} finally {
    $env:USERPROFILE = $homeBefore
    $env:LOCALAPPDATA = $localBefore
    $env:PATH = $pathBefore
    Pop-Location
}
