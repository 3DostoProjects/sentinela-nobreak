#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Sentinela do Nobreak: instalação no Windows 11
    Dostoiewsky Carvalho | DostoLab Tecnologia LTDA | https://dostolab.com.br
    Executa UMA ÚNICA VEZ como Administrador.

.DESCRIPTION
    Instala e configura todo o ambiente do zero:
    Python, pyserial, Node.js, Node-RED, NSSM,
    serviços Windows para o monitor e o Node-RED.

.NOTES
    Tempo estimado: 5–15 min (dependendo da velocidade da internet)
    Depois, importe node-red/fluxo.json no editor do Node-RED.
#>

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# ─── Configurações ────────────────────────────────────────────────────────────
$BASE_DIR   = "C:\SentinelaNobreak"
$NOBREAK_DIR    = "$BASE_DIR\nobreak"
$LOGS_DIR       = "$BASE_DIR\logs"
$TOOLS_DIR      = "$BASE_DIR\tools"
$NSSM_DIR       = "$TOOLS_DIR\nssm"
$NSSM_EXE       = "$NSSM_DIR\nssm.exe"
$SCRIPT_DIR     = Split-Path -Parent $MyInvocation.MyCommand.Path
$HEALTH_PORT    = 9101
$NR_PORT        = 1880

# ─── Funções auxiliares ───────────────────────────────────────────────────────
function Write-Step($n, $msg) {
    Write-Host "`n[$n] $msg" -ForegroundColor Cyan
}

function Write-OK($msg) {
    Write-Host "    ✓ $msg" -ForegroundColor Green
}

function Write-Warn($msg) {
    Write-Host "    ⚠ $msg" -ForegroundColor Yellow
}

function Test-Command($cmd) {
    return [bool](Get-Command $cmd -ErrorAction SilentlyContinue)
}

# ─── Início ───────────────────────────────────────────────────────────────────
Write-Host @"
╔══════════════════════════════════════════════════════╗
║    Sentinela do Nobreak: instalação no Windows 11    ║
╚══════════════════════════════════════════════════════╝
"@ -ForegroundColor Magenta

# Sem o nobreak.env, o monitor subiria com a porta serial errada
if (-not (Test-Path (Join-Path $SCRIPT_DIR "nobreak.env"))) {
    Write-Warn "Copie nobreak.env.example para nobreak.env, ajuste a porta COM e rode de novo."
    exit 1
}

# ─── [1] Estrutura de diretórios ──────────────────────────────────────────────
Write-Step "1/9" "Criando estrutura de diretórios..."
@($BASE_DIR, $NOBREAK_DIR, $LOGS_DIR, $TOOLS_DIR, $NSSM_DIR) | ForEach-Object {
    New-Item -ItemType Directory -Path $_ -Force | Out-Null
}
Write-OK "Diretórios criados em C:\SentinelaNobreak\"

# ─── [2] Python ───────────────────────────────────────────────────────────────
Write-Step "2/9" "Verificando/instalando Python..."
if (Test-Command "python") {
    $pyver = python --version 2>&1
    Write-OK "Python já instalado: $pyver"
} else {
    Write-Host "    Instalando Python 3.12 via winget..." -ForegroundColor Gray
    winget install --id Python.Python.3.12 --silent --accept-source-agreements --accept-package-agreements
    # Atualiza PATH da sessão atual
    $env:PATH = [System.Environment]::GetEnvironmentVariable("PATH", "Machine") + ";" +
                [System.Environment]::GetEnvironmentVariable("PATH", "User")
    if (Test-Command "python") {
        Write-OK "Python instalado com sucesso."
    } else {
        Write-Host "    Python não encontrado no PATH. Tentando localizar..." -ForegroundColor Yellow
        $pyPath = Get-ChildItem "C:\Users\$env:USERNAME\AppData\Local\Programs\Python" -Filter "python.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($pyPath) {
            $env:PATH += ";$($pyPath.DirectoryName)"
            Write-OK "Python localizado em: $($pyPath.DirectoryName)"
        } else {
            Write-Host "    ERRO: Python não pôde ser instalado automaticamente." -ForegroundColor Red
            Write-Host "    Instale manualmente em: https://www.python.org/downloads/" -ForegroundColor Red
            Write-Host "    Marque 'Add Python to PATH' durante a instalação." -ForegroundColor Red
            exit 1
        }
    }
}

# ─── [3] pyserial ─────────────────────────────────────────────────────────────
Write-Step "3/9" "Instalando pyserial..."
python -m pip install pyserial --quiet
Write-OK "pyserial instalado."

# ─── [4] Node.js ──────────────────────────────────────────────────────────────
Write-Step "4/9" "Verificando/instalando Node.js..."
if (Test-Command "node") {
    $nodever = node --version
    Write-OK "Node.js já instalado: $nodever"
} else {
    Write-Host "    Instalando Node.js LTS via winget..." -ForegroundColor Gray
    winget install --id OpenJS.NodeJS.LTS --silent --accept-source-agreements --accept-package-agreements
    $env:PATH = [System.Environment]::GetEnvironmentVariable("PATH", "Machine") + ";" +
                [System.Environment]::GetEnvironmentVariable("PATH", "User")
    if (Test-Command "node") {
        Write-OK "Node.js instalado com sucesso."
    } else {
        Write-Host "    ERRO: Node.js não encontrado. Instale em: https://nodejs.org/" -ForegroundColor Red
        exit 1
    }
}

