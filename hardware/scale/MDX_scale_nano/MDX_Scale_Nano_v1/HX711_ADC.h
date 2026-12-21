#pragma once
#include <Arduino.h>
#include <util/atomic.h>

class HX711_ADC {
public:
  static constexpr uint8_t DATA = 3, CLOCK = 4;
  void begin() {
    pinMode(DATA, INPUT_PULLUP);
    digitalWrite(CLOCK, LOW);
    pinMode(CLOCK, OUTPUT);
  }
  bool ready() { return digitalRead(DATA) == LOW; }
  // Call only when ready. Protect SCK-high time from ISR latency.
  const __FlashStringHelper *read(int32_t &out) {
    uint32_t n = 0;
    bool high;
    ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
      for (uint8_t i=0; i<24; ++i) {
        digitalWrite(CLOCK,HIGH);
        delayMicroseconds(1);
        digitalWrite(CLOCK,LOW);
        n = (n << 1) | digitalRead(DATA);
      }
      digitalWrite(CLOCK,HIGH);
      delayMicroseconds(1);
      digitalWrite(CLOCK,LOW);
      delayMicroseconds(1);
      high = digitalRead(DATA);
    }
    if (!high) return F("DT stuck low");
    if (n==0x800000UL || n==0x7fffffUL) return F("ADC saturated");
    out = (n & 0x800000UL) ? (int32_t)n-0x1000000L : (int32_t)n;
    return nullptr;
  }
  void reset() {
    digitalWrite(CLOCK,HIGH);
    delayMicroseconds(100);
    digitalWrite(CLOCK,LOW);
  }
};
