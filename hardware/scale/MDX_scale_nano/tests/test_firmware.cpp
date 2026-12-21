// Native logic regression. Stubs do not model AVR timing, memory or OLED.
#include <cassert>
#include <iostream>
#include "Arduino.h"
#include "EEPROM.h"
uint32_t fakeMs=0,adcWord=0,adcNext=0;
bool adcStuckHigh=false,adcStuckLow=false,buttonLow=false,clockHigh=false;
uint8_t pulses=0;
FakeSerial Serial;
FakeEEPROM EEPROM;
#include "../MDX_Scale_Nano_v1/MDX_Scale_Nano_v1.ino"
void send(const char*s){while(*s)Serial.in.push_back(*s++);serviceSerial();}
void fill(int32_t x,uint8_t n){for(int i=0;i<n;++i)samples[i]=x;}
void tick(uint32_t t){fakeMs=t;loop();}
int main(){
  // Empty EEPROM -> explicit tare/calibration only.
  setup(); assert(!cal.hasZero());assert(Serial.out=="OK,READY,2,nano\n");
  Serial.out.clear();send("STATUS\r\n");assert(Serial.out=="OK,STATUS,2,nano,UNCALIBRATED,,,,0,0.20\n");
  Serial.out.clear();send("CAL 50\n");assert(Serial.out=="ERR,Tare empty first\n");
  send("TARE\n"); assert(task==TARE);fill(-1000,12);finishCalibration();
  assert(cal.hasZero()&&!cal.calibrated());assert(cal.data.zero==-1000);
  send("CAL 50\n");fill(560533,12);finishCalibration();
  assert(cal.calibrated());assert(fabs(cal.data.factor-11230.66)<0.1);
  assert(cal.data.generation==2);
  ScaleCalibration restored;restored.load();assert(restored.data.generation==2);
  // Interrupted write must preserve the last valid slot.
  EEPROM.writesLeft=5;
  assert(!cal.save(5,11230.66,0,50));EEPROM.writesLeft=-1;
  restored.load();assert(restored.data.generation==2 && restored.data.zero==-1000);
  // Calibration rejected without overwriting the existing record.
  send("CAL 50\n");fill(-999,12);finishCalibration();assert(cal.data.generation==2);
  send("CAL 301\n");assert(task==NORMAL);
  // Data and two-second stability semantics.
  Serial.out.clear();send("READ\n");
  fill(560533,5);finishGroup(1000);assert(state==WARMING);
  assert(Serial.out.find("DATA,1,1000,560533,0,50.000,0.000,0.000,WARMING,-1000,")==0);
  fill(560533,5);finishGroup(1600);
  fill(560533,5);finishGroup(2200);
  fill(560533,5);finishGroup(2800);
  fill(560533,5);finishGroup(3400);assert(state==STABLE);
  fill(560533,5);samples[4]+=5000;finishGroup(4000);assert(state==UNSTABLE);
  fill(560533,5);finishGroup(6000);assert(state==WARMING);
  // A real fault invalidates weight immediately; no stale measurement.
  Serial.out.clear();send("READ\n");adcError(F("DT high"),6100);
  assert(Serial.out.find("DATA,2,6100,,,,,,INVALID,-1000,")==0);
  assert(Serial.out.find(",2,DT high\n")!=std::string::npos);
  // Explicit physical-button tare triggers once, not continually when held.
  fakeMs=6200;buttonLow=true;serviceButton(fakeMs);fakeMs+=41;serviceButton(fakeMs);
  assert(task==TARE);fill(-999,12);finishCalibration();assert(cal.data.generation==3);
  fakeMs+=500;serviceButton(fakeMs);assert(task==NORMAL);
  // Reboot uses latest persisted tare (never resets zero).
  restored.load();assert(restored.data.generation==3 && restored.data.zero==-999);
  // Corrupt latest, fall back to older committed slot.
  EEPROM.bytes[0]^=1;restored.load();assert(restored.data.generation==2);
  // Signed ADC extraction, saturation and stuck-low detection.
  pulses=0;clockHigh=false;adcWord=0xFF0000;adcNext=0;int32_t rawValue;
  assert(adc.ready());assert(adc.read(rawValue)==nullptr && rawValue==-65536);
  pulses=0;adcWord=0x7fffff;assert(adc.read(rawValue)!=nullptr);
  pulses=0;adcStuckLow=true;assert(adc.read(rawValue)!=nullptr);
  std::cout<<"Nano native firmware logic checks passed\n";
}