# ─── [5] Node-RED ─────────────────────────────────────────────────────────────
Write-Step "5/9" "Verificando/instalando Node-RED..."
if (Test-Command "node-red") {
    Write-OK "Node-RED já instalado."
} else {
    Write-Host "    Instalando Node-RED globalmente via npm..." -ForegroundColor Gray
    npm install -g --node-options=--max_old_space_size=512 node-red 2>&1 | Out-Null
    $env:PATH = [System.Environment]::GetEnvironmentVariable("PATH", "Machine") + ";" +
                [System.Environment]::GetEnvironmentVariable("PATH", "User")
    if (Test-Command "node-red") {
        Write-OK "Node-RED instalado com sucesso."
    } else {
        Write-Host "    ERRO: Node-RED não encontrado após instalação." -ForegroundColor Red
        exit 1
    }
}

# Localiza o executável do node-red para o NSSM
$nrExe = (Get-Command "node-red" -ErrorAction SilentlyContinue).Source
if (-not $nrExe) {
    # Fallback: busca em AppData
    $nrExe = Get-ChildItem "$env:APPDATA\npm\node-red.cmd" -ErrorAction SilentlyContinue |
             Select-Object -First 1 -ExpandProperty FullName
}

# ─── [6] NSSM ─────────────────────────────────────────────────────────────────
Write-Step "6/9" "Baixando NSSM (gerenciador de serviços Windows)..."
if (Test-Path $NSSM_EXE) {
    Write-OK "NSSM já presente em $NSSM_EXE"
} else {
    try {
        $nssmZip = "$env:TEMP\nssm.zip"
        Write-Host "    Baixando nssm-2.24..." -ForegroundColor Gray
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri "https://nssm.cc/release/nssm-2.24.zip" -OutFile $nssmZip -UseBasicParsing
        Expand-Archive -Path $nssmZip -DestinationPath "$env:TEMP\nssm_extracted" -Force
        # NSSM vem com pastas win32/win64 — usa win64
        $nssmBin = Get-ChildItem "$env:TEMP\nssm_extracted" -Filter "nssm.exe" -Recurse |
                   Where-Object { $_.FullName -like "*win64*" } | Select-Object -First 1
        if (-not $nssmBin) {
            $nssmBin = Get-ChildItem "$env:TEMP\nssm_extracted" -Filter "nssm.exe" -Recurse |
                       Select-Object -First 1
        }
        Copy-Item $nssmBin.FullName -Destination $NSSM_EXE
        Write-OK "NSSM instalado em $NSSM_EXE"
    } catch {
        Write-Warn "Falha ao baixar NSSM automaticamente: $_"
        Write-Host "    Baixe manualmente de https://nssm.cc/download" -ForegroundColor Yellow
        Write-Host "    Extraia nssm.exe para: $NSSM_EXE" -ForegroundColor Yellow
        Write-Host "    Depois execute este script novamente." -ForegroundColor Yellow
        exit 1
    }
}

# ─── [7] Copiar arquivos do projeto ───────────────────────────────────────────
Write-Step "7/9" "Copiando arquivos do projeto..."
$filesToCopy = @("nobreak_monitor.py", "nobreak.env")
foreach ($f in $filesToCopy) {
    $src = Join-Path $SCRIPT_DIR $f
    $dst = Join-Path $NOBREAK_DIR $f
    if (Test-Path $src) {
        Copy-Item -Path $src -Destination $dst -Force
        Write-OK "Copiado: $f → $NOBREAK_DIR\"
    } else {
        Write-Warn "$f não encontrado em $SCRIPT_DIR — verifique se todos os arquivos estão na mesma pasta."
    }
}

# ─── [8] Registrar serviços Windows via NSSM ─────────────────────────────────
Write-Step "8/9" "Registrando serviços Windows..."

$pythonExe = (Get-Command "python").Source

# ── Serviço: NobreakMonitor ──
$svcDaemon = "NobreakMonitor"
$existingDaemon = Get-Service -Name $svcDaemon -ErrorAction SilentlyContinue
if ($existingDaemon) {
    Write-Warn "Serviço $svcDaemon já existe — removendo para recriar..."
    & $NSSM_EXE stop $svcDaemon confirm 2>$null
    & $NSSM_EXE remove $svcDaemon confirm
    Start-Sleep -Seconds 2
}

