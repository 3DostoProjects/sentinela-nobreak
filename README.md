# Sentinela do Nobreak

Um Arduino percebe a queda de energia e o servidor se desliga sozinho, com segurança, antes que a bateria do nobreak acabe.

Material aberto e gratuito para consulta, estudo e download. É a minha forma de retribuir o que aprendi com a comunidade open source.

> **Atenção: este projeto desliga o computador de verdade.** Teste primeiro com `MINUTOS_SHUTDOWN` alto, sem trabalho aberto, e aprenda a cancelar antes de ligar o serviço (veja "Como cancelar").

## O que faz

- Detecta a falta de energia com um carregador USB comum ligado na parede.
- Agenda o desligamento (15 minutos, por padrão) e cancela sozinho se a energia voltar.
- Se o servidor religar ainda sem energia, espera só 60 segundos para desligar de novo (versão Linux).
- Trata o silêncio do Arduino como queda de energia. Se o cabo USB for desconectado, só avisa o erro e não desliga.
- Tem modo manutenção por botão, terminal ou painel.
- Mostra o estado no display OLED, em um endereço HTTP, em um painel no Node-RED e em mensagens no Telegram.

## Como funciona

![Arquitetura do Sentinela do Nobreak](docs/arquitetura.svg)

| Situação | O Arduino envia | O servidor faz |
| --- | --- | --- |
| Energia normal | `rede` a cada 5 s | Aguarda |
| Energia caiu | `bateria` | Agenda o desligamento |
| Energia voltou | `rede` | Cancela o desligamento |
| Botão de manutenção | `manutencao` | Suspende tudo |
| Silêncio por 30 s | nada | Agenda o desligamento |

## Material

- Arduino Nano V3 (ATmega328P) com OLED de 0,91" 128x32 (SSD1306)
- Carregador USB de 5 V
- Resistores de 1 kΩ e 10 kΩ
- Botão e cabo USB
- Nobreak e um computador com Linux (systemd) ou Windows 11

## Ligações

```text
Carregador USB 5V (na PAREDE, fora do nobreak)
      |
    [1 kΩ]
      |
      +------ A0
      |
    [10 kΩ]
      |
     GND ---- GND do Arduino e do carregador

D4 ----[botão]---- GND
```

Use só a saída de 5 V do carregador. Nunca ligue o Arduino direto na rede elétrica. O carregador precisa ficar fora do nobreak, senão a queda nunca é percebida.

## Instalação

**1. Arduino.** Instale a biblioteca [U8g2](https://github.com/olikraus/u8g2) na Arduino IDE, abra `firmware/nobreak_arduino`, escolha Arduino Nano e clique em Carregar. No Monitor Serial (9600 baud) deve aparecer `rede` a cada 5 segundos.

**2. Servidor Linux.** Na pasta `linux`:

```bash
sudo apt install python3-serial
sudo mkdir -p /opt/sentinela-nobreak /etc/sentinela-nobreak
sudo cp nobreak_monitor.py manutencao.sh /opt/sentinela-nobreak/
sudo cp nobreak.env.example /etc/sentinela-nobreak/nobreak.env
sudo nano /etc/sentinela-nobreak/nobreak.env      # ajuste a porta serial
sudo cp nobreak-monitor.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now nobreak-monitor.service
curl http://localhost:9101/health
```

**2. Ou Windows 11.** Na pasta `windows`, copie `nobreak.env.example` para `nobreak.env`, ajuste a porta COM e rode `bootstrap.ps1` como administrador. Ele instala Python, Node.js, Node-RED e [NSSM](https://nssm.cc/) e cria os serviços. Leia o script antes de rodar: a versão para Windows ainda não foi testada em uma máquina real.

**3. Painel e Telegram (opcional).** No Node-RED, instale `@flowfuse/node-red-dashboard` e `node-red-contrib-telegrambot` e importe `node-red/fluxo.json`. Depois:

- coloque o token do seu bot no nó do Telegram;
- troque `chatId: 0` e o nome da máquina no nó "Formatar msg Telegram";
- se o Node-RED roda em Docker, troque `127.0.0.1` pelo endereço do servidor nos 4 nós HTTP e ajuste `HEALTH_HOST`.

## Como cancelar um desligamento

```bash
sudo /opt/sentinela-nobreak/manutencao.sh on      # Linux: suspende tudo
sudo /opt/sentinela-nobreak/manutencao.sh off     # Linux: volta ao normal
```

```powershell
shutdown /a              # Windows: cancela o desligamento
.\manutencao.ps1 on     # Windows: suspende tudo
```

O botão "Cancelar Shutdown" do painel vale só para o desligamento já agendado. Se a energia continuar em falta, o próximo aviso do Arduino agenda de novo. Para suspender de verdade, use o modo manutenção.

## Segurança

Os endereços de controle (`/manutencao/on`, `/manutencao/off` e `/shutdown/cancel`) não pedem senha. Por isso o monitor responde só na própria máquina. Se mudar `HEALTH_HOST` para usar em outra máquina ou no Docker, libere a porta 9101 no firewall só para quem precisa e nunca para a internet. Coloque também usuário e senha no editor do Node-RED.

## Licença

MIT. Veja o arquivo [LICENSE](LICENSE). A biblioteca U8g2, o Node-RED, os seus módulos e o NSSM não acompanham o projeto e têm as próprias licenças.

---

**Dostoiewsky Carvalho** | [DostoLab Tecnologia LTDA](https://dostolab.com.br)
