#pragma once
#include <Arduino.h>
#include <EEPROM.h>
#include <math.h>
#include <stddef.h>

// EEPROM records are private to this scale. Commit marker is written last.
struct __attribute__((packed)) CalibrationRecord {
  uint8_t commit;
  uint8_t version;
  uint32_t generation;
  int32_t zero;
  float factor;
  uint32_t tareNoise;
  float referenceKg;
  uint16_t checksum;
};

class ScaleCalibration {
  static constexpr uint8_t MARK = 0xA5;
  int8_t slot = -1;
  static uint16_t checksum(const CalibrationRecord &r) {
    const uint8_t *p = reinterpret_cast<const uint8_t*>(&r);
    uint16_t crc = 0xffff;
    for (uint8_t i=1; i<offsetof(CalibrationRecord,checksum); ++i) {
      crc ^= (uint16_t)p[i] << 8;
      for (uint8_t j=0; j<8; ++j)
        crc = (crc & 0x8000) ? (crc << 1)^0x1021 : crc << 1;
    }
    return crc;
  }
  static bool valid(const CalibrationRecord &r) {
    return r.commit==MARK && r.version==2 && r.generation &&
      r.zero>-8388608L && r.zero<8388607L && r.tareNoise<=16777215UL &&
      ((r.factor==0 && r.referenceKg==0) ||
       (isfinite(r.factor) && fabs(r.factor)>=0.000001f &&
        fabs(r.factor)<=1e9f && r.referenceKg>0 && r.referenceKg<=300)) &&
      checksum(r)==r.checksum;
  }
public:
  CalibrationRecord data = {};
  bool hasZero() const { return data.generation != 0; }
  bool calibrated() const { return hasZero() && data.factor != 0; }
  void load() {
    data = {}; slot = -1;
    for (uint8_t i=0;i<2;++i) {
      CalibrationRecord r;
      EEPROM.get(i*sizeof(r),r);
      if (valid(r) && (!hasZero() || r.generation>data.generation)) {
        data=r; slot=i;
      }
    }
  }
  bool save(int32_t zero, float factor, uint32_t noise, float reference) {
    if (data.generation==0xffffffffUL) return false;
    CalibrationRecord r = {MARK,2,data.generation+1,zero,factor,noise,reference,0};
    r.checksum=checksum(r);
    if (!valid(r)) return false;
    uint8_t next = slot==0 ? 1 : 0;
    int address=next*sizeof(r);
    EEPROM.update(address,0);
    const uint8_t *p=reinterpret_cast<const uint8_t*>(&r);
    for (uint8_t i=1;i<sizeof(r);++i) EEPROM.update(address+i,p[i]);
    EEPROM.update(address,MARK);
    CalibrationRecord check;
    EEPROM.get(address,check);
    if (!valid(check) || memcmp(&check,&r,sizeof(r))) return false;
    data=r;slot=next;
    return true;
  }
};
