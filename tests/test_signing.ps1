#requires -Version 7.0
# Run after build.ps1 -Installer. Only synthetic signatures can exercise the success
# path before the project has a signing certificate.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$verify = Join-Path $root 'installer/verify-signature.ps1'
$installer = Join-Path $root 'dist/Claude-Reader-Setup.exe'
$version = (Get-Item -LiteralPath $installer).VersionInfo.ProductVersion.Trim()
$expected = (Get-FileHash -LiteralPath $installer).Hash.ToLowerInvariant() + '  Claude-Reader-Setup.exe'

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
