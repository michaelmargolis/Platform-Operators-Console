#pragma once
#include <cstdint>
#include <cstring>
#include <cstdio>
#include <cstdlib>
#include <cmath>
#include <sstream>
#include <iomanip>
#include <string>
#include <deque>
#include <algorithm>
using std::isfinite;
using std::fabs;
#define HIGH 1
#define LOW 0
#define INPUT_PULLUP 2
#define OUTPUT 1
#define F(s) reinterpret_cast<const __FlashStringHelper*>(s)
struct __FlashStringHelper {};
using PGM_P=const char*;
#define strncpy_P strncpy
#define max(a,b) ((a)>(b)?(a):(b))
extern uint32_t fakeMs;
extern uint32_t adcWord;
extern bool adcStuckHigh,adcStuckLow,buttonLow;
extern uint8_t pulses;
extern bool clockHigh;
extern uint32_t adcNext;
inline uint32_t millis(){return fakeMs;}
inline void delayMicroseconds(unsigned int){}
inline void pinMode(uint8_t,uint8_t){}
inline void digitalWrite(uint8_t pin,bool level){
  if(pin!=4)return;
  if(level&&!clockHigh)++pulses;
  if(!level && clockHigh && pulses>=25)adcNext=fakeMs+100;
  clockHigh=level;
}
inline int digitalRead(uint8_t pin){
  if(pin==2)return buttonLow?0:1;
  if(adcStuckHigh)return 1;
  if(adcStuckLow)return 0;
  if(pulses==25){pulses=0;return 1;}
  if(pulses>0 && pulses<25)return (adcWord>>(24-pulses))&1;
  return fakeMs>=adcNext?0:1;
}
inline char* dtostrf(double x,signed char w,unsigned char p,char* s){sprintf(s,"%*.*f",w,p,x);return s;}
struct FakeSerial {
  std::string out;std::deque<char> in;
  void begin(int){}
  int available(){return in.size();}
  int read(){char c=in.front();in.pop_front();return c;}
  void write(char c){out+=c;}
  void print(const __FlashStringHelper *s){out+=reinterpret_cast<const char*>(s);}
  void print(const char*s){out+=s;}
  template<class T> void print(T x){out+=std::to_string(x);}
  void print(float x,int digits){std::ostringstream s;s<<std::fixed<<std::setprecision(digits)<<x;out+=s.str();}
  void println(){out+='\n';}
  template<class T>void println(T x){print(x);println();}
  void println(float x,int p){print(x,p);println();}
};
extern FakeSerial Serial;
