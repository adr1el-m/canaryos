// Barnaby / Uno R3, protocol 2. Read docs/bench.md BEFORE connecting motor power.
// 0 = bench only. Set a measured stroke in half-steps after the unloaded tests.
#ifndef TRAVEL_STEPS
#define TRAVEL_STEPS 0
#endif
#ifndef USE_HEAD
#define USE_HEAD 0
#endif
#if USE_HEAD
#include <Servo.h>
Servo head;
#endif
#include <Arduino.h>
#include <string.h>
#include <stdlib.h>

static_assert(TRAVEL_STEPS >= 0 && TRAVEL_STEPS <= 12000, "invalid stroke");
const byte HOLD_PIN = 7, TOP_PIN = 8, LOWER_PIN = A4, BALL_PIN = A5;
const byte RED_PIN = A2, GREEN_PIN = A3;
const byte phases[] = {1,3,2,6,4,12,8,9};
const int stroke = TRAVEL_STEPS;
bool ballDown = false, limitLatched = false;
const unsigned long STEP_US = 2000;
int position = 0, target = 0, peak = 0, jog = 0, backoff = 0;
bool home = false, lower = false, held = false, returning = false;
bool ready = false, locked = true, topCleared = false, fault = false, alarm = false;
unsigned long lastCommand, lastStep, lastReport, lastBall, buttonChange, windowStart;
byte hits = 0, countHits = 0, headAngle = 90;
bool lastHeld = false;
char line[96];
byte used = 0;
bool overflow = false;

