#ifndef MAZE_ALGORITHM_H
#define MAZE_ALGORITHM_H

#include <Arduino.h>
#ifdef SIMULATION_MODE
#include <string>
#endif

// ---------- Wall and Maze Functions ----------
void updateWalls();
void clearMazeWalls();
void initializeMaze();

// ---------- Flood Fill Algorithm ----------
void floodOpenNeighbours();

// ---------- Exploration and Goal Search ----------
void findGoal();
void exploreCell(int x, int y);
bool isGoal(int x, int y);
#ifdef SIMULATION_MODE
extern bool g_finalRunMode;
extern bool g_allowUnknownInFinalRun;
extern std::string g_routeOptimization;
extern std::string g_executionPhase;

bool isPassageTraversable(int cx, int cy, char cardinalDir);
void floodToCell(int targetX, int targetY);
void exploreExhaustive();
bool loadDiscoveredMapFromFile(const std::string& path);
bool dumpDiscoveredMapToFile(const std::string& path, const std::string& mazeHash);
#endif

// ---------- Utility and Navigation ----------
bool isSafe(int X, int Y);
void updateposition(char currentMove);
void moveInDirection(char direction);
void printFloodFillCost();
void getMinDistanceDirection(int &minDistance, char &minDirection);

#endif  // MAZE_ALGORITHM_H
