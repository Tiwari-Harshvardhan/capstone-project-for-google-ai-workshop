<#
set_env.ps1

Secure helper to set API keys locally without pasting them into chat.
Prompts for keys with masked input and writes a local `.env` file (added to .gitignore).

Usage:
  .\set_env.ps1

This will prompt for each key. Leave blank to skip a key.
Do NOT paste keys into chat — run this locally to keep them private.
#>

Set-StrictMode -Version Latest

function SecureToPlain([System.Security.SecureString] $s) {
    if (-not $s) { return '' }
    $bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)
    try { [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr) }
    finally { [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
}

Write-Host "This will create or overwrite a local .env file in the current directory." -ForegroundColor Yellow
$confirm = Read-Host -Prompt "Continue and write .env in this folder? (y/N)"
if ($confirm -eq $null -or $confirm.Trim().ToLower() -ne 'y') {
    Write-Host "Aborted. No changes made." -ForegroundColor Cyan
    exit 0
}

$g = Read-Host -AsSecureString -Prompt "Enter GOOGLE_API_KEY (leave blank to skip)"
$o = Read-Host -AsSecureString -Prompt "Enter OPENFDA_API_KEY (leave blank to skip)"
$f = Read-Host -AsSecureString -Prompt "Enter FDC_API_KEY (leave blank to skip)"

$gplain = SecureToPlain $g
$oplain = SecureToPlain $o
$fplain = SecureToPlain $f

$lines = @()
if ($gplain -and $gplain.Trim() -ne '') { $lines += "GOOGLE_API_KEY=$gplain" }
if ($oplain -and $oplain.Trim() -ne '') { $lines += "OPENFDA_API_KEY=$oplain" }
if ($fplain -and $fplain.Trim() -ne '') { $lines += "FDC_API_KEY=$fplain" }

if ($lines.Count -eq 0) {
    Write-Host "No keys entered. .env will not be created." -ForegroundColor Yellow
    exit 0
}

$envPath = Join-Path (Get-Location) '.env'
$lines | Out-File -FilePath $envPath -Encoding utf8 -Force
Write-Host ".env written to $envPath. Keep this file private and do not commit it to git." -ForegroundColor Green
