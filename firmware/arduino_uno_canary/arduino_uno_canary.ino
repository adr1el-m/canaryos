/*
 * CanaryOS — Arduino UNO R3 Real-Time Safety & Actuator Co-Processor
 *
 * Zero external JSON libraries required! Only install "MFRC522" by GithubCommunity
 * via Arduino IDE Library Manager (Tools -> Manage Libraries -> MFRC522).
 *
 * Exact Pin Map (Zero conflicts):
 *   D0, D1         : USB Serial to Raspberry Pi 5 (115200 baud)
 *   D2, D3, D4, D5 : ULN2003 Stepper Driver IN1..IN4 (28BYJ-48 Foam Anvil Doom Winch)
 *   D6             : 9g SG90 Micro Servo (Barnaby's Animatronic Head)
 *   D7             : Relay Module IN (Mechanical Red-Alert Clacker)
 *   D8             : Buzzer (+ to D8, - to GND)
 *   D9..D13        : RC522 RFID (RST=D9, SDA/SS=D10, MOSI=D11, MISO=D12, SCK=D13)
 *                    *** IMPORTANT: Wire RC522 VCC to UNO 3.3V, NOT 5V! ***
 *   A0             : Photoresistor voltage divider (5V -> LDR -> A0 -> 10k resistor -> GND)
 *   A1             : LM35 Temperature Sensor (5V, OUT -> A1, GND)
 *   A2, A3         : RGB LED Red (A2) & Green (A3) via 220-ohm resistors
 *   A4             : Key Button Hard-Hat Limit Switch (between A4 and GND, INPUT_PULLUP)
 *   A5             : Ball Tilt/Vibration Switch on Perch (between A5 and GND, INPUT_PULLUP)
 */

#include <Arduino.h>
#include <SPI.h>
#include <Servo.h>
#include <MFRC522.h>

// --- Pin Definitions ---
const uint8_t PIN_STEP_1    = 2;
const uint8_t PIN_STEP_2    = 3;
const uint8_t PIN_STEP_3    = 4;
const uint8_t PIN_STEP_4    = 5;
const uint8_t PIN_SERVO     = 6;
const uint8_t PIN_RELAY     = 7;
const uint8_t PIN_BUZZER    = 8;
const uint8_t PIN_RFID_RST  = 9;
const uint8_t PIN_RFID_SS   = 10;

const uint8_t PIN_LDR       = A0;
const uint8_t PIN_LM35      = A1;
const uint8_t PIN_LED_R     = A2;
const uint8_t PIN_LED_G     = A3;
const uint8_t PIN_LIMIT_BTN = A4;
const uint8_t PIN_BALL_SW   = A5;

// Adjust MAX_WINCH_STEPS to match string spool travel above Barnaby's cage
// (4096 half-steps = 1 full 360-degree revolution on 28BYJ-48)
const long MAX_WINCH_STEPS = 6144L;
const bool RELAY_ACTIVE_HIGH = true;

// 8-phase half-step sequence for smooth 28BYJ-48 torque
const uint8_t HALF_STEP_SEQ[8][4] = {
  {1, 0, 0, 0},
  {1, 1, 0, 0},
  {0, 1, 0, 0},
  {0, 1, 1, 0},
  {0, 0, 1, 0},
  {0, 0, 1, 1},
  {0, 0, 0, 1},
  {1, 0, 0, 1}
};

Servo headServo;
MFRC522 rfid(PIN_RFID_SS, PIN_RFID_RST);
bool rfidPresent = false;

// --- Actuator & Sensor State ---
long currentSteps = 0;
long targetSteps  = 0;
int headAngleDeg  = 90;
String alarmState = "GREEN";
bool relayOn      = false;

unsigned long lastStepMicros     = 0;
unsigned long lastTelemetryMs    = 0;
unsigned long lastHostCommandMs  = 0;
unsigned long tiltWindowStartMs  = 0;

int lastBallLevel = HIGH;
int tiltEdgesInWindow = 0;
int reportedTiltHits  = 0;

String rxLine = "";
String pendingRfidUid = "";

void setStepperCoilsOff() {
  digitalWrite(PIN_STEP_1, LOW);
  digitalWrite(PIN_STEP_2, LOW);
  digitalWrite(PIN_STEP_3, LOW);
  digitalWrite(PIN_STEP_4, LOW);
}

