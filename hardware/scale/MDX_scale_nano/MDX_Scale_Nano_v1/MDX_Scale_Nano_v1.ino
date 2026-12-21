// MDX V2 scale protocol for the ATmega328P Nano / WS300.
// No automatic tare. USB command server and local display run concurrently.
#include <Arduino.h>
#include <U8g2lib.h>
#include <stdlib.h>
#include <ctype.h>
#include "HX711_ADC.h"
#include "ScaleCalibration.h"

U8G2_SSD1306_128X64_NONAME_1_HW_I2C oled(U8G2_R0,U8X8_PIN_NONE);
HX711_ADC adc;
ScaleCalibration cal;
constexpr uint8_t TARE_PIN=2;
constexpr float STABLE_KG=0.2f;
constexpr float CAPACITY_KG=300.0f;

enum State : uint8_t { WARMING, STABLE, UNSTABLE, INVALID, UNCALIBRATED };
enum Task : uint8_t { NORMAL, TARE, CAL };
void startTask(Task t,bool viaSerial,float ref);
State state= WARMING;
Task task=NORMAL;
const __FlashStringHelper *fault=nullptr;
const __FlashStringHelper *notice=nullptr;
uint32_t noticeAt=0;
struct History {uint32_t t; int32_t lo,hi;};
History hist[12];
uint8_t histCount=0;
int32_t samples[12], raw=0;
uint32_t span=0, seq=0, sampleAt=0, groupAt=0, lastADC=0, recoveryAt=0;
float kg=0, noise=0, windowKg=0, referenceKg=0;
uint8_t count=0;
bool discard=true, pendingRead=false, serialCal=false, recovering=false;
uint32_t taskAt=0, displayAt=0;
char command[48];
uint8_t commandLen=0;
bool overflow=false;
bool buttonRaw=HIGH, buttonStable=HIGH;
uint32_t buttonAt=0;

