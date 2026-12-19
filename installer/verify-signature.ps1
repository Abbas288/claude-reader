#requires -Version 7.0
param(
    [Parameter(Mandatory)][string]$Path,
    [Parameter(Mandatory)][string]$Version,
    [Parameter(Mandatory)][string]$Publisher
)
$ErrorActionPreference = 'Stop'
$file = Get-Item -LiteralPath $Path
if ($file.Name -cne 'Claude-Reader-Setup.exe' -or
    $file.VersionInfo.ProductName.Trim() -cne 'Claude Reader' -or
    $file.VersionInfo.ProductVersion.Trim() -cne $Version) {
    throw 'Unexpected installer name, product or version.'
}

$signature = Get-AuthenticodeSignature -LiteralPath $file.FullName
if ($signature.Status -ne 'Valid' -or $signature.SignatureType -ne 'Authenticode') {
    throw "Invalid Authenticode signature ($($signature.Status))."
}
$subject = $signature.SignerCertificate.GetNameInfo('SimpleName', $false)
if ($subject -cne $Publisher) { throw "Unexpected publisher '$subject'." }
if (!$signature.TimeStamperCertificate) { throw 'Missing signature timestamp.' }

$hash = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
"$hash  $($file.Name)"