void applyOutputs() {
  if (alarmState == "RED") {
    digitalWrite(PIN_LED_R, HIGH);
    digitalWrite(PIN_LED_G, LOW);
  } else if (alarmState == "AMBER") {
    digitalWrite(PIN_LED_R, HIGH);
    digitalWrite(PIN_LED_G, HIGH);
  } else {
    digitalWrite(PIN_LED_R, LOW);
    digitalWrite(PIN_LED_G, HIGH);
  }

  bool driveLevel = RELAY_ACTIVE_HIGH ? relayOn : !relayOn;
  digitalWrite(PIN_RELAY, driveLevel ? HIGH : LOW);
}

void stepWinchNonBlocking() {
  bool limitTripped = (digitalRead(PIN_LIMIT_BTN) == LOW);

  // HARDWARE SAFETY INTERLOCK: Never step downward when Hard-Hat Limit Switch is pressed!
  if (limitTripped && targetSteps > currentSteps) {
    targetSteps = currentSteps;
  }

  if (currentSteps == targetSteps) {
    setStepperCoilsOff();
    return;
  }

  unsigned long nowUs = micros();
  if (nowUs - lastStepMicros < 1250UL) { // ~800 half-steps/sec smooth travel
    return;
  }
  lastStepMicros = nowUs;

  if (targetSteps > currentSteps) {
    currentSteps++;
  } else {
    currentSteps--;
  }
  if (currentSteps < 0) currentSteps = 0;
  if (currentSteps > MAX_WINCH_STEPS) currentSteps = MAX_WINCH_STEPS;

  uint8_t phase = (uint8_t)(currentSteps & 0x07);
  digitalWrite(PIN_STEP_1, HALF_STEP_SEQ[phase][0]);
  digitalWrite(PIN_STEP_2, HALF_STEP_SEQ[phase][1]);
  digitalWrite(PIN_STEP_3, HALF_STEP_SEQ[phase][2]);
  digitalWrite(PIN_STEP_4, HALF_STEP_SEQ[phase][3]);
}

void pollSensors() {
  unsigned long nowMs = millis();
  int ballNow = digitalRead(PIN_BALL_SW);
  if (ballNow != lastBallLevel) {
    lastBallLevel = ballNow;
    tiltEdgesInWindow++;
  }
  if (nowMs - tiltWindowStartMs >= 2000UL) {
    reportedTiltHits = tiltEdgesInWindow / 2;
    tiltEdgesInWindow = 0;
    tiltWindowStartMs = nowMs;
  }

  if (!rfidPresent) return;
  if (rfid.PICC_IsNewCardPresent() && rfid.PICC_ReadCardSerial()) {
    String uid = "";
    for (byte i = 0; i < rfid.uid.size; i++) {
      if (rfid.uid.uidByte[i] < 0x10) uid += "0";
      uid += String(rfid.uid.uidByte[i], HEX);
    }
    uid.toUpperCase();
    pendingRfidUid = uid;
    tone(PIN_BUZZER, 1850, 90);
    rfid.PICC_HaltA();
    rfid.PCD_StopCrypto1();
  }
}

// Lightweight helper to extract numeric value from flat JSON key
bool extractNumber(const String &json, const char *key, float &outVal) {
  String token = String("\"") + key + "\":";
  int idx = json.indexOf(token);
  if (idx < 0) return false;
  int start = idx + token.length();
  while (start < (int)json.length() && json[start] == ' ') start++;
  int end = start;
  while (end < (int)json.length() &&
         (isDigit(json[end]) || json[end] == '.' || json[end] == '-')) {
    end++;
  }
  if (end == start) return false;
  outVal = json.substring(start, end).toFloat();
  return true;
}

bool extractString(const String &json, const char *key, String &outStr) {
  String token = String("\"") + key + "\":\"";
  int idx = json.indexOf(token);
  if (idx < 0) return false;
  int start = idx + token.length();
  int end = json.indexOf('"', start);
  if (end < 0) return false;
  outStr = json.substring(start, end);
  return true;
}

