# Copia sicura di un file finale su Google Drive per desktop: una sola scrittura, verifica hash.
# Uso: safe_copy_to_drive.ps1 -Src <file locale> -Dst <percorso in G:> [-Force]
# Senza -Force non sovrascrive un file esistente modificato da meno di 15 minuti (upload forse in corso).
param([Parameter(Mandatory)][string]$Src, [Parameter(Mandatory)][string]$Dst, [switch]$Force)
$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $Src)) { throw "Manca $Src" }
if ((Test-Path -LiteralPath $Dst) -and -not $Force) {
  $age = (Get-Date) - (Get-Item -LiteralPath $Dst).LastWriteTime
  if ($age.TotalMinutes -lt 15) { throw "$Dst riscritto $([int]$age.TotalMinutes) min fa: upload forse in corso. Usa un nome nuovo o aspetta (-Force per forzare)." }
}
$stage = Join-Path $env:TEMP ("drive_stage_" + [guid]::NewGuid().ToString('N') + [IO.Path]::GetExtension($Src))
Copy-Item -LiteralPath $Src -Destination $stage
$h = (Get-FileHash -LiteralPath $stage -Algorithm SHA256).Hash
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Dst) | Out-Null
Copy-Item -LiteralPath $stage -Destination $Dst -Force
if ((Get-FileHash -LiteralPath $Dst -Algorithm SHA256).Hash -eq $h) { Remove-Item -LiteralPath $stage; "OK $Dst" }
else { Write-Error "Copia diversa dall'originale: $Dst. Originale conservato in $stage" }
