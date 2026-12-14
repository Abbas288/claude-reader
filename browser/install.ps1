$ErrorActionPreference='Stop'
# Retain the unpacked extension path already registered in existing browsers.
$legacy = Join-Path $env:LOCALAPPDATA 'Claude-uppläsning\webb'
$root = if (Test-Path -LiteralPath $legacy) { $legacy } else { Join-Path $env:LOCALAPPDATA 'Claude Reader\browser' }
$extension = if (Test-Path -LiteralPath "$root\tillagg") { "$root\tillagg" } else { "$root\extension" }
New-Item -ItemType Directory -Force $extension | Out-Null
foreach($file in 'manifest.json','background.js','options.html','options.js','icon-16.png','icon-32.png','icon-48.png','icon-128.png'){
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "extension\$file") -Destination $extension -Force
}
$exe=Join-Path $root 'ReadSelection.exe'
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'ReadSelection.exe') -Destination $exe -Force
$hostfile=Join-Path $root 'native-host.json'
@{name='se.upplasning.markering'; description='Read a selection with Claude Reader'; path=$exe; type='stdio'; allowed_origins=@('chrome-extension://cldfoeaoejekkifijhkjjmceafligbdp/')} | ConvertTo-Json | Set-Content -LiteralPath $hostfile -Encoding utf8NoBOM
foreach($browser in 'Google\Chrome','Microsoft\Edge'){
    $key=[Microsoft.Win32.Registry]::CurrentUser.CreateSubKey("Software\$browser\NativeMessagingHosts\se.upplasning.markering")
    try {$key.SetValue('',$hostfile); if($key.GetValue('') -ne $hostfile){throw 'Host registration failed'}} finally {$key.Close()}
}
Write-Output $extension
