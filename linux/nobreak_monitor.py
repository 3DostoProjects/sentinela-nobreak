#!/usr/bin/env python3
"""
Sentinela do Nobreak: monitor para Linux
Dostoiewsky Carvalho | DostoLab Tecnologia LTDA | https://dostolab.com.br
Licença: veja o arquivo LICENSE

Daemon host (systemd) que lê estado do Arduino via serial
e gerencia shutdown seguro do servidor.

Localização : /opt/sentinela-nobreak/nobreak_monitor.py
Env         : /etc/sentinela-nobreak/nobreak.env  (carregado pelo systemd)
Flag        : /opt/sentinela-nobreak/.shutdown_por_bateria

Mensagens recebidas do Arduino:
  "rede"       → cancela timer de shutdown se ativo, remove flag
  "bateria"    → agenda poweroff em MINUTOS_SHUTDOWN (ou REBOOT_BATERIA_SEGUNDOS
                 se o serviço acabou de subir após um shutdown por bateria)
  "manutencao" → cancela timer e suspende toda a lógica de shutdown
  silêncio > TIMEOUT_WATCHDOG → trata como bateria (watchdog)
                                 exceto se estava em modo manutenção

Proteção contra "ghost reboot" (BIOS reiniciando sozinho após poweroff):
  Antes de cada shutdown por bateria, grava um arquivo de flag no disco.
  Se o serviço sobe e o flag existe, sabe que o desligamento anterior foi
  por falta de energia. Ao confirmar que ainda está em "bateria" (Arduino
  reporta de novo), usa um timeout curto (REBOOT_BATERIA_SEGUNDOS) em vez
  de esperar o ciclo completo de novo — evita múltiplos ciclos de 15/30min
  se o servidor ficar reiniciando sozinho ainda sem energia.
  O flag só é removido quando a rede volta de fato ("rede").

HTTP em HEALTH_HOST:HEALTH_PORT
  GET  /health          → estado atual em JSON
  POST /manutencao/on   → ativa a manutenção (o serviço continua de pé)
  POST /manutencao/off  → desativa a manutenção
  POST /shutdown/cancel → cancela o desligamento agendado
  /health responde 200 → operacional (status: rede | bateria | manutencao)
  /health responde 503 → problema (status: watchdog | erro_serial)
"""

import os
import json
import logging
import serial
import subprocess
import sys
import threading
import time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer

# ── Configurações via variáveis de ambiente ───────────────────────────────────
PORTA_SERIAL          = os.environ.get("PORTA_SERIAL",      "/dev/ttyUSB0")
BAUD                  = int(os.environ.get("BAUD",           "9600"))
TIMEOUT_WATCHDOG      = int(os.environ.get("TIMEOUT_WATCHDOG", "30"))
MINUTOS_SHUTDOWN      = int(os.environ.get("MINUTOS_SHUTDOWN",  "15"))
REBOOT_BATERIA_SEGUNDOS = int(os.environ.get("REBOOT_BATERIA_SEGUNDOS", "60"))
HEALTH_PORT           = int(os.environ.get("HEALTH_PORT",    "9101"))
# 127.0.0.1 = só esta máquina. Leia "Segurança" no README antes de abrir para a rede.
HEALTH_HOST           = os.environ.get("HEALTH_HOST",    "127.0.0.1")
LOG_FILE              = os.environ.get("LOG_FILE", "/var/log/nobreak_monitor.log")
SHUTDOWN_FLAG         = Path(os.environ.get(
    "SHUTDOWN_FLAG",
    "/opt/sentinela-nobreak/.shutdown_por_bateria"
))

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger(__name__)

# ── Estado compartilhado ──────────────────────────────────────────────────────
# status: "rede" | "bateria" | "manutencao" | "watchdog" | "erro_serial"
estado = {
    "status":            "iniciando",
    "timer_ativo":       False,
    "ultima_msg":        None,
    "porta":             PORTA_SERIAL,
    "pos_reboot_bateria": False,   # True se subiu após shutdown por bateria
    "software_manut":    False,   # manutenção ligada pelo HTTP
}

# ── Gerenciamento do timer de shutdown ────────────────────────────────────────

