#ifndef SIMULATION_ARDUINO_H
#define SIMULATION_ARDUINO_H

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

typedef uint8_t byte;
typedef bool boolean;

#define HIGH 1
#define LOW 0
#define INPUT 0
#define OUTPUT 1
#define INPUT_PULLUP 2
#define CHANGE 1
#define FALLING 2
#define LED_BUILTIN 25

#ifndef F
#define F(x) x
#endif

template <typename T>
inline T constrain(T val, T lo, T hi) {
  return (val < lo) ? lo : ((val > hi) ? hi : val);
}

using std::abs;
using std::max;
using std::min;

inline void delay(unsigned long) {}
inline unsigned long millis() { return 0; }
inline unsigned long micros() { return 0; }
inline void pinMode(int, int) {}
inline void digitalWrite(int, int) {}
inline int digitalRead(int) { return 0; }
inline int analogRead(int) { return 500; }
inline void analogWrite(int, int) {}
inline int digitalPinToInterrupt(int p) { return p; }
inline void attachInterrupt(int, void (*)(), int) {}

class SimSerial {
 public:
  void begin(unsigned long) {}
  void print(const char* s) {
    if (s) std::fprintf(stderr, "%s", s);
  }
  void print(int v) { std::fprintf(stderr, "%d", v); }
  void print(long v) { std::fprintf(stderr, "%ld", v); }
  void print(double v) { std::fprintf(stderr, "%g", v); }
  void print(char c) { std::fprintf(stderr, "%c", c); }
  void println(const char* s = "") {
    std::fprintf(stderr, "%s\n", s ? s : "");
    std::fflush(stderr);
  }
  void println(int v) {
    std::fprintf(stderr, "%d\n", v);
    std::fflush(stderr);
  }
  void println(char c) {
    std::fprintf(stderr, "%c\n", c);
    std::fflush(stderr);
  }
};

extern SimSerial Serial;

class SimWire {
 public:
  void setSDA(int) {}
  void setSCL(int) {}
  void begin() {}
};

extern SimWire Wire;

#endif  // SIMULATION_ARDUINO_H
