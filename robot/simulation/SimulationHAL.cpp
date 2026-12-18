#include "SimulationHAL.h"
#include "Arduino.h"
#include "../shared/Headers/Profile.h"

#include <cctype>
#include <cstdio>
#include <iostream>
#include <string>

SimSerial Serial;
SimWire Wire;

static bool g_crashed = false;
static std::vector<std::pair<int, int>> g_customGoals;

static std::string sendCommand(const std::string& cmd) {
  std::cout << cmd << '\n' << std::flush;
  std::string response;
  if (!std::getline(std::cin, response)) {
    hal_log("[HAL] stdin closed while waiting for response to: " + cmd);
    return "";
  }
  if (!response.empty() && response.back() == '\r') {
    response.pop_back();
  }
  return response;
}

static void sendNoReply(const std::string& cmd) {
  std::cout << cmd << '\n' << std::flush;
}

int hal_mazeWidth() {
  std::string r = sendCommand("mazeWidth");
  try {
    return std::stoi(r);
  } catch (...) {
    return MAZE_SIZE;
  }
}

int hal_mazeHeight() {
  std::string r = sendCommand("mazeHeight");
  try {
    return std::stoi(r);
  } catch (...) {
    return MAZE_SIZE;
  }
}

bool hal_wallFront(int halfStepsAway) {
  std::string cmd = halfStepsAway == 1 ? "wallFront" : ("wallFront " + std::to_string(halfStepsAway));
  return sendCommand(cmd) == "true";
}

bool hal_wallRight(int halfStepsAway) {
  std::string cmd = halfStepsAway == 1 ? "wallRight" : ("wallRight " + std::to_string(halfStepsAway));
  return sendCommand(cmd) == "true";
}

bool hal_wallLeft(int halfStepsAway) {
  std::string cmd = halfStepsAway == 1 ? "wallLeft" : ("wallLeft " + std::to_string(halfStepsAway));
  return sendCommand(cmd) == "true";
}

bool hal_wallBack(int halfStepsAway) {
  std::string cmd = halfStepsAway == 1 ? "wallBack" : ("wallBack " + std::to_string(halfStepsAway));
  return sendCommand(cmd) == "true";
}

bool hal_moveForward(int distance) {
  std::string cmd = distance == 1 ? "moveForward" : ("moveForward " + std::to_string(distance));
  std::string r = sendCommand(cmd);
  if (r == "crash") {
    g_crashed = true;
    hal_log("[HAL] CRASH reported by simulator on " + cmd);
    return false;
  }
  return r == "ack";
}

bool hal_moveForwardHalf(int numHalfSteps) {
  std::string cmd = numHalfSteps == 1 ? "moveForwardHalf" : ("moveForwardHalf " + std::to_string(numHalfSteps));
  std::string r = sendCommand(cmd);
  if (r == "crash") {
    g_crashed = true;
    hal_log("[HAL] CRASH reported by simulator on " + cmd);
    return false;
  }
  return r == "ack";
}

void hal_turnRight() {
  sendCommand("turnRight");
}

void hal_turnLeft() {
  sendCommand("turnLeft");
}

void hal_turnRight45() {
  sendCommand("turnRight45");
}

void hal_turnLeft45() {
  sendCommand("turnLeft45");
}

void hal_setWall(int x, int y, char direction) {
  char d = static_cast<char>(std::tolower(static_cast<unsigned char>(direction)));
  sendNoReply("setWall " + std::to_string(x) + " " + std::to_string(y) + " " + d);
}

void hal_clearWall(int x, int y, char direction) {
  char d = static_cast<char>(std::tolower(static_cast<unsigned char>(direction)));
  sendNoReply("clearWall " + std::to_string(x) + " " + std::to_string(y) + " " + d);
}

void hal_setColor(int x, int y, char color) {
  sendNoReply("setColor " + std::to_string(x) + " " + std::to_string(y) + " " + color);
}

void hal_clearColor(int x, int y) {
  sendNoReply("clearColor " + std::to_string(x) + " " + std::to_string(y));
}

void hal_clearAllColor() {
  sendNoReply("clearAllColor");
}

void hal_setText(int x, int y, const std::string& text) {
  sendNoReply("setText " + std::to_string(x) + " " + std::to_string(y) + " " + text);
}

void hal_clearText(int x, int y) {
  sendNoReply("clearText " + std::to_string(x) + " " + std::to_string(y));
}

void hal_clearAllText() {
  sendNoReply("clearAllText");
}

bool hal_wasReset() {
  return sendCommand("wasReset") == "true";
}

void hal_ackReset() {
  sendCommand("ackReset");
}

std::string hal_getStat(const std::string& stat) {
  return sendCommand("getStat " + stat);
}

void hal_log(const std::string& message) {
  std::fprintf(stderr, "%s\n", message.c_str());
  std::fflush(stderr);
}

bool simDidCrash() {
  return g_crashed;
}

void simClearCrash() {
  g_crashed = false;
}

void simConfigureGoals(const std::vector<std::pair<int, int>>& goals) {
  g_customGoals = goals;
}

const std::vector<std::pair<int, int>>& simGetGoals() {
  return g_customGoals;
}

bool simIsGoalCell(int cx, int cy) {
  if (!g_customGoals.empty()) {
    for (const auto& g : g_customGoals) {
      if (g.first == cx && g.second == cy) return true;
    }
    return false;
  }
  if (MAZE_SIZE % 2 == 0) {
    return (cx == MAZE_SIZE / 2 || cx == MAZE_SIZE / 2 - 1) &&
           (cy == MAZE_SIZE / 2 || cy == MAZE_SIZE / 2 - 1);
  }
  return cx == MAZE_SIZE / 2 && cy == MAZE_SIZE / 2;
}

void simSyncCellWalls(int cx, int cy) {
  if (cx < 0 || cx >= MAZE_SIZE || cy < 0 || cy >= MAZE_SIZE) return;
  if (maze[cx][cy].hasNorthWall()) hal_setWall(cx, cy, 'n');
  if (maze[cx][cy].hasEastWall()) hal_setWall(cx, cy, 'e');
  if (maze[cx][cy].hasSouthWall()) hal_setWall(cx, cy, 's');
  if (maze[cx][cy].hasWestWall()) hal_setWall(cx, cy, 'w');
}

void simPublishFloodCosts() {
  static int prevCost[MAZE_SIZE][MAZE_SIZE];
  static char prevColor[MAZE_SIZE][MAZE_SIZE];
  static bool initialized = false;
  if (!initialized) {
    for (int i = 0; i < MAZE_SIZE; i++) {
      for (int j = 0; j < MAZE_SIZE; j++) {
        prevCost[i][j] = -999;
        prevColor[i][j] = '\0';
      }
    }
    initialized = true;
  }

  for (int i = 0; i < MAZE_SIZE; i++) {
    for (int j = 0; j < MAZE_SIZE; j++) {
      int cost = maze[i][j].getFloodFillCost();
      if (cost != prevCost[i][j]) {
        prevCost[i][j] = cost;
        hal_setText(i, j, cost >= 0 ? std::to_string(cost) : "inf");
      }
      char desiredColor = '\0';
      if (i == x && j == y) {
        desiredColor = 'c';
      } else if (maze[i][j].getHasBeenExplored()) {
        desiredColor = (searchMode == FIND_CENTRE) ? 'C' : 'B';
      }
      if (desiredColor != '\0' && desiredColor != prevColor[i][j]) {
        prevColor[i][j] = desiredColor;
        hal_setColor(i, j, desiredColor);
      }
    }
  }
}
