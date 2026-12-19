#requires -Version 7.0
# Run after build.ps1 -Installer. Only synthetic signatures can exercise the success
# path before the project has a signing certificate.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$verify = Join-Path $root 'installer/verify-signature.ps1'
$asset = 'ReadOnCue-Setup.exe'
$installer = Join-Path $root "dist/$asset"
$product = 'Read on Cue'
$config = [xml](Get-Content -Raw -LiteralPath (Join-Path $root 'installer/signpath.xml'))
$rule = $config.'artifact-configuration'.'zip-file'.'pe-file'
if ($rule.path -cne $asset -or $rule.'product-name' -cne $product -or
    $rule.'product-version' -cne '${version}') {
    throw 'Signing rule does not match the release artifact.'
}
$player = (Get-Item -LiteralPath (Join-Path $root 'dist/ReadOnCue.exe')).VersionInfo
$version = (Get-Item -LiteralPath $installer).VersionInfo.ProductVersion.Trim()
if ($player.ProductName -cne $product -or $player.OriginalFilename -cne 'ReadOnCue.exe' -or
    $player.ProductVersion -cne $version) {
    throw 'Player identity does not match the installer.'
}
$expected = (Get-FileHash -LiteralPath $installer).Hash.ToLowerInvariant() + "  $asset"

function Assert-ReaderRejection([string]$reason, [string]$checkVersion = $version) {
    $message = ''
    try {
        $null = & $verify -Path $installer -Version $checkVersion -Publisher 'Test Publisher'
    } catch { $message = $_.Exception.Message }
    if ($message -notlike "*$reason*") { throw "Expected $reason, got '$message'." }
}

# The real local build must fail before any publisher or timestamp checks.
Assert-ReaderRejection 'Authenticode'
& {
    $signer = [pscustomobject]@{Name='Test Publisher'}
    $signer | Add-Member -MemberType ScriptMethod -Name GetNameInfo -Value { $this.Name }
    $signature = [pscustomobject]@{
        Status='Valid'
        SignatureType='Authenticode'
        SignerCertificate=$signer
        TimeStamperCertificate=[object]::new()
    }
    function Get-AuthenticodeSignature([string]$LiteralPath) {
        if ($LiteralPath -ne $installer) {throw 'Wrong signature target'}
        return $signature
    }
    $line = & $verify -Path $installer -Version $version -Publisher 'Test Publisher'
    if ($line -cne $expected) { throw 'Wrong signed checksum' }
    Assert-ReaderRejection 'version' '0.0.0'
    $signature.Status = 'HashMismatch'
    Assert-ReaderRejection 'Authenticode'
    $signature.Status = 'Valid'
    $signature.SignatureType = 'Catalog'
    Assert-ReaderRejection 'Authenticode'
    $signature.SignatureType = 'Authenticode'
    $signer.Name = 'Another Publisher'
    Assert-ReaderRejection 'publisher'
    $signer.Name = 'Test Publisher'
    $signature.TimeStamperCertificate = $null
    Assert-ReaderRejection 'timestamp'
}
Write-Output 'Signing checks passed.'
