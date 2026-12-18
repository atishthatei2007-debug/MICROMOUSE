#ifndef SIMULATION_MPU6050_LIGHT_H
#define SIMULATION_MPU6050_LIGHT_H

#include "Arduino.h"

class MPU6050 {
 public:
  explicit MPU6050(SimWire&) {}
  int begin() { return 0; }
  void calcGyroOffsets() {}
  void update() {}
  float getAngleZ() const { return 0.0f; }
};

#endif  // SIMULATION_MPU6050_LIGHT_H
