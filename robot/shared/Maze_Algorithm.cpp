#include "Headers/Profile.h"
#include "Headers/IR_Sensors.h"
#include "Headers/Int_Vector.h"
#include "Headers/Maze_Algorithm.h"
#include "Headers/Motion_Planner.h"
#include "Headers/Queue.h"
#include "Headers/Cell.h"

#ifdef SIMULATION_MODE
#include "../simulation/SimulationHAL.h"
#include <fstream>
#include <sstream>

bool g_finalRunMode = false;
bool g_allowUnknownInFinalRun = false;
std::string g_routeOptimization = "shortest_distance";
std::string g_executionPhase = "SANDBOX";

static void applyEdgeKnowledge(int cx, int cy, char cardinalDir, WallState state) {
  if (!isSafe(cx, cy)) return;
  bool isWall = (state == WALL_PRESENT);
  switch (cardinalDir) {
    case 'N':
      maze[cx][cy].setNorthWall(isWall);
      maze[cx][cy].setNorthKnowledge(state);
      if (isSafe(cx, cy + 1)) {
        maze[cx][cy + 1].setSouthWall(isWall);
        maze[cx][cy + 1].setSouthKnowledge(state);
      }
      break;
    case 'S':
      maze[cx][cy].setSouthWall(isWall);
      maze[cx][cy].setSouthKnowledge(state);
      if (isSafe(cx, cy - 1)) {
        maze[cx][cy - 1].setNorthWall(isWall);
        maze[cx][cy - 1].setNorthKnowledge(state);
      }
      break;
    case 'E':
      maze[cx][cy].setEastWall(isWall);
      maze[cx][cy].setEastKnowledge(state);
      if (isSafe(cx + 1, cy)) {
        maze[cx + 1][cy].setWestWall(isWall);
        maze[cx + 1][cy].setWestKnowledge(state);
      }
      break;
    case 'W':
      maze[cx][cy].setWestWall(isWall);
      maze[cx][cy].setWestKnowledge(state);
      if (isSafe(cx - 1, cy)) {
        maze[cx - 1][cy].setEastWall(isWall);
        maze[cx - 1][cy].setEastKnowledge(state);
      }
      break;
  }
}

bool isPassageTraversable(int cx, int cy, char cardinalDir) {
  if (!isSafe(cx, cy)) return false;
  int nx = cx, ny = cy;
  bool hasWall = true;
  WallState kn = WALL_UNKNOWN;
  switch (cardinalDir) {
    case 'N':
      ny = cy + 1;
      hasWall = maze[cx][cy].hasNorthWall();
      kn = maze[cx][cy].getNorthKnowledge();
      break;
    case 'S':
      ny = cy - 1;
      hasWall = maze[cx][cy].hasSouthWall();
      kn = maze[cx][cy].getSouthKnowledge();
      break;
    case 'E':
      nx = cx + 1;
      hasWall = maze[cx][cy].hasEastWall();
      kn = maze[cx][cy].getEastKnowledge();
      break;
    case 'W':
      nx = cx - 1;
      hasWall = maze[cx][cy].hasWestWall();
      kn = maze[cx][cy].getWestKnowledge();
      break;
    default:
      return false;
  }
  if (!isSafe(nx, ny) || hasWall) return false;
  if (g_finalRunMode && !g_allowUnknownInFinalRun) {
    return kn == WALL_OPEN;
  }
  return true;
}
#endif

bool isSafe(int X, int Y) {
  if (X < 0 || X > MAZE_SIZE - 1) return false;
  if (Y < 0 || Y > MAZE_SIZE - 1) return false;
  return true;
}

