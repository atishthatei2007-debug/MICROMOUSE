#include "../shared/Headers/Profile.h"
#include "../shared/Headers/Queue.h"
#include "../shared/Headers/Cell.h"
#include "../shared/Headers/Int_Vector.h"
#include "../shared/Headers/IR_Sensors.h"
#include "../shared/Headers/Maze_Algorithm.h"
#include "../shared/Headers/Motion_Planner.h"
#include "SimulationHAL.h"

#include <cctype>
#include <cstdlib>
#include <cstring>
#include <sstream>
#include <string>
#include <vector>

static void setWallAndKnowledge(int cx, int cy, char dir, bool present) {
  if (!isSafe(cx, cy)) return;
  WallState ws = present ? WALL_PRESENT : WALL_OPEN;
  switch (dir) {
    case 'N':
      maze[cx][cy].setNorthWall(present);
      maze[cx][cy].setNorthKnowledge(ws);
      if (isSafe(cx, cy + 1)) {
        maze[cx][cy + 1].setSouthWall(present);
        maze[cx][cy + 1].setSouthKnowledge(ws);
      }
      break;
    case 'S':
      maze[cx][cy].setSouthWall(present);
      maze[cx][cy].setSouthKnowledge(ws);
      if (isSafe(cx, cy - 1)) {
        maze[cx][cy - 1].setNorthWall(present);
        maze[cx][cy - 1].setNorthKnowledge(ws);
      }
      break;
    case 'E':
      maze[cx][cy].setEastWall(present);
      maze[cx][cy].setEastKnowledge(ws);
      if (isSafe(cx + 1, cy)) {
        maze[cx + 1][cy].setWestWall(present);
        maze[cx + 1][cy].setWestKnowledge(ws);
      }
      break;
    case 'W':
      maze[cx][cy].setWestWall(present);
      maze[cx][cy].setWestKnowledge(ws);
      if (isSafe(cx - 1, cy)) {
        maze[cx - 1][cy].setEastWall(present);
        maze[cx - 1][cy].setEastKnowledge(ws);
      }
      break;
  }
}

static void initOriginalUsiStartingCell() {
  // Exact assumptions from Simple_Run_Micromouse_V1.ino setup()
  setWallAndKnowledge(0, 0, 'S', true);
  setWallAndKnowledge(0, 0, 'E', true);
  setWallAndKnowledge(0, 0, 'W', true);
  setWallAndKnowledge(0, 0, 'N', false);
  simSyncCellWalls(0, 0);
}

static void senseInitialCell() {
  maze[x][y].sethasBeenExplored(true);
  bool f = hal_wallFront(1);
  bool l = hal_wallLeft(1);
  bool r = hal_wallRight(1);
  bool b = hal_wallBack(1);

  switch (orientation) {
    case 'N':
      setWallAndKnowledge(x, y, 'N', f);
      setWallAndKnowledge(x, y, 'W', l);
      setWallAndKnowledge(x, y, 'E', r);
      setWallAndKnowledge(x, y, 'S', b);
      break;
    case 'E':
      setWallAndKnowledge(x, y, 'E', f);
      setWallAndKnowledge(x, y, 'N', l);
      setWallAndKnowledge(x, y, 'S', r);
      setWallAndKnowledge(x, y, 'W', b);
      break;
    case 'S':
      setWallAndKnowledge(x, y, 'S', f);
      setWallAndKnowledge(x, y, 'E', l);
      setWallAndKnowledge(x, y, 'W', r);
      setWallAndKnowledge(x, y, 'N', b);
      break;
    case 'W':
      setWallAndKnowledge(x, y, 'W', f);
      setWallAndKnowledge(x, y, 'S', l);
      setWallAndKnowledge(x, y, 'N', r);
      setWallAndKnowledge(x, y, 'E', b);
      break;
  }

  simSyncCellWalls(x, y);
}

static bool g_calibrationOnly = false;
static bool g_strictUsiParity = false;
static std::string g_exploreStrategy = "goal_directed";
static std::string g_loadMapPath;
static std::string g_dumpMapPath;
static std::string g_mazeHash = "unknown";

static void parseArgs(int argc, char** argv) {
  for (int i = 1; i < argc; i++) {
    std::string arg = argv[i];
    if (arg == "--start-x" && i + 1 < argc) {
      startX = std::atoi(argv[++i]);
    } else if (arg == "--start-y" && i + 1 < argc) {
      startY = std::atoi(argv[++i]);
    } else if (arg == "--start-dir" && i + 1 < argc) {
      std::string d = argv[++i];
      if (!d.empty()) orientation = static_cast<char>(std::toupper(static_cast<unsigned char>(d[0])));
    } else if (arg == "--rounds" && i + 1 < argc) {
      int r = std::atoi(argv[++i]);
      if (r >= 0 && r <= 10) Exploration_Rounds = r;
    } else if (arg == "--calibration-only") {
      g_calibrationOnly = true;
    } else if (arg == "--final-run") {
      g_finalRunMode = true;
    } else if (arg == "--allow-unknown") {
      g_allowUnknownInFinalRun = true;
    } else if (arg == "--strict-usi-parity") {
      g_strictUsiParity = true;
    } else if (arg == "--explore-strategy" && i + 1 < argc) {
      g_exploreStrategy = argv[++i];
    } else if (arg == "--route-opt" && i + 1 < argc) {
      g_routeOptimization = argv[++i];
    } else if (arg == "--load-map" && i + 1 < argc) {
      g_loadMapPath = argv[++i];
    } else if (arg == "--dump-map" && i + 1 < argc) {
      g_dumpMapPath = argv[++i];
    } else if (arg == "--maze-hash" && i + 1 < argc) {
      g_mazeHash = argv[++i];
    } else if (arg == "--goals" && i + 1 < argc) {
      std::vector<std::pair<int, int>> goals;
      std::stringstream ss(argv[++i]);
      std::string item;
      while (std::getline(ss, item, ';')) {
        auto comma = item.find(',');
        if (comma != std::string::npos) {
          int gx = std::atoi(item.substr(0, comma).c_str());
          int gy = std::atoi(item.substr(comma + 1).c_str());
          if (gx >= 0 && gx < MAZE_SIZE && gy >= 0 && gy < MAZE_SIZE) {
            goals.emplace_back(gx, gy);
          }
        }
      }
      if (!goals.empty()) {
        simConfigureGoals(goals);
      }
    }
  }
}

