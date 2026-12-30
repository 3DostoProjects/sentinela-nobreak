<#
.SYNOPSIS
    Sentinela do Nobreak: modo manutenção no Windows
    Dostoiewsky Carvalho | DostoLab Tecnologia LTDA | https://dostolab.com.br
    Equivalente ao manutencao.sh da versão Linux.

.DESCRIPTION
    Ativa ou desativa o modo manutenção do nobreak.
    Usa os endpoints HTTP do daemon (serviço permanece ativo).

.PARAMETER Acao
    on  → ativa manutenção (status vira "manutencao", shutdown suspenso)
    off → desativa manutenção (retoma monitoramento normal)
    (sem parâmetro) → mostra status atual

.EXAMPLE
    .\manutencao.ps1
    .\manutencao.ps1 on
    .\manutencao.ps1 off
#>

param(
    [ValidateSet("on", "off", "")]
    [string]$Acao = ""
)

$HEALTH_URL = "http://localhost:9101/health"
$MANUT_ON   = "http://localhost:9101/manutencao/on"
$MANUT_OFF  = "http://localhost:9101/manutencao/off"

function Get-Status {
    try {
        $resp = Invoke-WebRequest -Uri $HEALTH_URL -UseBasicParsing -TimeoutSec 5
        return $resp.Content | ConvertFrom-Json
    } catch {
        return $null
    }
}

function Show-Status {
    Write-Host ""
    $s = Get-Status
    if ($null -eq $s) {
        Write-Host "○ Nobreak Monitor: PARADO (não responde na porta 9101)" -ForegroundColor Red
        Write-Host "  Verificar: Get-Service NobreakMonitor" -ForegroundColor Gray
    } else {
        $svc = Get-Service NobreakMonitor -ErrorAction SilentlyContinue
        $emoji = switch ($s.status) {
            "rede"       { "🟢" }
            "bateria"    { "🔴" }
            "manutencao" { "🟡" }
            "watchdog"   { "⚠️" }
            "erro_serial"{ "🔌" }
            default      { "❓" }
        }
        Write-Host "● Nobreak Monitor: ATIVO" -ForegroundColor Green
        Write-Host "  Status    : $emoji $($s.status.ToUpper())"
        Write-Host "  Timer     : $(if ($s.timer_ativo) { '⏱ SIM — shutdown agendado' } else { '✅ NÃO' })"
        Write-Host "  Soft Manut: $(if ($s.software_manut) { '🔧 ATIVA (via HTTP)' } else { 'desativada' })"
        Write-Host "  Última msg: $($s.ultima_msg)"
    }
    Write-Host ""
}

switch ($Acao) {
    "on" {
        Write-Host "→ Ativando modo manutenção..." -ForegroundColor Yellow
        try {
            $resp = Invoke-WebRequest -Method POST -Uri $MANUT_ON -UseBasicParsing -TimeoutSec 5
            $data = $resp.Content | ConvertFrom-Json
            if ($data.ok) {
                Write-Host "✓ Manutenção ativada. Status: $($data.status)" -ForegroundColor Green
                Write-Host "  Shutdown suspenso. Arduino ignorado até 'off'." -ForegroundColor Gray
                Write-Host "  Para desativar: .\manutencao.ps1 off" -ForegroundColor Gray
            }
        } catch {
            Write-Host "✗ Falha ao contatar o daemon: $_" -ForegroundColor Red
            Write-Host "  Serviço rodando? Get-Service NobreakMonitor" -ForegroundColor Gray
        }
    }
    "off" {
        Write-Host "→ Desativando modo manutenção..." -ForegroundColor Yellow
        try {
            $resp = Invoke-WebRequest -Method POST -Uri $MANUT_OFF -UseBasicParsing -TimeoutSec 5
            $data = $resp.Content | ConvertFrom-Json
            if ($data.ok) {
                Write-Host "✓ Manutenção desativada. Monitoramento retomado." -ForegroundColor Green
                Start-Sleep -Seconds 2
                Show-Status
            }
        } catch {
            Write-Host "✗ Falha ao contatar o daemon: $_" -ForegroundColor Red
        }
    }
    default {
        Show-Status
    }
}