void updateWalls() {
  maze[x][y].sethasBeenExplored(true);

  bool rightWallPresent = rightValues.analyzeWallPresence(Right_Threshold);
  bool leftWallPresent = leftValues.analyzeWallPresence(Left_Threshold);
  bool frontWallPresent = wallFront();

#ifdef SIMULATION_MODE
  char frontDir = orientation;
  char rightDir = 'E';
  char leftDir = 'W';
  if (orientation == 'N') { rightDir = 'E'; leftDir = 'W'; }
  else if (orientation == 'S') { rightDir = 'W'; leftDir = 'E'; }
  else if (orientation == 'W') { rightDir = 'N'; leftDir = 'S'; }
  else if (orientation == 'E') { rightDir = 'S'; leftDir = 'N'; }

  auto recordReading = [](int cx, int cy, char d, bool present) {
    if (g_finalRunMode && !g_allowUnknownInFinalRun) {
      // Final-run strict mode: still verify sensors and block unexpected walls,
      // but never promote an unknown passage from the frozen map to WALL_OPEN.
      if (present) {
        applyEdgeKnowledge(cx, cy, d, WALL_PRESENT);
      }
      return;
    }
    applyEdgeKnowledge(cx, cy, d, present ? WALL_PRESENT : WALL_OPEN);
  };

  recordReading(x, y, frontDir, frontWallPresent);
  recordReading(x, y, rightDir, rightWallPresent);
  recordReading(x, y, leftDir, leftWallPresent);
  simSyncCellWalls(x, y);
#else
  switch (orientation) {
    case 'N':
      maze[x][y].setNorthWall(frontWallPresent);
      maze[x][y].setEastWall(rightWallPresent);
      maze[x][y].setWestWall(leftWallPresent);
      break;
    case 'S':
      maze[x][y].setSouthWall(frontWallPresent);
      maze[x][y].setEastWall(leftWallPresent);
      maze[x][y].setWestWall(rightWallPresent);
      break;
    case 'W':
      maze[x][y].setWestWall(frontWallPresent);
      maze[x][y].setSouthWall(leftWallPresent);
      maze[x][y].setNorthWall(rightWallPresent);
      break;
    case 'E':
      maze[x][y].setEastWall(frontWallPresent);
      maze[x][y].setNorthWall(leftWallPresent);
      maze[x][y].setSouthWall(rightWallPresent);
      break;
  }

  if (isSafe(x, y + 1) && maze[x][y].hasNorthWall()) maze[x][y + 1].setSouthWall(true);
  if (isSafe(x, y - 1) && maze[x][y].hasSouthWall()) maze[x][y - 1].setNorthWall(true);
  if (isSafe(x + 1, y) && maze[x][y].hasEastWall()) maze[x + 1][y].setWestWall(true);
  if (isSafe(x - 1, y) && maze[x][y].hasWestWall()) maze[x - 1][y].setEastWall(true);
#endif
}

void clearMazeWalls() {
#ifndef SIMULATION_MODE
  delay(500);
  digitalWrite(LED_BUILTIN, HIGH);
  delay(200);
  digitalWrite(LED_BUILTIN, LOW);
  delay(200);
  digitalWrite(LED_BUILTIN, HIGH);
  delay(200);
#endif

  for (int i = 0; i < MAZE_SIZE; i++) {
    for (int j = 0; j < MAZE_SIZE; j++) {
      maze[i][j].setNorthWall(false);
      maze[i][j].setSouthWall(false);
      maze[i][j].setEastWall(false);
      maze[i][j].setWestWall(false);
      maze[i][j].setNorthKnowledge(WALL_UNKNOWN);
      maze[i][j].setSouthKnowledge(WALL_UNKNOWN);
      maze[i][j].setEastKnowledge(WALL_UNKNOWN);
      maze[i][j].setWestKnowledge(WALL_UNKNOWN);
      maze[i][j].sethasBeenExplored(false);
    }
  }
}

void initializeMaze() {
  for (int i = 0; i < MAZE_SIZE; i++) {
    for (int j = 0; j < MAZE_SIZE; j++) {
      maze[i][j].setFloodFillCost(-1);
    }
  }
}

#ifdef SIMULATION_MODE
static int dirToIndex(char d) {
  if (d == 'N') return 0;
  if (d == 'E') return 1;
  if (d == 'S') return 2;
  return 3;
}

static char indexToDir(int idx) {
  const char dirs[4] = {'N', 'E', 'S', 'W'};
  return dirs[(idx % 4 + 4) % 4];
}

static char relativeMoveBetween(char curOrientation, char targetDir) {
  if (curOrientation == targetDir) return 'f';
  int c = dirToIndex(curOrientation);
  int t = dirToIndex(targetDir);
  int diff = (t - c + 4) % 4;
  if (diff == 1) return 'r';
  if (diff == 3) return 'l';
  return 'b';
}

