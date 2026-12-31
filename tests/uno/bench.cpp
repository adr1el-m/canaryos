#include <cassert>
#include "../../firmware/arduino_uno_canary/arduino_uno_canary.ino"

void advance(int ms) {
  while(ms-- > 0) { ++clock_ms; loop(); }
}
void send(const char* command) {
  strcpy(line, command);
  handleLine();
}
const char* down = "{\"cmd\":\"SET\",\"pct\":92,\"head\":90,\"red\":1}";
void arm() {
  pins[HOLD_PIN] = HIGH;
  pins[TOP_PIN] = LOW;
  pins[LOWER_PIN] = LOW;
  advance(75);
  send(down);
  assert(target == 0);
  send("JOG 64");
  pins[HOLD_PIN] = LOW;
  advance(50);
  if (stroke) {
    assert(!target && !jog);
    send(down);
    assert(target == stroke * 87L / 100);
  } else {
    assert(target == 64 && !jog);
  }
  advance(20);
  pins[TOP_PIN] = HIGH;
  advance(50);
  assert(position > 0 && !fault);
}
int main() {
  setup();
  arm();
  pins[LOWER_PIN] = HIGH;
  advance(5);
  assert(returning && locked && !target);
  pins[LOWER_PIN] = LOW;
  send(down);
  assert(!target);
  while (position > 1) advance(1);
  pins[TOP_PIN] = LOW;
  advance(5);
  assert(!position && !fault && !returning);
  arm();
  pins[HOLD_PIN] = HIGH;
  advance(5);
  assert(returning && locked);
  while (position > 1) advance(1);
  pins[TOP_PIN] = LOW;
  advance(10);
  arm();
  if (stroke) {
    advance(740);
    assert(returning && locked);
  } else {
    advance(250);
    assert(position == 64);
    pins[HOLD_PIN] = HIGH;
  }
  advance(2000); // broken home contact
  assert(fault && locked);
  send(down);
  advance(10);
  assert(!position);
}
