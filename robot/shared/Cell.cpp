#include "Headers/Cell.h"


// Constructor
Cell::Cell() {
  northWall = false;
  southWall = false;
  westWall = false;
  eastWall = false;
  hasBeenExplored = false;
  northKnowledge = WALL_UNKNOWN;
  southKnowledge = WALL_UNKNOWN;
  westKnowledge = WALL_UNKNOWN;
  eastKnowledge = WALL_UNKNOWN;
  floodFillCost = -1;
}

// Setters
void Cell::sethasBeenExplored(bool status) {
  hasBeenExplored = status;
}

void Cell::setNorthWall(bool wall) {
  northWall = wall;
}

void Cell::setSouthWall(bool wall) {
  southWall = wall;
}

void Cell::setWestWall(bool wall) {
  westWall = wall;
}

void Cell::setEastWall(bool wall) {
  eastWall = wall;
}

void Cell::setFloodFillCost(int cost) {
  floodFillCost = cost;
}

void Cell::setNorthKnowledge(WallState state) {
  northKnowledge = state;
}

void Cell::setSouthKnowledge(WallState state) {
  southKnowledge = state;
}

void Cell::setWestKnowledge(WallState state) {
  westKnowledge = state;
}

void Cell::setEastKnowledge(WallState state) {
  eastKnowledge = state;
}

// Getters
bool Cell::getHasBeenExplored() {
  return hasBeenExplored;
}

bool Cell::hasNorthWall() {
  return northWall;
}

bool Cell::hasSouthWall() {
  return southWall;
}

bool Cell::hasWestWall() {
  return westWall;
}

bool Cell::hasEastWall() {
  return eastWall;
}

int Cell::getFloodFillCost() {
  return floodFillCost;
}

WallState Cell::getNorthKnowledge() const {
  return northKnowledge;
}

WallState Cell::getSouthKnowledge() const {
  return southKnowledge;
}

WallState Cell::getWestKnowledge() const {
  return westKnowledge;
}

WallState Cell::getEastKnowledge() const {
  return eastKnowledge;
}