static int turnCountBetween(int d1, int d2) {
  int diff = (d2 - d1 + 4) % 4;
  if (diff == 0) return 0;
  if (diff == 2) return 2;
  return 1;
}

static void floodHeadingAwareAndSelectMove(int &minDistance, char &minDirection, int stepWeight, int turnWeight) {
  const int INF = 1000000000;
  int dist[MAZE_SIZE][MAZE_SIZE][4];
  bool inQ[MAZE_SIZE][MAZE_SIZE][4];
  for (int i = 0; i < MAZE_SIZE; i++) {
    for (int j = 0; j < MAZE_SIZE; j++) {
      for (int d = 0; d < 4; d++) {
        dist[i][j][d] = INF;
        inQ[i][j][d] = false;
      }
    }
  }

  struct State { int x, y, d; };
  const int maxQ = MAZE_SIZE * MAZE_SIZE * 4;
  State q[MAZE_SIZE * MAZE_SIZE * 4];
  int qHead = 0, qTail = 0, qCount = 0;

  auto pushState = [&](int sx, int sy, int sd) {
    if (inQ[sx][sy][sd] || qCount >= maxQ) return;
    q[qTail] = {sx, sy, sd};
    qTail = (qTail + 1) % maxQ;
    qCount++;
    inQ[sx][sy][sd] = true;
  };

  for (int i = 0; i < MAZE_SIZE; i++) {
    for (int j = 0; j < MAZE_SIZE; j++) {
      if (isGoal(i, j)) {
        for (int d = 0; d < 4; d++) {
          dist[i][j][d] = 0;
          pushState(i, j, d);
        }
      }
    }
  }

  const int dx[4] = {0, 1, 0, -1};
  const int dy[4] = {1, 0, -1, 0};

  while (qCount > 0) {
    State cur = q[qHead];
    qHead = (qHead + 1) % maxQ;
    qCount--;
    inQ[cur.x][cur.y][cur.d] = false;

    int curDist = dist[cur.x][cur.y][cur.d];
    // Predecessor cell (px, py) stepped into (cur.x, cur.y) along direction cur.d
    int px = cur.x - dx[cur.d];
    int py = cur.y - dy[cur.d];
    char stepDir = indexToDir(cur.d);
    if (!isPassageTraversable(px, py, stepDir)) continue;

    for (int pdir = 0; pdir < 4; pdir++) {
      int turns = turnCountBetween(pdir, cur.d);
      int cand = curDist + stepWeight + turns * turnWeight;
      if (cand < dist[px][py][pdir]) {
        dist[px][py][pdir] = cand;
        pushState(px, py, pdir);
      }
    }
  }

  initializeMaze();
  for (int i = 0; i < MAZE_SIZE; i++) {
    for (int j = 0; j < MAZE_SIZE; j++) {
      int best = INF;
      for (int d = 0; d < 4; d++) {
        if (dist[i][j][d] < best) best = dist[i][j][d];
      }
      if (best < INF) {
        maze[i][j].setFloodFillCost((best + stepWeight - 1) / stepWeight);
      }
    }
  }
  simPublishFloodCosts();

  minDistance = INF;
  minDirection = '\0';
  // Same N -> S -> E -> W tie-break order as getMinDistanceDirection()
  const int evalOrder[4] = {0, 2, 1, 3};
  int curDirIdx = dirToIndex(orientation);
  for (int k = 0; k < 4; k++) {
    int nd = evalOrder[k];
    char ndirChar = indexToDir(nd);
    if (!isPassageTraversable(x, y, ndirChar)) continue;
    int nx = x + dx[nd];
    int ny = y + dy[nd];
    if (dist[nx][ny][nd] >= INF) continue;
    int cand = stepWeight + turnCountBetween(curDirIdx, nd) * turnWeight + dist[nx][ny][nd];
    if (cand < minDistance) {
      minDistance = cand;
      minDirection = relativeMoveBetween(orientation, ndirChar);
    }
  }
}
#endif

