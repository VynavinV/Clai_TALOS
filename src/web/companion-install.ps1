# Installs the Clai companion app for the current user. No admin rights needed.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$setup = Join-Path $env:TEMP 'Clai-Companion-Setup.exe'
Write-Host 'Downloading the companion app...'
Invoke-WebRequest -UseBasicParsing -Uri '{{RELEASE}}/{{WINDOWS}}' -OutFile $setup
Start-Process -Wait -FilePath $setup -ArgumentList '--server', '{{SERVER}}'
Remove-Item $setup
Write-Host 'Installed. Click Allow in the browser page that opens.'
