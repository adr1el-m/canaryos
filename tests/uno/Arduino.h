// Minimal host shim for the production sketch. Does not model motor torque or wiring.
#pragma once
#include <algorithm>
using std::min;
using std::max;
using byte = unsigned char;
enum {LOW, HIGH, INPUT_PULLUP, OUTPUT, A0=14, A1, A2, A3, A4, A5};
#define F(x) x
int pins[20];
unsigned long clock_ms;
unsigned long millis() {return clock_ms;}
unsigned long micros() {return clock_ms * 1000;}
int digitalRead(byte pin) {return pins[pin];}
void digitalWrite(byte pin, int state) {pins[pin] = state;}
int analogRead(byte) {return 0;}
void pinMode(byte, byte) {}
struct Port {
  void begin(int) {}
  int available() {return 0;}
  char read() {return 0;}
  template<class... Args> void print(Args...) {}
  void println(char) {}
} Serial;
