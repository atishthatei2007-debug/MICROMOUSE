#ifndef SIMULATION_HAL_H
#define SIMULATION_HAL_H

#include <string>
#include <vector>
#include <utility>

// MMS protocol client functions (stdin/stdout)
int hal_mazeWidth();
int hal_mazeHeight();

bool hal_wallFront(int halfStepsAway = 1);
bool hal_wallRight(int halfStepsAway = 1);
bool hal_wallLeft(int halfStepsAway = 1);
bool hal_wallBack(int halfStepsAway = 1);

bool hal_moveForward(int distance = 1);
bool hal_moveForwardHalf(int numHalfSteps = 1);
void hal_turnRight();
void hal_turnLeft();
void hal_turnRight45();
void hal_turnLeft45();

void hal_setWall(int x, int y, char direction);
void hal_clearWall(int x, int y, char direction);
void hal_setColor(int x, int y, char color);
void hal_clearColor(int x, int y);
void hal_clearAllColor();
void hal_setText(int x, int y, const std::string& text);
void hal_clearText(int x, int y);
void hal_clearAllText();

bool hal_wasReset();
void hal_ackReset();
std::string hal_getStat(const std::string& stat);

void hal_log(const std::string& message);

// Firmware state synchronization hooks for simulator visualization
void simSyncCellWalls(int cx, int cy);
void simPublishFloodCosts();
void simConfigureGoals(const std::vector<std::pair<int, int>>& goals);
const std::vector<std::pair<int, int>>& simGetGoals();
bool simIsGoalCell(int cx, int cy);
bool simDidCrash();
void simClearCrash();

#endif  // SIMULATION_HAL_H
