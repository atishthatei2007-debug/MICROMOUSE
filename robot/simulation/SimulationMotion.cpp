#include "../shared/Headers/Motion_Planner.h"
#include "../shared/Headers/IR_Sensors.h"
#include "../shared/Headers/Int_Vector.h"
#include "../shared/Headers/Profile.h"
#include "SimulationHAL.h"

// Virtual motion implementations for simulation mode.
// Every turn and forward move delegates directly to the MMS protocol and
// populates rightValues / leftValues with deterministic substep IR readings
// across the departure and destination cell halves so IntVector::analyzeWallPresence()
// evaluates the original 60%-90% travel window faithfully.

void handleEncoderA() {}
void handleEncoderB() {}

static int deterministicIrSample(bool wallPresent, int substepIdx, int totalSubsteps, bool wallOtherHalf) {
  // Deterministic IR distance profile calibrated around Profile.cpp thresholds:
  // wallSensorInitial = 26 (< threshold 50), open passage = 120 (> threshold 50).
  int base = wallPresent ? wallSensorInitialRight : 120;
  // Mild deterministic curve near the cell boundary (substeps 8..11) when transitioning
  // between wall and open passage, keeping 60%-90% samples strictly on the right side of 50.
  int mid = totalSubsteps / 2;
  int distFromBoundary = substepIdx >= mid ? (substepIdx - mid) : (mid - 1 - substepIdx);
  if (distFromBoundary == 0 && wallPresent != wallOtherHalf) {
    return wallPresent ? (base + 8) : (base - 25);  // 34 (wall) or 95 (open)
  }
  int ripple = (substepIdx % 3) - 1;  // -1, 0, +1 deterministic ripple
  return base + ripple;
}

void moveForward() {
  const int kSubsteps = 20;

  // First half (0%-50%, substeps 0..9): sample side sensors in departure cell before moving
  bool prevR = hal_wallRight(1);
  bool prevL = hal_wallLeft(1);

  bool ok = hal_moveForward(1);
  if (!ok) {
    return;
  }

  // Second half (50%-100%, substeps 10..19 -> includes 60%-90% window indices 12..17)
  bool nextR = hal_wallRight(1);
  bool nextL = hal_wallLeft(1);
  // Query front sensor at destination cell center consistent with robot orientation & position
  (void)getDist(sensorFrontPin);

  rightValues.reset();
  leftValues.reset();

  for (int s = 0; s < kSubsteps; s++) {
    bool inDestHalf = (s >= kSubsteps / 2);
    bool rWall = inDestHalf ? nextR : prevR;
    bool lWall = inDestHalf ? nextL : prevL;
    int rDist = deterministicIrSample(rWall, s, kSubsteps, inDestHalf ? prevR : nextR);
    int lDist = deterministicIrSample(lWall, s, kSubsteps, inDestHalf ? prevL : nextL);
    rightValues.push_back(rDist);
    leftValues.push_back(lDist);
  }
}

void turnLeft() {
  hal_turnLeft();
}

void turnRight() {
  hal_turnRight();
}

void moveForward_gyro(int, float, float, float, float, float, int) {
  moveForward();
}

void turnLeft_gyro(int goal_enc, int, float, float, int) {
  if (goal_enc >= 0) {
    turnLeft();
  } else {
    turnRight();
  }
}