void findGoal() {
  bool destinationFound = false;
  int minDistance;
  char minDirection;
  int steps = 0;
  const int maxSteps = MAZE_SIZE * MAZE_SIZE * 16;

  initializeMaze();

  while (!destinationFound && steps < maxSteps) {
    minDistance = MAZE_SIZE * MAZE_SIZE * 2;
    minDirection = '\0';

    if (isGoal(x, y)) {
      floodOpenNeighbours();
#ifdef SIMULATION_MODE
      simPublishFloodCosts();
#endif
      destinationFound = true;
      break;
    }

#ifdef SIMULATION_MODE
    if (g_routeOptimization == "fewest_turns") {
      floodHeadingAwareAndSelectMove(minDistance, minDirection, 1, 100);
    } else if (g_routeOptimization == "balanced") {
      floodHeadingAwareAndSelectMove(minDistance, minDirection, 10, 4);
    } else {
      floodOpenNeighbours();
      simPublishFloodCosts();
      getMinDistanceDirection(minDistance, minDirection);
    }
#else
    floodOpenNeighbours();
    getMinDistanceDirection(minDistance, minDirection);
#endif

    if (minDirection == '\0') {
      Serial.println("No reachable path to goal");
      break;
    }

#ifdef SIMULATION_MODE
    hal_log(std::string("[TRACE] src=Maze_Algorithm::findGoal phase=") + g_executionPhase +
            " route_opt=" + g_routeOptimization +
            " mode=" + (searchMode == FIND_CENTRE ? "FIND_CENTRE" : "FIND_START") +
            " pos=(" + std::to_string(x) + "," + std::to_string(y) + ")" +
            " dir=" + std::string(1, orientation) +
            " minCost=" + std::to_string(minDistance) +
            " move=" + std::string(1, minDirection) +
            " knownWalls=N" + std::to_string(maze[x][y].hasNorthWall() ? 1 : 0) +
            "E" + std::to_string(maze[x][y].hasEastWall() ? 1 : 0) +
            "S" + std::to_string(maze[x][y].hasSouthWall() ? 1 : 0) +
            "W" + std::to_string(maze[x][y].hasWestWall() ? 1 : 0));
#endif

    moveInDirection(minDirection);
#ifdef SIMULATION_MODE
    if (simDidCrash()) {
      Serial.println("Collision detected during moveInDirection");
      break;
    }
#endif
    updateWalls();
    delay(waitAfterMoving);
    steps++;
  }

  if (destinationFound) {
    Serial.println("Found Goal");
  } else {
    Serial.println("Goal Search Terminated Before Reaching Destination");
  }
}

bool isGoal(int cx, int cy) {
  if (searchMode == FIND_CENTRE) {
#ifdef SIMULATION_MODE
    return simIsGoalCell(cx, cy);
#else
    if (MAZE_SIZE % 2 == 0) {
      return ((cx == MAZE_SIZE / 2 || cx == MAZE_SIZE / 2 - 1) &&
              (cy == MAZE_SIZE / 2 || cy == MAZE_SIZE / 2 - 1));
    }
    return (cx == MAZE_SIZE / 2 && cy == MAZE_SIZE / 2);
#endif
  } else {
    return ((cx == startX) && (cy == startY));
  }
}

void updateposition(char currentMove) {
  switch (orientation) {
    case 'N':
      if (currentMove == 'l') orientation = 'W';
      else if (currentMove == 'r') orientation = 'E';
      else if (currentMove == 'f') ++y;
      break;
    case 'S':
      if (currentMove == 'l') orientation = 'E';
      else if (currentMove == 'r') orientation = 'W';
      else if (currentMove == 'f') --y;
      break;
    case 'E':
      if (currentMove == 'l') orientation = 'N';
      else if (currentMove == 'r') orientation = 'S';
      else if (currentMove == 'f') ++x;
      break;
    case 'W':
      if (currentMove == 'l') orientation = 'S';
      else if (currentMove == 'r') orientation = 'N';
      else if (currentMove == 'f') --x;
      break;
    default:
      x = 0;
      y = 0;
  }
}

