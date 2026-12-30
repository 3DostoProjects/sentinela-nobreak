/**
 * Sentinela do Nobreak: detector de queda de energia
 * Dostoiewsky Carvalho | DostoLab Tecnologia LTDA | https://dostolab.com.br
 * Licença: veja o arquivo LICENSE
 *
 * Arquivo : nobreak_arduino.ino
 * Versão  : 1.3
 *
 * ── Hardware ─────────────────────────────────────────────────────────────────
 *
 *   Arduino Nano V3 (ATmega328P) + OLED 0.91" 128x32 SSD1306
 *   Display I2C interno: SDA = A4 | SCL = A5
 *
 *   Circuito de detecção de AC (validado em bancada):
 *
 *     Carregador USB 5V (parede) ─── 1kΩ ─── A0 ─── 10kΩ ─── GND
 *
 *     O resistor série (1kΩ) protege o pino.
 *     O pull-down (10kΩ) garante 0V estável em A0 quando sem energia,
 *     eliminando a flutuação que causava leituras falsas.
 *
 *   Botão de manutenção:
 *     D4 ─── [botão] ─── GND   (pull-up interno ativado no firmware)
 *
 * ── Lógica ───────────────────────────────────────────────────────────────────
 *
 *   Leitura com histerese (zona morta entre os limiares):
 *     ADC >= LIMIAR_ALTO (≈3.5V) → confirma REDE
 *     ADC <= LIMIAR_BAIXO (≈1.5V) → confirma BATERIA
 *     Entre os dois → mantém estado atual (não oscila)
 *
 *   Média de N_AMOSTRAS por ciclo → filtra ruído do ADC e da fonte chaveada.
 *
 *   Heartbeat serial a cada 5s → watchdog do servidor detecta silêncio.
 *
 *   Modo manutenção (botão D4):
 *     1 clique → entra em manutenção (serial envia "manutencao", OLED pisca)
 *     1 clique → sai da manutenção (retoma operação normal imediatamente)
 *
 *   Watchdog por hardware (avr/wdt.h):
 *     Timeout de 2s — reseta o chip automaticamente se o loop travar
 *     (cobre travamento de I2C, loop infinito ou qualquer bloqueio)
 *
 * ── Dependências ─────────────────────────────────────────────────────────────
 *   Biblioteca OLED: U8g2 by oliver — v2.25.10 ou superior
 *   (Gerenciador de Bibliotecas da Arduino IDE)
 */

#include <Arduino.h>
#include <U8g2lib.h>
#include <Wire.h>
#include <avr/wdt.h>

// ── Display OLED 128x32 — I2C hardware ───────────────────────────────────────
U8G2_SSD1306_128X32_UNIVISION_F_HW_I2C u8g2(U8G2_R0, U8X8_PIN_NONE);

// ── Pinos ─────────────────────────────────────────────────────────────────────
#define PINO_TENSAO  A0   // entrada analógica — sinal do carregador USB
#define PINO_BOTAO   4    // D4 — botão de manutenção (INPUT_PULLUP)

// ── Limiares ADC (histerese) ──────────────────────────────────────────────────
#define LIMIAR_ALTO   716   // ≈3.5V — acima confirma AC presente
#define LIMIAR_BAIXO  307   // ≈1.5V — abaixo confirma AC ausente
#define N_AMOSTRAS    8     // leituras por ciclo para calcular média

// ── Temporização ──────────────────────────────────────────────────────────────
#define INTERVALO_MS      500    // ciclo de leitura ADC
#define HEARTBEAT_MS     5000    // heartbeat serial
#define TEMPO_VOLTOU_MS 10000    // duração da tela "ENERGIA OK"
#define DEBOUNCE_MS        50    // debounce do botão

// ── Estados ───────────────────────────────────────────────────────────────────
enum Estado { REDE, BATERIA, VOLTOU };
Estado estadoAtual  = REDE;
bool modoManutencao = false;

unsigned long inicioSemEnergia  = 0;
unsigned long duracaoSemEnergia = 0;
unsigned long tempoVoltou       = 0;
unsigned long ultimoHeartbeat   = 0;
unsigned long ultimaLeitura     = 0;

// Debounce do botão
bool          botaoAnterior = HIGH;
unsigned long tempoBotao    = 0;

// ── Funções auxiliares ────────────────────────────────────────────────────────

void formatarTempo(unsigned long ms, char* buf) {
  unsigned long s  = ms / 1000;
  unsigned int  h  = s / 3600;
  unsigned int  m  = (s % 3600) / 60;
  unsigned int  sc = s % 60;
  sprintf(buf, "%02u:%02u:%02u", h, m, sc);
}

int lerADCMedia() {
  long soma = 0;
  for (int i = 0; i < N_AMOSTRAS; i++) {
    soma += analogRead(PINO_TENSAO);
    delay(2);
  }
  return (int)(soma / N_AMOSTRAS);
}

float adcParaVolts(int adc) {
  return (adc / 1023.0f) * 5.0f;
}

// Retorna: 1 = AC presente | 0 = AC ausente | -1 = zona morta
int avaliarEstadoAC(int adc) {
  if (adc >= LIMIAR_ALTO)  return  1;
  if (adc <= LIMIAR_BAIXO) return  0;
  return -1;
}

