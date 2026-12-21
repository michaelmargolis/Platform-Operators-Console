#pragma once
#include <cstring>
#include <cstdint>
struct FakeEEPROM {
  uint8_t bytes[1024];
  int writesLeft=-1;
  FakeEEPROM(){memset(bytes,255,sizeof(bytes));}
  template<class T>void get(int address,T &r){memcpy(&r,bytes+address,sizeof(r));}
  void update(int address,uint8_t value){if(writesLeft==0)return;if(writesLeft>0)--writesLeft;bytes[address]=value;}
};
extern FakeEEPROM EEPROM;