void exploreCell(int cx, int cy) {
  maze[cx][cy].sethasBeenExplored(true);

  switch (orientation) {
    case 'N':
      maze[cx][cy].setNorthWall(wallFront());
      break;
    case 'S':
      maze[cx][cy].setSouthWall(wallFront());
      break;
    case 'W':
      maze[cx][cy].setWestWall(wallFront());
      break;
    case 'E':
      maze[cx][cy].setEastWall(wallFront());
      break;
  }

  if (isSafe(cx, cy + 1) && maze[cx][cy].hasNorthWall()) maze[cx][cy + 1].setSouthWall(true);
  if (isSafe(cx, cy - 1) && maze[cx][cy].hasSouthWall()) maze[cx][cy - 1].setNorthWall(true);
  if (isSafe(cx + 1, cy) && maze[cx][cy].hasEastWall()) maze[cx + 1][cy].setWestWall(true);
  if (isSafe(cx - 1, cy) && maze[cx][cy].hasWestWall()) maze[cx - 1][cy].setEastWall(true);
}

void printFloodFillCost() {
  Serial.println(" ");
  for (int i = 0; i < MAZE_SIZE; i++) {
    for (int j = 0; j < MAZE_SIZE; j++) {
      Serial.print(maze[i][j].getFloodFillCost());
      Serial.print(" ");
    }
    Serial.println(" ");
  }
}

void floodOpenNeighbours() {
  initializeMaze();
  Queue floodQueue(MAZE_SIZE * MAZE_SIZE);

  if (searchMode == FIND_CENTRE) {
#ifdef SIMULATION_MODE
    const auto& customGoals = simGetGoals();
    if (!customGoals.empty()) {
      for (const auto& g : customGoals) {
        if (isSafe(g.first, g.second)) {
          floodQueue.push(Coordinates{g.first, g.second});
          maze[g.first][g.second].setFloodFillCost(0);
        }
      }
    } else
#endif
    if (MAZE_SIZE % 2 == 0) {
      Coordinates goals[4] = {
          {centerX, centerY},
          {centerX - 1, centerY},
          {centerX, centerY - 1},
          {centerX - 1, centerY - 1},
      };
      for (int i = 0; i < 4; i++) {
        if (isSafe(goals[i].x, goals[i].y)) {
          floodQueue.push(goals[i]);
          maze[goals[i].x][goals[i].y].setFloodFillCost(0);
        }
      }
    } else {
      if (isSafe(centerX, centerY)) {
        floodQueue.push(Coordinates{centerX, centerY});
        maze[centerX][centerY].setFloodFillCost(0);
      }
    }
  }

  if (searchMode == FIND_START) {
    if (isSafe(startX, startY)) {
      floodQueue.push(Coordinates{startX, startY});
      maze[startX][startY].setFloodFillCost(0);
    }
  }

  while (!floodQueue.isEmpty()) {
    int cellX = floodQueue.frontItem().x;
    int cellY = floodQueue.frontItem().y;
    floodQueue.pop();

    Cell &cell = maze[cellX][cellY];
    int currentCost = cell.getFloodFillCost();

    Coordinates neighbors[4];
    int neighborCount = 0;

#ifdef SIMULATION_MODE
    if (isPassageTraversable(cellX, cellY, 'N')) {
      neighbors[neighborCount++] = {cellX, cellY + 1};
    }
    if (isPassageTraversable(cellX, cellY, 'S')) {
      neighbors[neighborCount++] = {cellX, cellY - 1};
    }
    if (isPassageTraversable(cellX, cellY, 'W')) {
      neighbors[neighborCount++] = {cellX - 1, cellY};
    }
    if (isPassageTraversable(cellX, cellY, 'E')) {
      neighbors[neighborCount++] = {cellX + 1, cellY};
    }
#else
    if (!cell.hasNorthWall() && isSafe(cellX, cellY + 1)) {
      neighbors[neighborCount++] = {cellX, cellY + 1};
    }
    if (!cell.hasSouthWall() && isSafe(cellX, cellY - 1)) {
      neighbors[neighborCount++] = {cellX, cellY - 1};
    }
    if (!cell.hasWestWall() && isSafe(cellX - 1, cellY)) {
      neighbors[neighborCount++] = {cellX - 1, cellY};
    }
    if (!cell.hasEastWall() && isSafe(cellX + 1, cellY)) {
      neighbors[neighborCount++] = {cellX + 1, cellY};
    }
#endif

    for (int i = 0; i < neighborCount; i++) {
      Coordinates neighbor = neighbors[i];
      Cell &neighborCell = maze[neighbor.x][neighbor.y];
      if (neighborCell.getFloodFillCost() == -1 || neighborCell.getFloodFillCost() > currentCost + 1) {
        neighborCell.setFloodFillCost(currentCost + 1);
        floodQueue.push(neighbor);
      }
    }
  }
}

