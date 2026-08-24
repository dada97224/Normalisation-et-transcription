# Copie le plugin dans le dossier Workflow Integration de Resolve (Windows).
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Dest = Join-Path $env:PROGRAMDATA "Blackmagic Design\DaVinci Resolve\Support\Workflow Integration Plugins"
if (-not (Test-Path $Dest)) {
    New-Item -ItemType Directory -Path $Dest -Force | Out-Null
}
Copy-Item -Path (Join-Path $Root "RepereClips.py") -Destination $Dest -Force
Copy-Item -Path (Join-Path $Root "repere_lib") -Destination $Dest -Recurse -Force
Write-Host "Installé dans : $Dest"
Write-Host "Redémarrez DaVinci Resolve Studio, puis Workspace → Workflow Integrations → RepereClips."
