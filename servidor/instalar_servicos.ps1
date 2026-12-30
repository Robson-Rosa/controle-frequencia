# Instala o sistema e o Caddy como serviços do Windows (iniciam sozinhos com o servidor)
# e agenda o backup diário. Execute como ADMINISTRADOR, na pasta do projeto (C:\frequencia).
# Pré-requisito: NSSM (https://nssm.cc) e Caddy (https://caddyserver.com) baixados; ajuste os caminhos abaixo.
param(
    [string]$Projeto = "C:\frequencia",
    [string]$Nssm    = "C:\ferramentas\nssm.exe",
    [string]$Caddy   = "C:\ferramentas\caddy.exe",
    [string]$HoraBackup = "02:00"
)
$ErrorActionPreference = "Stop"
$python = Join-Path $Projeto ".venv\Scripts\python.exe"
New-Item -ItemType Directory -Force -Path (Join-Path $Projeto "logs") | Out-Null

# 1) Sistema (Waitress)
& $Nssm install FrequenciaSistema $python (Join-Path $Projeto "servidor\servir.py")
& $Nssm set FrequenciaSistema AppDirectory $Projeto
& $Nssm set FrequenciaSistema Start SERVICE_AUTO_START
& $Nssm set FrequenciaSistema AppStdout (Join-Path $Projeto "logs\servico.log")
& $Nssm set FrequenciaSistema AppStderr (Join-Path $Projeto "logs\servico.log")
& $Nssm set FrequenciaSistema AppRotateFiles 1
& $Nssm set FrequenciaSistema AppRotateBytes 5000000

# 2) Caddy (HTTPS)
& $Nssm install FrequenciaCaddy $Caddy "run --config $(Join-Path $Projeto 'servidor\Caddyfile')"
& $Nssm set FrequenciaCaddy AppDirectory $Projeto
& $Nssm set FrequenciaCaddy Start SERVICE_AUTO_START

# 3) Firewall: libera só a porta HTTPS, apenas para a rede local
New-NetFirewallRule -DisplayName "Frequencia HTTPS" -Direction Inbound -Protocol TCP -LocalPort 443 `
    -RemoteAddress LocalSubnet -Action Allow | Out-Null

# 4) Backup diário (e teste de restauração semanal, aos domingos)
$acaoBackup = New-ScheduledTaskAction -Execute $python -Argument "manage.py backup_banco" -WorkingDirectory $Projeto
Register-ScheduledTask -TaskName "Frequencia Backup Diario" -Action $acaoBackup `
    -Trigger (New-ScheduledTaskTrigger -Daily -At $HoraBackup) -User "SYSTEM" -RunLevel Highest -Force | Out-Null
$acaoTeste = New-ScheduledTaskAction -Execute $python -Argument "manage.py verificar_backup" -WorkingDirectory $Projeto
Register-ScheduledTask -TaskName "Frequencia Teste de Restauracao" -Action $acaoTeste `
    -Trigger (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At "03:00") -User "SYSTEM" -RunLevel Highest -Force | Out-Null

Start-Service FrequenciaSistema
Start-Service FrequenciaCaddy
Write-Host "Serviços instalados e iniciados. Confira com: Get-Service Frequencia*"