void handleJsonLine(const String &line) {
  lastHostCommandMs = millis();

  String cmd = "";
  extractString(line, "cmd", cmd);

  if (cmd == "HOME") {
    targetSteps = 0;
    headAngleDeg = 90;
    headServo.write(headAngleDeg);
    alarmState = "GREEN";
    relayOn = false;
    applyOutputs();
    tone(PIN_BUZZER, 1320, 80);
    return;
  }

  if (cmd == "PING") {
    return;
  }

  if (cmd == "SET") {
    float val = 0.0f;
    if (extractNumber(line, "anvil_pct", val)) {
      if (val < 0.0f) val = 0.0f;
      if (val > 100.0f) val = 100.0f;
      targetSteps = (long)((val / 100.0f) * (float)MAX_WINCH_STEPS);
    }
    if (extractNumber(line, "head_deg", val)) {
      int deg = constrain((int)val, 35, 145);
      if (abs(deg - headAngleDeg) >= 2) {
        headAngleDeg = deg;
        headServo.write(headAngleDeg);
      }
    }
    String newAlarm = "";
    if (extractString(line, "alarm", newAlarm)) {
      alarmState = newAlarm;
    }
    if (extractNumber(line, "relay", val)) {
      relayOn = ((int)val != 0);
    }
    if (extractNumber(line, "beep", val)) {
      int beepMode = (int)val;
      if (beepMode == 1) tone(PIN_BUZZER, 980, 70);
      else if (beepMode >= 2) tone(PIN_BUZZER, 1560, 180);
    }
    applyOutputs();
  }
}

void emitTelemetry() {
  bool limitHit = (digitalRead(PIN_LIMIT_BTN) == LOW);
  int ldrRaw = analogRead(PIN_LDR);
  int lm35Raw = analogRead(PIN_LM35);

  // Convert LM35 (10 mV / deg C @ 5.0V ADC); guard against floating unconnected pin
  float tempC = (lm35Raw * (5.0f / 1023.0f)) * 100.0f;
  if (tempC < 5.0f || tempC > 85.0f) {
    tempC = 26.5f;
  }

  float anvilPct = (100.0f * (float)currentSteps) / (float)MAX_WINCH_STEPS;

  Serial.print("{\"t\":\"STATE\",\"anvil_pct\":");
  Serial.print(anvilPct, 1);
  Serial.print(",\"head_deg\":");
  Serial.print(headAngleDeg);
  Serial.print(",\"limit_hit\":");
  Serial.print(limitHit ? 1 : 0);
  Serial.print(",\"tilt_hits\":");
  Serial.print(reportedTiltHits);
  Serial.print(",\"ldr\":");
  Serial.print(ldrRaw);
  Serial.print(",\"temp_c\":");
  Serial.print(tempC, 1);
  Serial.print(",\"alarm\":\"");
  Serial.print(alarmState);
  Serial.print("\",\"relay\":");
  Serial.print(relayOn ? 1 : 0);
  Serial.print(",\"rfid\":\"");
  Serial.print(pendingRfidUid);
  Serial.println("\"}");

  pendingRfidUid = "";
}

void setup() {
  Serial.begin(115200);

  pinMode(PIN_STEP_1, OUTPUT);
  pinMode(PIN_STEP_2, OUTPUT);
  pinMode(PIN_STEP_3, OUTPUT);
  pinMode(PIN_STEP_4, OUTPUT);
  setStepperCoilsOff();

  pinMode(PIN_RELAY, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_LED_R, OUTPUT);
  pinMode(PIN_LED_G, OUTPUT);

  pinMode(PIN_LIMIT_BTN, INPUT_PULLUP);
  pinMode(PIN_BALL_SW, INPUT_PULLUP);

  headServo.attach(PIN_SERVO);
  headServo.write(headAngleDeg);

  SPI.begin();
  rfid.PCD_Init();
  byte v = rfid.PCD_ReadRegister(rfid.VersionReg);
  rfidPresent = (v != 0x00 && v != 0xFF);

  applyOutputs();
  lastHostCommandMs = millis();
  tiltWindowStartMs = millis();
  tone(PIN_BUZZER, 1046, 80);
}

void loop() {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\n') {
      rxLine.trim();
      if (rxLine.startsWith("{")) {
        handleJsonLine(rxLine);
      }
      rxLine = "";
    } else if (rxLine.length() < 220) {
      rxLine += c;
    }
  }

  // DEADMAN WATCHDOG: If Linux crashes/reboots during rollback and stops pinging for >4.5s,
  // automatically retract the Foam Anvil back to safe 0% home!
  if (millis() - lastHostCommandMs > 4500UL && targetSteps > 0) {
    targetSteps = 0;
    alarmState = "AMBER";
    relayOn = false;
    applyOutputs();
  }

  pollSensors();
  stepWinchNonBlocking();

  if (millis() - lastTelemetryMs >= 100UL || pendingRfidUid.length() > 0) {
    lastTelemetryMs = millis();
    emitTelemetry();
  }
}