void getMinDistanceDirection(int &minDistance, char &minDirection) {
#ifdef SIMULATION_MODE
  if (isPassageTraversable(x, y, 'N')) {
#else
  if (!maze[x][y].hasNorthWall() && isSafe(x, y + 1)) {
#endif
    Cell &cell = maze[x][y + 1];
    int cost = cell.getFloodFillCost();
    if (cost >= 0 && minDistance > cost) {
      minDistance = cost;
      if (orientation == 'N') minDirection = 'f';
      else if (orientation == 'S') minDirection = 'b';
      else if (orientation == 'E') minDirection = 'l';
      else if (orientation == 'W') minDirection = 'r';
    }
  }
#ifdef SIMULATION_MODE
  if (isPassageTraversable(x, y, 'S')) {
#else
  if (!maze[x][y].hasSouthWall() && isSafe(x, y - 1)) {
#endif
    Cell &cell = maze[x][y - 1];
    int cost = cell.getFloodFillCost();
    if (cost >= 0 && minDistance > cost) {
      minDistance = cost;
      if (orientation == 'N') minDirection = 'b';
      else if (orientation == 'S') minDirection = 'f';
      else if (orientation == 'E') minDirection = 'r';
      else if (orientation == 'W') minDirection = 'l';
    }
  }
#ifdef SIMULATION_MODE
  if (isPassageTraversable(x, y, 'E')) {
#else
  if (!maze[x][y].hasEastWall() && isSafe(x + 1, y)) {
#endif
    Cell &cell = maze[x + 1][y];
    int cost = cell.getFloodFillCost();
    if (cost >= 0 && minDistance > cost) {
      minDistance = cost;
      if (orientation == 'N') minDirection = 'r';
      else if (orientation == 'S') minDirection = 'l';
      else if (orientation == 'E') minDirection = 'f';
      else if (orientation == 'W') minDirection = 'b';
    }
  }
#ifdef SIMULATION_MODE
  if (isPassageTraversable(x, y, 'W')) {
#else
  if (!maze[x][y].hasWestWall() && isSafe(x - 1, y)) {
#endif
    Cell &cell = maze[x - 1][y];
    int cost = cell.getFloodFillCost();
    if (cost >= 0 && minDistance > cost) {
      minDistance = cost;
      if (orientation == 'N') minDirection = 'l';
      else if (orientation == 'S') minDirection = 'r';
      else if (orientation == 'E') minDirection = 'b';
      else if (orientation == 'W') minDirection = 'f';
    }
  }
}

void moveInDirection(char direction) {
  if (direction == 'f') {
    updateposition('f');
    moveForward();
  } else if (direction == 'l') {
    updateposition('l');
    turnLeft();
    updateposition('f');
    moveForward();
  } else if (direction == 'r') {
    updateposition('r');
    turnRight();
    updateposition('f');
    moveForward();
  } else if (direction == 'b') {
    updateposition('r');
    turnRight();
    updateposition('r');
    turnRight();
    updateposition('f');
    moveForward();
  }
}

#ifdef SIMULATION_MODE
void floodToCell(int targetX, int targetY) {
  initializeMaze();
  Queue floodQueue(MAZE_SIZE * MAZE_SIZE);
  if (isSafe(targetX, targetY)) {
    floodQueue.push(Coordinates{targetX, targetY});
    maze[targetX][targetY].setFloodFillCost(0);
  }
  while (!floodQueue.isEmpty()) {
    int cellX = floodQueue.frontItem().x;
    int cellY = floodQueue.frontItem().y;
    floodQueue.pop();
    Cell &cell = maze[cellX][cellY];
    int currentCost = cell.getFloodFillCost();

    Coordinates neighbors[4];
    int neighborCount = 0;
    if (!cell.hasNorthWall() && isSafe(cellX, cellY + 1)) neighbors[neighborCount++] = {cellX, cellY + 1};
    if (!cell.hasSouthWall() && isSafe(cellX, cellY - 1)) neighbors[neighborCount++] = {cellX, cellY - 1};
    if (!cell.hasWestWall() && isSafe(cellX - 1, cellY)) neighbors[neighborCount++] = {cellX - 1, cellY};
    if (!cell.hasEastWall() && isSafe(cellX + 1, cellY)) neighbors[neighborCount++] = {cellX + 1, cellY};

    for (int i = 0; i < neighborCount; i++) {
      Coordinates neighbor = neighbors[i];
      Cell &neighborCell = maze[neighbor.x][neighbor.y];
      if (neighborCell.getFloodFillCost() == -1 || neighborCell.getFloodFillCost() > currentCost + 1) {
        neighborCell.setFloodFillCost(currentCost + 1);
        floodQueue.push(neighbor);
      }
    }
  }
}

void exploreExhaustive() {
  int steps = 0;
  const int maxSteps = MAZE_SIZE * MAZE_SIZE * 20;
  while (steps < maxSteps) {
    // BFS over known open passages from current (x,y) to find nearest reachable unexplored cell
    int bfsDist[MAZE_SIZE][MAZE_SIZE];
    for (int i = 0; i < MAZE_SIZE; i++) {
      for (int j = 0; j < MAZE_SIZE; j++) {
        bfsDist[i][j] = -1;
      }
    }
    Queue q(MAZE_SIZE * MAZE_SIZE);
    q.push(Coordinates{x, y});
    bfsDist[x][y] = 0;

    int targetX = -1, targetY = -1;
    while (!q.isEmpty()) {
      Coordinates cur = q.frontItem();
      q.pop();
      if (!maze[cur.x][cur.y].getHasBeenExplored()) {
        targetX = cur.x;
        targetY = cur.y;
        break;
      }
      Cell &c = maze[cur.x][cur.y];
      int d = bfsDist[cur.x][cur.y];
      if (!c.hasNorthWall() && isSafe(cur.x, cur.y + 1) && bfsDist[cur.x][cur.y + 1] == -1) {
        bfsDist[cur.x][cur.y + 1] = d + 1;
        q.push(Coordinates{cur.x, cur.y + 1});
      }
      if (!c.hasEastWall() && isSafe(cur.x + 1, cur.y) && bfsDist[cur.x + 1][cur.y] == -1) {
        bfsDist[cur.x + 1][cur.y] = d + 1;
        q.push(Coordinates{cur.x + 1, cur.y});
      }
      if (!c.hasSouthWall() && isSafe(cur.x, cur.y - 1) && bfsDist[cur.x][cur.y - 1] == -1) {
        bfsDist[cur.x][cur.y - 1] = d + 1;
        q.push(Coordinates{cur.x, cur.y - 1});
      }
      if (!c.hasWestWall() && isSafe(cur.x - 1, cur.y) && bfsDist[cur.x - 1][cur.y] == -1) {
        bfsDist[cur.x - 1][cur.y] = d + 1;
        q.push(Coordinates{cur.x - 1, cur.y});
      }
    }

    if (targetX == -1) {
      hal_log("[SIM] Exhaustive exploration complete: all reachable cells visited.");
      break;
    }

    floodToCell(targetX, targetY);
    simPublishFloodCosts();

    int minDistance = MAZE_SIZE * MAZE_SIZE * 2;
    char minDirection = '\0';
    getMinDistanceDirection(minDistance, minDirection);
    if (minDirection == '\0') break;

    hal_log(std::string("[TRACE] src=Maze_Algorithm::exploreExhaustive mode=EXHAUSTIVE pos=(") +
            std::to_string(x) + "," + std::to_string(y) + ") target=(" +
            std::to_string(targetX) + "," + std::to_string(targetY) + ") move=" +
            std::string(1, minDirection));

    moveInDirection(minDirection);
    if (simDidCrash()) break;
    updateWalls();
    steps++;
  }
}

static WallState charToWallState(char ch) {
  if (ch == 'W') return WALL_PRESENT;
  if (ch == 'O') return WALL_OPEN;
  return WALL_UNKNOWN;
}

static char wallStateToChar(WallState st) {
  if (st == WALL_PRESENT) return 'W';
  if (st == WALL_OPEN) return 'O';
  return 'U';
}

bool loadDiscoveredMapFromFile(const std::string& path) {
  std::ifstream in(path);
  if (!in.is_open()) {
    hal_log("[SIM] ERROR: Failed to open frozen map file: " + path);
    return false;
  }

  clearMazeWalls();

  int loadedCells = 0;
  std::string line;
  while (std::getline(in, line)) {
    if (line.empty() || line[0] == '#') continue;
    std::istringstream iss(line);
    std::string tag;
    iss >> tag;
    if (tag == "SIZE") {
      int w = 0, h = 0;
      iss >> w >> h;
      if (w != MAZE_SIZE || h != MAZE_SIZE) {
        hal_log("[SIM] ERROR: Frozen map size mismatch (" + std::to_string(w) + "x" +
                std::to_string(h) + " vs MAZE_SIZE=" + std::to_string(MAZE_SIZE) + ").");
        return false;
      }
    } else if (tag == "START") {
      int sx = 0, sy = 0;
      std::string sdir;
      iss >> sx >> sy >> sdir;
      if (isSafe(sx, sy)) {
        startX = sx;
        startY = sy;
      }
      if (!sdir.empty()) {
        orientation = static_cast<char>(std::toupper(static_cast<unsigned char>(sdir[0])));
      }
    } else if (tag == "ALLOW_UNKNOWN") {
      int allow = 0;
      iss >> allow;
      g_allowUnknownInFinalRun = (allow != 0);
    } else if (tag == "CELL") {
      int cx = -1, cy = -1, visited = 0;
      char cn = 'U', ce = 'U', cs = 'U', cw = 'U';
      if (iss >> cx >> cy >> visited >> cn >> ce >> cs >> cw) {
        if (!isSafe(cx, cy)) continue;
        maze[cx][cy].sethasBeenExplored(visited != 0);

        WallState sn = charToWallState(cn);
        WallState se = charToWallState(ce);
        WallState ss = charToWallState(cs);
        WallState sw = charToWallState(cw);

        maze[cx][cy].setNorthKnowledge(sn);
        maze[cx][cy].setNorthWall(sn == WALL_PRESENT);
        maze[cx][cy].setEastKnowledge(se);
        maze[cx][cy].setEastWall(se == WALL_PRESENT);
        maze[cx][cy].setSouthKnowledge(ss);
        maze[cx][cy].setSouthWall(ss == WALL_PRESENT);
        maze[cx][cy].setWestKnowledge(sw);
        maze[cx][cy].setWestWall(sw == WALL_PRESENT);

        simSyncCellWalls(cx, cy);
        loadedCells++;
      }
    }
  }

  hal_log("[SIM] Reconstructed C++ Cell maze from frozen map (" +
          std::to_string(loadedCells) + " cells, allow_unknown=" +
          std::string(g_allowUnknownInFinalRun ? "true" : "false") + ").");
  return loadedCells > 0;
}

bool dumpDiscoveredMapToFile(const std::string& path, const std::string& mazeHash) {
  std::ofstream out(path);
  if (!out.is_open()) return false;
  out << "MAZE_HASH " << mazeHash << "\n";
  out << "SIZE " << MAZE_SIZE << " " << MAZE_SIZE << "\n";
  out << "START " << startX << " " << startY << " " << orientation << "\n";
  out << "ALLOW_UNKNOWN " << (g_allowUnknownInFinalRun ? 1 : 0) << "\n";
  for (int cx = 0; cx < MAZE_SIZE; cx++) {
    for (int cy = 0; cy < MAZE_SIZE; cy++) {
      Cell &c = maze[cx][cy];
      out << "CELL " << cx << " " << cy << " " << (c.getHasBeenExplored() ? 1 : 0) << " "
          << wallStateToChar(c.getNorthKnowledge()) << " "
          << wallStateToChar(c.getEastKnowledge()) << " "
          << wallStateToChar(c.getSouthKnowledge()) << " "
          << wallStateToChar(c.getWestKnowledge()) << "\n";
    }
  }
  return true;
}
#endif