const __FlashStringHelper *stateText() {
  switch(state) {
    case STABLE:return F("STABLE");
    case UNSTABLE:return F("UNSTABLE");
    case INVALID:return F("INVALID");
    case UNCALIBRATED:return F("UNCALIBRATED");
    default:return F("WARMING");
  }
}
void comma(){Serial.write(',');}
void printFactor(){if(cal.calibrated()) Serial.print(cal.data.factor,6);}
void printZero(){if(cal.hasZero()) Serial.print(cal.data.zero);}
void printStatus(){
  Serial.print(F("OK,STATUS,2,nano,"));
  Serial.print(cal.calibrated()?F("CALIBRATED"):F("UNCALIBRATED"));
  comma();printZero();comma();printFactor();comma();
  if(cal.calibrated())Serial.print(cal.data.referenceKg,3);
  comma();Serial.print(cal.data.generation);comma();Serial.println(STABLE_KG,2);
}
void emitData(){
  Serial.print(F("DATA,"));Serial.print(++seq);comma();Serial.print(sampleAt);
  comma();if(state!=INVALID)Serial.print(raw);
  comma();if(state!=INVALID)Serial.print(span);
  bool usable=cal.calibrated() && state!=INVALID && state!=UNCALIBRATED;
  comma();if(usable)Serial.print(kg,3);
  comma();if(usable)Serial.print(noise,3);
  comma();if(usable)Serial.print(windowKg,3);
  comma();Serial.print(stateText());comma();printZero();comma();printFactor();
  comma();Serial.print(cal.data.generation);comma();
  if(fault)Serial.print(fault);
  Serial.println();
  pendingRead=false;
}
void resetGroup(uint32_t now){count=0;discard=true;groupAt=now;}
void clearHistory(){histCount=0;}
void errorReply(const __FlashStringHelper *msg){
  Serial.print(F("ERR,"));Serial.println(msg);
}
void finishTask(const __FlashStringHelper *err){
  if(err) {
    if(serialCal)errorReply(err);
    notice=err;
  } else {
    notice= task==TARE ? F("Tare saved") : F("Cal saved");
    if(serialCal) {
      if(task==TARE) {
        Serial.print(F("OK,TARE,"));Serial.print(cal.data.zero);
        comma();Serial.print(cal.data.tareNoise);
      } else {
        Serial.print(F("OK,CAL,"));printFactor();comma();Serial.print(cal.data.referenceKg,3);
      }
      comma();Serial.println(cal.data.generation);
    }
  }
  noticeAt=millis(); task=NORMAL;serialCal=false;
  clearHistory();resetGroup(noticeAt);
  state=cal.calibrated()?WARMING:UNCALIBRATED;
  // Do not expose the pre-calibration mass while awaiting a fresh group.
  fault=nullptr; sampleAt=0;
}
void adcError(const __FlashStringHelper *msg,uint32_t now){
  if(task!=NORMAL)finishTask(msg);
  state=INVALID;fault=msg;sampleAt=now;clearHistory();
  if(pendingRead)emitData();
  resetGroup(now);adc.reset();recovering=true;recoveryAt=now;
}
void sortSamples(uint8_t n){
  for(uint8_t i=1;i<n;++i){
    int32_t x=samples[i];uint8_t j=i;
    while(j && samples[j-1]>x){samples[j]=samples[j-1];--j;}
    samples[j]=x;
  }
}
void dropOldest(){
  --histCount;
  for(uint8_t i=0;i<histCount;++i)hist[i]=hist[i+1];
}
void finishGroup(uint32_t now){
  sortSamples(5);
  raw=samples[2];span=(uint32_t)(samples[4]-samples[0]);
  sampleAt=now;fault=nullptr;
  if(!cal.calibrated())state=UNCALIBRATED;
  else {
    kg=(raw-cal.data.zero)/cal.data.factor;
    noise=span/fabs(cal.data.factor);
    if(!isfinite(kg) || kg>CAPACITY_KG){
      state=INVALID;fault=F("Over capacity");clearHistory();
    } else {
      if(histCount && now-hist[histCount-1].t>1500)clearHistory();
      if(histCount==12)dropOldest();
      hist[histCount++]={now,samples[0],samples[4]};
      while(histCount>1 && now-hist[1].t>=2000)dropOldest();
      int32_t lo=samples[0],hi=samples[4];
      for(uint8_t i=0;i<histCount;++i){if(hist[i].lo<lo)lo=hist[i].lo;if(hist[i].hi>hi)hi=hist[i].hi;}
      windowKg=(hi-lo)/fabs(cal.data.factor);
      state=WARMING;
      if(histCount>=3 && now-hist[0].t>=2000)
        state=windowKg<=STABLE_KG?STABLE:UNSTABLE;
    }
  }
  if(pendingRead)emitData();
  resetGroup(now);
}
void finishCalibration(){
  sortSamples(12);
  int32_t sum=0; // Eight signed 24-bit samples fit in int32_t.
  for(uint8_t i=2;i<10;++i)sum+=samples[i];
  int32_t centre=sum/8;
  if(sum<0 && sum%8) --centre; // Match MicroPython floor division.
  uint32_t s=samples[11]-samples[0];
  if(task==TARE){
    if(cal.calibrated() && s/fabs(cal.data.factor)>STABLE_KG){finishTask(F("Unstable tare"));return;}
    if(!cal.save(centre,cal.data.factor,s,cal.data.referenceKg)){finishTask(F("Save failed"));return;}
  } else {
    int32_t delta=centre-cal.data.zero;
    uint32_t n=max(1UL,max((unsigned long)s,(unsigned long)cal.data.tareNoise));
    if((uint32_t)labs(delta)<=10UL*n){finishTask(F("Small/unstable change"));return;}
    float k=delta/referenceKg;
    if(!isfinite(k) || fabs(k)<0.000001f || fabs(k)>1e9f ||
       n/fabs(k)>STABLE_KG){finishTask(F("Unstable/invalid calibration"));return;}
    if(!cal.save(cal.data.zero,k,cal.data.tareNoise,referenceKg)){finishTask(F("Save failed"));return;}
  }
  finishTask(nullptr);
}
void startTask(Task t,bool viaSerial,float ref){
  if(task!=NORMAL || pendingRead){if(viaSerial)errorReply(F("Busy"));return;}
  task=t; serialCal=viaSerial; referenceKg=ref; taskAt=millis();
  clearHistory();resetGroup(taskAt);notice=nullptr;
}
void serviceADC(uint32_t now){
  if(recovering){
    if(now-recoveryAt<500)return;
    recovering=false;lastADC=now;resetGroup(now);
  }
  if(task==NORMAL && count==5){
    if(now-groupAt>=250)finishGroup(now);
    return;
  }
  if(!adc.ready()){
    if(now-lastADC>=1000)adcError(F("DT high"),now);
    return;
  }
  int32_t x;
  const __FlashStringHelper *err=adc.read(x);
  lastADC=now;
  if(err){adcError(err,now);return;}
  if(task!=NORMAL && now-taskAt<450)return;
  if(discard){discard=false;return;}
  samples[count++]=x;
  if(task!=NORMAL && count==12)finishCalibration();
  else if(task==NORMAL && count==5 && now-groupAt>=250)finishGroup(now);
}
void runCommand(){
  char *p=command;
  while(*p && isspace((unsigned char)*p))++p;
  char *end=p+strlen(p);
  while(end>p && isspace((unsigned char)end[-1]))*--end=0;
  for(char *q=p;*q;++q)*q=toupper((unsigned char)*q);
  if(!*p)return;
  if(!strcmp(p,"STATUS")){printStatus();return;}
  if(!strcmp(p,"EXIT")){pendingRead=false;Serial.println(F("OK,EXIT"));return;}
  if(task!=NORMAL || pendingRead){errorReply(F("Busy"));return;}
  if(!strcmp(p,"READ")){
    pendingRead=true;
    // Complete a fresh group, never return an old buffered weight.
    if(state==INVALID && recovering){sampleAt=millis();emitData();}
    else resetGroup(millis());
  } else if(!strcmp(p,"TARE"))startTask(TARE,true,0);
  else if(!strncmp(p,"CAL ",4)){
    char *tail;float ref=strtod(p+4,&tail);
    if(tail==p+4 || *tail || !isfinite(ref) || ref<=0 || ref>CAPACITY_KG)
      errorReply(F("Reference must be 0-300 kg"));
    else if(!cal.hasZero())errorReply(F("Tare empty first"));
    else startTask(CAL,true,ref);
  } else errorReply(F("Unknown command"));
}
void serviceSerial(){
  while(Serial.available()){
    char c=Serial.read();
    if(c==3){commandLen=0;overflow=false;pendingRead=false;continue;}
    if(c=='\n'||c=='\r'){
      if(overflow)errorReply(F("Command too long"));
      else if(commandLen){command[commandLen]=0;runCommand();}
      commandLen=0;overflow=false;
    } else if(!overflow){
      if(commandLen<sizeof(command)-1)command[commandLen++]=c;
      else overflow=true;
    }
  }
}
void serviceButton(uint32_t now){
  bool b=digitalRead(TARE_PIN);
  if(b!=buttonRaw){buttonRaw=b;buttonAt=now;}
  if(b!=buttonStable && now-buttonAt>=40){
    buttonStable=b;
    if(!b)startTask(TARE,false,0);
  }
}
void drawDisplay(uint32_t now){
  if(now-displayAt<330)return;
  displayAt=now;
  char weight[12]="----";
  const __FlashStringHelper *label=stateText();
  if(task!=NORMAL)label=task==TARE?F("Taring..."):F("Calibrating...");
  else if(state==INVALID)label=fault?fault:F("ADC ERROR");
  else if(!cal.calibrated())label=F("UNCALIBRATED");
  else if(sampleAt && kg>=-999.9f && kg<=CAPACITY_KG){
    dtostrf(fabs(kg)<0.05f?0:kg,1,1,weight);
    label=state==STABLE?F("kg  STABLE"):state==UNSTABLE?F("kg UNSTABLE"):F("kg WARMING");
  }
  if(notice && now-noticeAt<2000 && state!=INVALID)label=notice;
  char line[26];
  strncpy_P(line,reinterpret_cast<PGM_P>(label),sizeof(line)-1);line[sizeof(line)-1]=0;
  oled.firstPage();
  do {
    oled.setFont(u8g2_font_logisoso38_tn);
    int16_t w=oled.getStrWidth(weight);
    if(w>128){oled.setFont(u8g2_font_logisoso24_tn);w=oled.getStrWidth(weight);}
    oled.drawStr(max(0,(128-w)/2),39,weight);
    oled.setFont(u8g2_font_6x10_tr);
    oled.drawStr(0,59,line);
  } while(oled.nextPage());
}
void setup(){
  pinMode(TARE_PIN,INPUT_PULLUP);
  buttonRaw=buttonStable=digitalRead(TARE_PIN); // held at boot never tares
  Serial.begin(115200);
  cal.load();adc.begin();adc.reset();
  oled.begin();
  oled.setBusClock(400000);
  uint32_t now=millis();recovering=true;recoveryAt=now;lastADC=now;resetGroup(now);
  state=cal.calibrated()?WARMING:UNCALIBRATED;
  Serial.println(F("OK,READY,2,nano"));
}
void loop(){
  uint32_t now=millis();
  serviceSerial();serviceButton(now);serviceADC(now);drawDisplay(now);
}