def agendar_shutdown():
    if estado["timer_ativo"]:
        log.info("Timer já ativo — ignorando novo agendamento.")
        return

    # Se acabamos de subir logo após um shutdown por bateria (ghost reboot
    # ou reboot manual em meio a um apagão), usa um timeout curto em vez
    # de esperar o ciclo completo de novo.
    if estado["pos_reboot_bateria"]:
        segundos = REBOOT_BATERIA_SEGUNDOS
        motivo   = f"REBOOT DETECTADO ainda em bateria — shutdown rápido T+{segundos}s"
    else:
        segundos = MINUTOS_SHUTDOWN * 60
        motivo   = f"shutdown agendado para T+{MINUTOS_SHUTDOWN} min"

    cmd = [
        "systemd-run",
        f"--on-active={segundos}",
        "--unit=nobreak-shutdown",
        "--description=Sentinela do Nobreak: desligamento",
        "systemctl", "poweroff",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode == 0:
        estado["timer_ativo"] = True
        try:
            SHUTDOWN_FLAG.touch()
        except OSError as exc:
            log.error(f"Não foi possível gravar flag de shutdown: {exc}")
        log.warning(f"⚡ BATERIA: {motivo}")
    else:
        log.error(f"Erro ao agendar shutdown: {result.stderr.strip()}")


def cancelar_shutdown():
    estado["pos_reboot_bateria"] = False
    try:
        if SHUTDOWN_FLAG.exists():
            SHUTDOWN_FLAG.unlink()
    except OSError as exc:
        log.error(f"Não foi possível remover flag de shutdown: {exc}")

    if not estado["timer_ativo"]:
        return
    for unit in ("nobreak-shutdown.timer", "nobreak-shutdown.service"):
        subprocess.run(["systemctl", "stop", unit], capture_output=True, text=True)
    estado["timer_ativo"] = False
    log.info("✅ Timer de shutdown cancelado.")

# ── Processamento de mensagens ────────────────────────────────────────────────

def processar_linha(linha: str):
    estado["ultima_msg"] = time.strftime("%Y-%m-%dT%H:%M:%S")

    # Manutenção pelo HTTP: ignora os sinais do Arduino enquanto estiver ativa
    if estado["software_manut"]:
        return

    if linha == "manutencao":
        if estado["status"] != "manutencao":
            log.info("🔧 MANUTENÇÃO: modo ativo. Shutdown suspenso.")
            cancelar_shutdown()
        estado["status"] = "manutencao"

    elif linha == "rede":
        if estado["status"] == "manutencao":
            log.info("Manutenção encerrada — estado: rede.")
        estado["status"] = "rede"
        cancelar_shutdown()

    elif linha == "bateria":
        if estado["status"] == "manutencao":
            log.info("Manutenção encerrada — estado: bateria.")
        estado["status"] = "bateria"
        agendar_shutdown()

    else:
        log.debug(f"Mensagem desconhecida: '{linha}'")

# ── Servidor HTTP: estado e controle ──────────────────────────────────────────

class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            payload = json.dumps(estado, ensure_ascii=False).encode()
            code = 200 if estado["status"] in ("rede", "bateria", "manutencao") else 503
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(payload)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        """Endpoints de controle remoto — chamados pelo Node-RED/dashboard."""
        if self.path == "/manutencao/on":
            estado["software_manut"] = True
            estado["status"] = "manutencao"
            cancelar_shutdown()
            log.info("🔧 MANUTENÇÃO via HTTP: ativada remotamente.")
            self._respond(200, {"ok": True, "status": "manutencao"})

        elif self.path == "/manutencao/off":
            estado["software_manut"] = False
            log.info("✅ MANUTENÇÃO via HTTP: desativada. Monitoramento retomado.")
            self._respond(200, {"ok": True, "status": "retomado"})

        elif self.path == "/shutdown/cancel":
            cancelar_shutdown()
            log.info("⛔ Shutdown cancelado via HTTP.")
            self._respond(200, {"ok": True, "timer_ativo": estado["timer_ativo"]})

        else:
            self.send_response(404)
            self.end_headers()

    def _respond(self, code, data):
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass  # silencia logs de acesso HTTP no journald


def iniciar_health_server():
    server = HTTPServer((HEALTH_HOST, HEALTH_PORT), HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log.info(f"Servidor HTTP em {HEALTH_HOST}:{HEALTH_PORT}")

# ── Monitor serial ────────────────────────────────────────────────────────────

def loop_serial():
    while True:
        try:
            with serial.Serial(PORTA_SERIAL, BAUD, timeout=TIMEOUT_WATCHDOG) as ser:
                log.info(f"Porta serial aberta: {PORTA_SERIAL} @ {BAUD} baud")
                # Não força "rede" aqui — deixa a primeira mensagem real do
                # Arduino definir o estado (importante para o caso pós-reboot
                # em bateria: se o Arduino ainda reporta "bateria", deve
                # acionar agendar_shutdown() com o timeout curto).
                ultima_msg_ts = time.monotonic()

                while True:
                    linha = ser.readline().decode("utf-8", errors="ignore").strip()
                    agora = time.monotonic()

                    if linha:
                        ultima_msg_ts = agora
                        processar_linha(linha)
                    else:
                        # readline() expirou — watchdog
                        silencio = agora - ultima_msg_ts
                        if silencio >= TIMEOUT_WATCHDOG:
                            if estado["status"] == "manutencao":
                                log.info(
                                    f"Watchdog: {silencio:.0f}s sem resposta — "
                                    "manutenção ativa, shutdown suspenso."
                                )
                            else:
                                log.warning(
                                    f"Watchdog: {silencio:.0f}s sem resposta do Arduino. "
                                    "Tratando como queda de energia."
                                )
                                estado["status"] = "watchdog"
                                agendar_shutdown()
                            ultima_msg_ts = agora

        except serial.SerialException as exc:
            log.error(f"Erro na porta serial: {exc}. Retry em 10s...")
            estado["status"] = "erro_serial"
            time.sleep(10)

        except KeyboardInterrupt:
            log.info("Encerrado pelo usuário.")
            break

        except Exception as exc:
            log.error(f"Erro inesperado: {exc}. Retry em 5s...")
            estado["status"] = "erro_serial"
            time.sleep(5)

# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    if SHUTDOWN_FLAG.exists():
        estado["pos_reboot_bateria"] = True
        log.warning(
            "🔁 Flag de shutdown-por-bateria encontrado — este boot ocorreu "
            "logo após um desligamento por falta de energia (possível ghost "
            f"reboot). Se o Arduino confirmar 'bateria', shutdown em "
            f"T+{REBOOT_BATERIA_SEGUNDOS}s em vez do ciclo completo."
        )

    log.info(
        f"Sentinela do Nobreak iniciando — "
        f"serial={PORTA_SERIAL} watchdog={TIMEOUT_WATCHDOG}s "
        f"shutdown=T+{MINUTOS_SHUTDOWN}min reboot_bateria=T+{REBOOT_BATERIA_SEGUNDOS}s "
        f"health=:{HEALTH_PORT}"
    )
    iniciar_health_server()
    loop_serial()


if __name__ == "__main__":
    main()
