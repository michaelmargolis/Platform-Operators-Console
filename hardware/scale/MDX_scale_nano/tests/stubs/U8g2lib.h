#pragma once
#define U8G2_R0 0
#define U8X8_PIN_NONE 0
static const int u8g2_font_logisoso38_tn=0,u8g2_font_logisoso24_tn=1,u8g2_font_6x10_tr=2;
struct U8G2_SSD1306_128X64_NONAME_1_HW_I2C{
  U8G2_SSD1306_128X64_NONAME_1_HW_I2C(int,int){}
  void begin(){} void setBusClock(unsigned long){} void firstPage(){}
  bool nextPage(){return false;} void setFont(int){}
  int getStrWidth(const char*s){return strlen(s)*20;}
  void drawStr(int,int,const char*){}
};