void coils(byte mask) {
  for (byte i=0; i<4; i++) digitalWrite(2+i, (mask >> i) & 1);
}
void halt() {
  fault = locked = true;
  returning = false;
  target = position;
  coils(0);
}
void retract() {
  locked = true;
  target = 0;
  if (position > 0 && !fault) returning = true;
}
void inputs() {
  home = digitalRead(TOP_PIN) == LOW;     // NO to ground
  lower = digitalRead(LOWER_PIN) == HIGH; // NC to ground, open = stop
  bool pressed = digitalRead(HOLD_PIN) == LOW;
  if (pressed != lastHeld) {
    lastHeld = pressed;
    buttonChange = millis();
  }
  held = pressed && millis() - buttonChange > 40;
  if (home && lower) halt();
  if (!pressed) {
    if (position || target) retract();
    else if (home && !fault && !lower && millis() - buttonChange > 50) {
      locked = false;
      ready = true;
    }
  }
  if (lower) limitLatched = true;
  if (lower || (stroke && millis() - lastCommand > 800 && (position || target))) retract();
  if (!home && position > 0) topCleared = true;
  if (position == 0 && !home && !returning) ready = false;
  if (home && topCleared && !returning && position > 0) halt();
  if (home && position > 64 && !topCleared) halt();
  bool ball = digitalRead(BALL_PIN) == LOW;
  if (ball && !ballDown && millis() - lastBall > 80) {
    if (countHits < 250) countHits++;
    lastBall = millis();
  }
  ballDown = ball;
  if (millis() - windowStart >= 2000) {
    hits = countHits;
    countHits = 0;
    windowStart = millis();
  }
  digitalWrite(RED_PIN, fault || lower || alarm);
  digitalWrite(GREEN_PIN, home && !fault && !lower && !alarm);
}
void moveWinch() {
  if (fault) return;
  if (returning && home) {
    position = target = backoff = 0;
    topCleared = returning = false;
    coils(0);
    return;
  }
  if (!returning && (position >= target || lower || !held || locked || !ready)) {
    if (!position) coils(0);
    return;
  }
  if (micros() - lastStep < STEP_US) return;
  lastStep = micros();
  if (returning) {
    if (position > 0) position--;
    else if (++backoff > 32) { halt(); return; }
  } else {
    if (!position) peak = 0;
    position++;
    peak = max(position, peak);
  }
  coils(phases[(position - backoff) & 7]);
}
void handleLine() {
  // The Pi emits compact, fixed-order JSON. Reject partial and unrelated lines.
  if (!strcmp(line, "{\"cmd\":\"HOME\"}")) {
    if (stroke) { retract(); alarm = false; }
    return;
  }
  if (!stroke && !strncmp(line, "JOG ", 4) && home && !held && !fault) {
    char *end;
    long n = strtol(line+4, &end, 10);
    jog = (!*end && n >= 1 && n <= 12000) ? n : 0;
    return;
  }
  const char prefix[] = "{\"cmd\":\"SET\",\"pct\":";
  if (!stroke || strncmp(line, prefix, sizeof(prefix)-1)) return;
  char *start = line + sizeof(prefix)-1, *end;
  long pct = strtol(start, &end, 10);
  if (start == end || strncmp(end, ",\"head\":", 8)) return;
  start = end+8;
  long angle = strtol(start, &end, 10);
  if (start == end || strncmp(end, ",\"red\":", 7)) return;
  start = end+7;
  long red = strtol(start, &end, 10);
  if (start == end || strcmp(end, "}") ||
       pct < 0 || pct > 92 || angle < 35 || angle > 145) return;
  lastCommand = millis();
  alarm = red != 0;
  if (pct == 0) { if (position || target) retract(); }
  else if (ready && held && !locked && !lower && !returning && !fault)
    target = min((long)stroke * pct / 100, (long)stroke * 87 / 100);
#if USE_HEAD
  if (!fault && !lower) {
    headAngle = constrain(angle, 60, 120);
    head.write(headAngle);
  }
#endif
}
void report() {
  Serial.print(F("{\"t\":\"STATE\",\"protocol\":2,\"steps\":"));
  Serial.print(position);
  Serial.print(F(",\"stroke\":")); Serial.print(stroke);
  Serial.print(F(",\"peak\":")); Serial.print(peak);
  Serial.print(F(",\"home\":")); Serial.print(home);
  Serial.print(F(",\"armed\":")); Serial.print(held && ready && !locked);
  Serial.print(F(",\"fault\":")); Serial.print(fault);
  Serial.print(F(",\"limit_hit\":")); Serial.print(lower || limitLatched);
  Serial.print(F(",\"head_deg\":")); Serial.print(headAngle);
  Serial.print(F(",\"tilt_hits\":")); Serial.print(hits);
  Serial.print(F(",\"ldr\":")); Serial.print(analogRead(A0));
  Serial.print(F(",\"temp_c\":")); Serial.print(analogRead(A1)*500.0/1023.0,1);
  Serial.println('}');
  limitLatched = false;
}
void setup() {
  for (byte pin=2; pin<=5; pin++) pinMode(pin, OUTPUT);
  coils(0);
  pinMode(HOLD_PIN, INPUT_PULLUP);
  pinMode(TOP_PIN, INPUT_PULLUP);
  pinMode(LOWER_PIN, INPUT_PULLUP);
  pinMode(BALL_PIN, INPUT_PULLUP);
  pinMode(RED_PIN, OUTPUT);
  pinMode(GREEN_PIN, OUTPUT);
  Serial.begin(115200);
#if USE_HEAD
  head.attach(6);
  head.write(90);
#endif
}
void loop() {
  inputs();
  if (Serial.available()) {
    char c = Serial.read();
    if (c == '\n') {
      line[used] = 0;
      if (!overflow) handleLine();
      used = 0;
      overflow = false;
    } else if (c != '\r') {
      if (used < sizeof(line)-1) line[used++] = c;
      else overflow = true;
    }
  }
  if (!stroke && jog && ready && held && !locked && home && !lower && !fault) {
    target = jog;
    jog = 0;
  }
  moveWinch();
  if (millis()-lastReport >= 100) {
    lastReport = millis();
    report();
  }
}