// Detecta borda de descida com debounce — retorna true no momento do clique
bool botaoPressionado() {
  bool leitura = digitalRead(PINO_BOTAO);
  unsigned long agora = millis();
  if (leitura == LOW && botaoAnterior == HIGH && (agora - tempoBotao) > DEBOUNCE_MS) {
    tempoBotao    = agora;
    botaoAnterior = leitura;
    return true;
  }
  botaoAnterior = leitura;
  return false;
}

// ── Display ───────────────────────────────────────────────────────────────────
void atualizarDisplay() {
  char linha1[20];
  char linha2[20];

  if (modoManutencao) {
    snprintf(linha1, sizeof(linha1), "MANUTENCAO");
    // pisca "[ ATIVO ]" a cada segundo
    if ((millis() / 1000) % 2 == 0) snprintf(linha2, sizeof(linha2), "[ ATIVO ]");
    else                             snprintf(linha2, sizeof(linha2), "         ");

  } else {
    switch (estadoAtual) {

      case REDE: {
        float v = adcParaVolts(lerADCMedia());
        char voltStr[6];
        dtostrf(v, 3, 1, voltStr);
        snprintf(linha1, sizeof(linha1), "DostoLab OK");
        snprintf(linha2, sizeof(linha2), "%sV", voltStr);
        break;
      }

      case BATERIA: {
        formatarTempo(millis() - inicioSemEnergia, linha2);
        snprintf(linha1, sizeof(linha1), "SEM ENERGIA");
        break;
      }

      case VOLTOU: {
        formatarTempo(duracaoSemEnergia, linha2);
        snprintf(linha1, sizeof(linha1), "ENERGIA OK");
        break;
      }
    }
  }

  u8g2.clearBuffer();
  u8g2.setFont(u8g2_font_7x13B_tf);
  u8g2.drawStr(0, 13, linha1);
  u8g2.setFont(u8g2_font_6x10_tf);
  u8g2.drawStr(0, 30, linha2);
  u8g2.sendBuffer();
}

// ── Setup ─────────────────────────────────────────────────────────────────────
void setup() {
  // Desativa watchdog imediatamente — o bootloader CH340 pode deixá-lo ativo,
  // causando reset em loop se não for desligado antes de reconfigurar.
  wdt_disable();

  Serial.begin(9600);
  pinMode(PINO_TENSAO, INPUT);
  pinMode(PINO_BOTAO,  INPUT_PULLUP);

  u8g2.begin();
  u8g2.clearBuffer();
  u8g2.setFont(u8g2_font_6x10_tf);
  u8g2.drawStr(0, 13, "DostoLab");
  u8g2.drawStr(0, 28, "Iniciando...");
  u8g2.sendBuffer();
  delay(1500);

  // Ativa watchdog — chip reseta automaticamente se o loop travar por >2s
  wdt_enable(WDTO_2S);
}

// ── Loop principal ────────────────────────────────────────────────────────────
void loop() {
  wdt_reset(); // primeira instrução — chuta o watchdog de hardware

  unsigned long agora = millis();

  // ── Botão de manutenção (toggle) ──────────────────────────────────────────
  if (botaoPressionado()) {
    modoManutencao = !modoManutencao;
    if (modoManutencao) {
      Serial.println("manutencao");
    } else {
      // Sai da manutenção: força re-avaliação imediata e reseta cronômetro
      ultimaLeitura    = 0;
      inicioSemEnergia = agora;
    }
    atualizarDisplay();
  }

  // ── Modo manutenção ───────────────────────────────────────────────────────
  if (modoManutencao) {
    if (agora - ultimoHeartbeat >= HEARTBEAT_MS) {
      ultimoHeartbeat = agora;
      Serial.println("manutencao");
    }
    atualizarDisplay(); // mantém o piscar
    return;             // não avalia AC nem muda estado
  }

  // ── Leitura e transição de estado ─────────────────────────────────────────
  if (agora - ultimaLeitura >= INTERVALO_MS) {
    ultimaLeitura = agora;

    int resultado = avaliarEstadoAC(lerADCMedia());

    if (resultado == 0 && (estadoAtual == REDE || estadoAtual == VOLTOU)) {
      inicioSemEnergia = agora;
      estadoAtual      = BATERIA;
      Serial.println("bateria");

    } else if (resultado == 1 && estadoAtual == BATERIA) {
      duracaoSemEnergia = agora - inicioSemEnergia;
      tempoVoltou       = agora;
      estadoAtual       = VOLTOU;
      Serial.println("rede");

    } else if (estadoAtual == VOLTOU && (agora - tempoVoltou) > TEMPO_VOLTOU_MS) {
      estadoAtual = REDE;
    }

    atualizarDisplay();
  }

  // ── Heartbeat serial ──────────────────────────────────────────────────────
  if (agora - ultimoHeartbeat >= HEARTBEAT_MS) {
    ultimoHeartbeat = agora;
    Serial.println((estadoAtual == BATERIA) ? "bateria" : "rede");
  }
}
