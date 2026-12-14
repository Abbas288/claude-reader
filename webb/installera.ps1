$ErrorActionPreference='Stop'
$root=Join-Path $env:LOCALAPPDATA 'Claude-uppläsning\webb'
$extension=Join-Path $root 'tillagg'
New-Item -ItemType Directory -Force $extension | Out-Null
foreach($file in 'manifest.json','bakgrund.js','val.html','val.js','ikon-16.png','ikon-32.png','ikon-48.png','ikon-128.png'){
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "tillagg\$file") -Destination $extension -Force
}
$exe=Join-Path $root 'LasMarkering.exe'
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'LasMarkering.exe') -Destination $exe -Force
$hostfile=Join-Path $root 'native-host.json'
@{name='se.upplasning.markering'; description='Läs markering i uppläsningswidgeten'; path=$exe; type='stdio'; allowed_origins=@('chrome-extension://cldfoeaoejekkifijhkjjmceafligbdp/')} | ConvertTo-Json | Set-Content -LiteralPath $hostfile -Encoding utf8NoBOM
foreach($browser in 'Google\Chrome','Microsoft\Edge'){
    $key=[Microsoft.Win32.Registry]::CurrentUser.CreateSubKey("Software\$browser\NativeMessagingHosts\se.upplasning.markering")
    try {$key.SetValue('',$hostfile); if($key.GetValue('') -ne $hostfile){throw 'Registreringen misslyckades'}} finally {$key.Close()}
}
Write-Output $extension