& $NSSM_EXE install $svcDaemon $pythonExe
& $NSSM_EXE set $svcDaemon AppParameters "$NOBREAK_DIR\nobreak_monitor.py"
& $NSSM_EXE set $svcDaemon AppDirectory $NOBREAK_DIR
& $NSSM_EXE set $svcDaemon AppStdout "$LOGS_DIR\nobreak_monitor.log"
& $NSSM_EXE set $svcDaemon AppStderr "$LOGS_DIR\nobreak_monitor_err.log"
& $NSSM_EXE set $svcDaemon AppStdoutCreationDisposition 4   # Append
& $NSSM_EXE set $svcDaemon AppStderrCreationDisposition 4
& $NSSM_EXE set $svcDaemon Start SERVICE_AUTO_START
& $NSSM_EXE set $svcDaemon AppRestartDelay 5000             # Restart 5s após falha
& $NSSM_EXE set $svcDaemon Description "Sentinela do Nobreak: monitora Arduino e gerencia shutdown seguro"
Write-OK "Serviço $svcDaemon registrado."

# ── Serviço: NobreakNodeRED ──
$svcNR = "NobreakNodeRED"
$existingNR = Get-Service -Name $svcNR -ErrorAction SilentlyContinue
if ($existingNR) {
    Write-Warn "Serviço $svcNR já existe — removendo para recriar..."
    & $NSSM_EXE stop $svcNR confirm 2>$null
    & $NSSM_EXE remove $svcNR confirm
    Start-Sleep -Seconds 2
}

# node-red pode ser um .cmd no Windows — usa node.exe diretamente
$nodeExe  = (Get-Command "node").Source
$nrScript = "$env:APPDATA\npm\node_modules\node-red\red.js"
if (-not (Test-Path $nrScript)) {
    # Localização alternativa
    $nrScript = Get-ChildItem "$env:ProgramFiles\nodejs\node_modules\node-red\red.js" -ErrorAction SilentlyContinue |
                Select-Object -First 1 -ExpandProperty FullName
}

if ($nrScript -and (Test-Path $nrScript)) {
    & $NSSM_EXE install $svcNR $nodeExe
    & $NSSM_EXE set $svcNR AppParameters "`"$nrScript`""
    & $NSSM_EXE set $svcNR AppDirectory "$env:USERPROFILE\.node-red"
    & $NSSM_EXE set $svcNR AppStdout "$LOGS_DIR\node-red.log"
    & $NSSM_EXE set $svcNR AppStderr "$LOGS_DIR\node-red_err.log"
    & $NSSM_EXE set $svcNR AppStdoutCreationDisposition 4
    & $NSSM_EXE set $svcNR AppStderrCreationDisposition 4
    & $NSSM_EXE set $svcNR Start SERVICE_AUTO_START
    & $NSSM_EXE set $svcNR AppRestartDelay 10000
    & $NSSM_EXE set $svcNR Description "Node-RED: painel e automação do nobreak"
    Write-OK "Serviço $svcNR registrado."
} else {
    Write-Warn "node-red/red.js não localizado. Serviço Node-RED não registrado."
    Write-Warn "Execute manualmente: npm install -g node-red"
    Write-Warn "Depois rode o script novamente."
}

# ─── [9] Iniciar serviços e verificar ────────────────────────────────────────
Write-Step "9/9" "Iniciando serviços e verificando..."

Start-Service $svcDaemon
Start-Sleep -Seconds 3

$svcStatus = (Get-Service $svcDaemon).Status
if ($svcStatus -eq "Running") {
    Write-OK "Serviço ${svcDaemon}: ATIVO"
} else {
    Write-Warn "Serviço $svcDaemon está com status: $svcStatus"
    Write-Warn "Verifique: Get-Content $LOGS_DIR\nobreak_monitor_err.log"
}

# Verifica health endpoint
Start-Sleep -Seconds 2
try {
    $health = Invoke-WebRequest -Uri "http://localhost:$HEALTH_PORT/health" -UseBasicParsing -TimeoutSec 5
    Write-OK "Health endpoint respondendo: $($health.Content)"
} catch {
    Write-Warn "Health endpoint não respondeu ainda. Verifique os logs."
    Write-Warn "Pode ser necessário ajustar PORTA_SERIAL em nobreak.env e reiniciar o serviço."
}

Start-Service $svcNR -ErrorAction SilentlyContinue
Write-OK "Serviço $svcNR iniciado."

# ─── Concluído ────────────────────────────────────────────────────────────────
Write-Host @"

╔══════════════════════════════════════════════════════════╗
║                  ✅ Bootstrap concluído!                  ║
╠══════════════════════════════════════════════════════════╣
║  Próximos passos:                                        ║
║  1. Verificar porta COM em nobreak.env (padrão: COM3)   ║
║     Device Manager → Portas (COM e LPT)                 ║
║  2. Reiniciar NobreakMonitor se ajustou a porta:        ║
║     Restart-Service NobreakMonitor                      ║
║  3. Importar node-red/fluxo.json no Node-RED:           ║
║     http://localhost:1880                               ║
║  4. Acessar dashboard:                                  ║
║     http://localhost:1880/dashboard/nobreak             ║
╚══════════════════════════════════════════════════════════╝
"@ -ForegroundColor Green

Write-Host "`nArquivos de log em: $LOGS_DIR\" -ForegroundColor Gray
Write-Host "Configuração em:    $NOBREAK_DIR\nobreak.env`n" -ForegroundColor Gray