int main(int argc, char** argv) {
  int simWidth = hal_mazeWidth();
  int simHeight = hal_mazeHeight();

  if (simWidth != MAZE_SIZE || simHeight != MAZE_SIZE) {
    hal_log("[SIM] ERROR: Maze dimensions (" + std::to_string(simWidth) + "x" +
            std::to_string(simHeight) + ") do not match firmware MAZE_SIZE (" +
            std::to_string(MAZE_SIZE) + "x" + std::to_string(MAZE_SIZE) + ").");
    return 2;
  }

  parseArgs(argc, argv);

  if (g_strictUsiParity) {
    startX = 0;
    startY = 0;
    orientation = 'N';
    Exploration_Rounds = 2;
  }

  x = startX;
  y = startY;

  hal_log("[SIM] Firmware initialized: MAZE_SIZE=" + std::to_string(MAZE_SIZE) +
          " start=(" + std::to_string(startX) + "," + std::to_string(startY) +
          ") orientation=" + std::string(1, orientation) +
          " rounds=" + std::to_string(Exploration_Rounds) +
          " route_opt=" + g_routeOptimization +
          " final_run=" + std::string(g_finalRunMode ? "true" : "false") +
          " strict_usi_parity=" + std::string(g_strictUsiParity ? "true" : "false"));

  if (g_finalRunMode) {
    g_executionPhase = "FINAL_RUN";
    if (g_loadMapPath.empty()) {
      hal_log("[SIM] ERROR: --final-run requires --load-map <path>.");
      return 3;
    }
    if (!loadDiscoveredMapFromFile(g_loadMapPath)) {
      return 3;
    }
    // Re-apply explicit CLI start pose if supplied (loadDiscoveredMapFromFile also reads START)
    parseArgs(argc, argv);
    x = startX;
    y = startY;

    hal_log("[SIM] Final run mode active: searchMode=FIND_CENTRE start=(" +
            std::to_string(x) + "," + std::to_string(y) + ") dir=" +
            std::string(1, orientation) + " route_opt=" + g_routeOptimization);
    searchMode = FIND_CENTRE;
    findGoal();
    if (simDidCrash() || !isGoal(x, y)) {
      hal_log("[SIM] Final run failed to reach goal.");
      return 1;
    }
    hal_log("[SIM] Final run complete. Final cell=(" + std::to_string(x) + "," +
            std::to_string(y) + ")");
    return 0;
  }

  if (g_strictUsiParity) {
    initOriginalUsiStartingCell();
  } else {
    senseInitialCell();
  }

  if (g_calibrationOnly) {
    g_executionPhase = "CALIBRATION";
    hal_log("[SIM] Calibration mode active: strategy=" + g_exploreStrategy);
    searchMode = FIND_CENTRE;
    findGoal();
    if (simDidCrash()) return 1;

    if (g_exploreStrategy == "exhaustive") {
      hal_log("[SIM] Continuing with exhaustive reachable-cell exploration");
      exploreExhaustive();
      if (simDidCrash()) return 1;
    }

    hal_log("[SIM] Calibration return to start: FIND_START");
    searchMode = FIND_START;
    findGoal();
    if (simDidCrash()) return 1;

    if (!g_dumpMapPath.empty()) {
      dumpDiscoveredMapToFile(g_dumpMapPath, g_mazeHash);
    }

    hal_log("[SIM] Calibration complete. Final cell=(" + std::to_string(x) + "," +
            std::to_string(y) + ")");
    return 0;
  }

  g_executionPhase = "SANDBOX";
  for (int round = 1; round <= Exploration_Rounds; round++) {
    hal_log("[SIM] Exploration round " + std::to_string(round) + ": FIND_CENTRE");
    searchMode = FIND_CENTRE;
    findGoal();
    if (simDidCrash() || !isGoal(x, y)) {
      hal_log("[SIM] Aborting: failed to reach goal in round " + std::to_string(round));
      return 1;
    }

    hal_log("[SIM] Exploration round " + std::to_string(round) + ": FIND_START");
    searchMode = FIND_START;
    findGoal();
    if (simDidCrash() || !isGoal(x, y)) {
      hal_log("[SIM] Aborting: failed to return to start in round " + std::to_string(round));
      return 1;
    }
  }

  hal_log("[SIM] Final speed run: FIND_CENTRE");
  searchMode = FIND_CENTRE;
  findGoal();
  if (simDidCrash() || !isGoal(x, y)) {
    hal_log("[SIM] Aborting: failed to reach goal on final run.");
    return 1;
  }

  hal_log("[SIM] Navigation complete. Final cell=(" + std::to_string(x) + "," +
          std::to_string(y) + ")");
  return 0;
}
