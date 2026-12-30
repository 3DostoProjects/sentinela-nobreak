#!/usr/bin/env bash
# Sentinela do Nobreak: modo manutenção pelo terminal
# Dostoiewsky Carvalho | DostoLab Tecnologia LTDA | https://dostolab.com.br
# Licença: veja o arquivo LICENSE
# Ativa ou desativa modo manutenção do nobreak pelo servidor.
# Útil quando o Arduino não está acessível fisicamente.
#
# Uso:
#   sudo ./manutencao.sh        → mostra status atual
#   sudo ./manutencao.sh on     → para o serviço (entra em manutenção)
#   sudo ./manutencao.sh off    → reinicia o serviço (volta ao normal)

SERVICE="nobreak-monitor.service"
ENV_FILE="/etc/sentinela-nobreak/nobreak.env"

status_atual() {
  echo ""
  if systemctl is-active --quiet "$SERVICE"; then
    echo "● Nobreak Monitor: ATIVO"
  else
    echo "○ Nobreak Monitor: PARADO (manutenção via systemctl)"
  fi

  PORT=$(grep HEALTH_PORT "$ENV_FILE" 2>/dev/null | cut -d= -f2)
  PORT=${PORT:-9101}

  if systemctl is-active --quiet "$SERVICE"; then
    HEALTH=$(curl -s --max-time 2 "http://localhost:${PORT}/health" 2>/dev/null)
    [ -n "$HEALTH" ] && echo "  Health: $HEALTH"
  fi
  echo ""
}

case "${1:-}" in
  on)
    echo "→ Entrando em modo manutenção..."
    systemctl stop "$SERVICE"
    systemctl stop nobreak-shutdown.timer   2>/dev/null
    systemctl stop nobreak-shutdown.service 2>/dev/null
    echo "✓ Serviço parado. Shutdown suspenso."
    echo "  Para voltar ao normal: sudo $0 off"
    ;;
  off)
    echo "→ Saindo do modo manutenção..."
    systemctl start "$SERVICE"
    sleep 2
    status_atual
    ;;
  "")
    status_atual
    ;;
  *)
    echo "Uso: $0 [on|off]"
    exit 1
    ;;
esac
