#include "../shared/Headers/IR_Sensors.h"
#include "../shared/Headers/Profile.h"
#include "SimulationHAL.h"

// Virtual sensor implementations backed by MMS simulator wall queries.
// The firmware's flood-fill and wall-update logic reads walls through these
// functions without any hardware IR ADC or analog lookup dependencies.

bool wallFront() {
  return hal_wallFront(1);
}

bool wallLeft() {
  return hal_wallLeft(1);
}

bool wallRight() {
  return hal_wallRight(1);
}

bool wallBack() {
  return hal_wallBack(1);
}

int WallError(int, int, int) {
  return 0;
}

int minError(int, int, int) {
  return 0;
}

int getDist(int pin) {
  if (pin == sensorFrontPin) {
    return wallFront() ? 35 : 120;
  }
  if (pin == sensorRightPin) {
    return wallRight() ? wallSensorInitialRight : 120;
  }
  if (pin == sensorLeftPin) {
    return wallLeft() ? wallSensorInitialLeft : 120;
  }
  return 120;
}

int lookupTable[431] = {0};
