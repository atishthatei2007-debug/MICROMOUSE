#ifndef CELL_H
#define CELL_H

struct Coordinates {
    int x, y;
};

enum WallState {
    WALL_UNKNOWN = 0,
    WALL_OPEN = 1,
    WALL_PRESENT = 2
};

class Cell {
  public:
    Cell();  // Constructor

    // Setters
    void sethasBeenExplored(bool status);
    void setNorthWall(bool wall);
    void setSouthWall(bool wall);
    void setWestWall(bool wall);
    void setEastWall(bool wall);
    void setFloodFillCost(int cost);

    void setNorthKnowledge(WallState state);
    void setSouthKnowledge(WallState state);
    void setWestKnowledge(WallState state);
    void setEastKnowledge(WallState state);

    // Getters
    bool getHasBeenExplored();
    bool hasNorthWall();
    bool hasSouthWall();
    bool hasWestWall();
    bool hasEastWall();
    int getFloodFillCost();

    WallState getNorthKnowledge() const;
    WallState getSouthKnowledge() const;
    WallState getWestKnowledge() const;
    WallState getEastKnowledge() const;

  private:
    bool northWall, southWall, westWall, eastWall, hasBeenExplored;
    WallState northKnowledge, southKnowledge, westKnowledge, eastKnowledge;
    int floodFillCost;
};

#endif  // CELL_H
