#!/usr/bin/env python3
r"""
Sentinela do Nobreak: monitor para Windows 11
Dostoiewsky Carvalho | DostoLab Tecnologia LTDA | https://dostolab.com.br
Licença: veja o arquivo LICENSE

Daemon que lê estado do Arduino via serial e gerencia shutdown seguro do PC.

Localização : C:\SentinelaNobreak\nobreak\nobreak_monitor.py
Config      : C:\SentinelaNobreak\nobreak\nobreak.env

Mensagens recebidas do Arduino:
  "rede"       → cancela timer de shutdown se ativo
  "bateria"    → agenda shutdown em MINUTOS_SHUTDOWN
  "manutencao" → cancela timer, suspende lógica de shutdown
  silêncio > TIMEOUT_WATCHDOG → trata como bateria (watchdog)

Health HTTP em HEALTH_PORT/health
  GET  /health          → JSON com status atual
  POST /manutencao/on   → ativa manutenção soft (serviço permanece ativo)
  POST /manutencao/off  → desativa manutenção
  POST /shutdown/cancel → cancela timer de shutdown agendado
"""

import os
import json
import logging
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

# ── Carrega configurações do arquivo .env ─────────────────────────────────────
def _load_env(env_path: str):
    """Carrega variáveis de um arquivo .env simples (KEY=VALUE)."""
    p = Path(env_path)
    if not p.exists():
        return
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            os.environ.setdefault(key.strip(), val.strip())

_ENV_DEFAULT = r"C:\SentinelaNobreak\nobreak\nobreak.env"
_load_env(os.environ.get("NOBREAK_ENV", _ENV_DEFAULT))

# ── Configurações ─────────────────────────────────────────────────────────────
PORTA_SERIAL     = os.environ.get("PORTA_SERIAL",      "COM3")
BAUD             = int(os.environ.get("BAUD",           "9600"))
TIMEOUT_WATCHDOG = int(os.environ.get("TIMEOUT_WATCHDOG", "30"))
MINUTOS_SHUTDOWN = int(os.environ.get("MINUTOS_SHUTDOWN",  "15"))
HEALTH_PORT      = int(os.environ.get("HEALTH_PORT",    "9101"))
# 127.0.0.1 = só esta máquina. Leia "Segurança" no README antes de abrir para a rede.
HEALTH_HOST      = os.environ.get("HEALTH_HOST",    "127.0.0.1")
LOG_FILE         = os.environ.get("LOG_FILE",
                       r"C:\SentinelaNobreak\logs\nobreak_monitor.log")

# Garante que o diretório de log existe
Path(LOG_FILE).parent.mkdir(parents=True, exist_ok=True)

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger(__name__)

# ── Estado compartilhado ──────────────────────────────────────────────────────
estado = {
    "status":         "iniciando",
    "timer_ativo":    False,
    "ultima_msg":     None,
    "porta":          PORTA_SERIAL,
    "software_manut": False,
}

# ── Gerenciamento do timer de shutdown ────────────────────────────────────────

def agendar_shutdown():
    if estado["timer_ativo"]:
        log.info("Timer já ativo — ignorando novo agendamento.")
        return
    # Windows: shutdown /s /t <segundos>
    segundos = MINUTOS_SHUTDOWN * 60
    result = subprocess.run(
        ["shutdown", "/s", "/t", str(segundos)],
        capture_output=True, text=True
    )
    if result.returncode == 0:
        estado["timer_ativo"] = True
        log.warning(
            f"⚡ BATERIA: shutdown agendado para T+{MINUTOS_SHUTDOWN} min "
            f"(shutdown /s /t {segundos})"
        )
    else:
        log.error(f"Erro ao agendar shutdown: {result.stderr.strip()}")


def cancelar_shutdown():
    if not estado["timer_ativo"]:
        return
    # Windows: shutdown /a cancela qualquer shutdown pendente
    result = subprocess.run(
        ["shutdown", "/a"],
        capture_output=True, text=True
    )
    estado["timer_ativo"] = False
    if result.returncode == 0:
        log.info("✅ Timer de shutdown cancelado (shutdown /a).")
    else:
        # /a retorna erro se não há shutdown pendente — não é crítico
        log.info("✅ cancelar_shutdown chamado (sem timer ativo ou já cancelado).")

# ── Processamento de mensagens ────────────────────────────────────────────────

def processar_linha(linha: str):
    estado["ultima_msg"] = time.strftime("%Y-%m-%dT%H:%M:%S")

    # Manutenção soft via HTTP: ignora sinais do Arduino enquanto ativa
    if estado["software_manut"]:
        log.debug(f"[software_manut] Mensagem Arduino '{linha}' ignorada.")
        return

    if linha == "manutencao":
        if estado["status"] != "manutencao":
            log.info("🔧 MANUTENÇÃO via Arduino: modo ativo. Shutdown suspenso.")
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

# ── Health + Control HTTP Server ──────────────────────────────────────────────

class HealthHandler(BaseHTTPRequestHandler):

    def do_GET(self):
        if self.path == "/health":
            payload = json.dumps(estado, ensure_ascii=False).encode("utf-8")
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
        pass  # silencia logs de acesso HTTP


def iniciar_health_server():
    server = HTTPServer((HEALTH_HOST, HEALTH_PORT), HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log.info(f"Servidor HTTP em {HEALTH_HOST}:{HEALTH_PORT}")

# ── Monitor serial ────────────────────────────────────────────────────────────

def loop_serial():
    # pyserial deve estar instalado: pip install pyserial
    try:
        import serial
    except ImportError:
        log.error("pyserial não instalado! Execute: pip install pyserial")
        sys.exit(1)

    while True:
        try:
            with serial.Serial(PORTA_SERIAL, BAUD, timeout=TIMEOUT_WATCHDOG) as ser:
                log.info(f"Porta serial aberta: {PORTA_SERIAL} @ {BAUD} baud")
                estado["status"] = "rede"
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

        except Exception as exc:
            # serial.SerialException ou qualquer outro erro
            log.error(f"Erro na porta serial ({PORTA_SERIAL}): {exc}. Retry em 10s...")
            estado["status"] = "erro_serial"
            time.sleep(10)

# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    log.info(
        f"Sentinela do Nobreak iniciando (Windows) — "
        f"serial={PORTA_SERIAL} watchdog={TIMEOUT_WATCHDOG}s "
        f"shutdown=T+{MINUTOS_SHUTDOWN}min health=:{HEALTH_PORT}"
    )
    iniciar_health_server()
    loop_serial()


if __name__ == "__main__":
    main()
