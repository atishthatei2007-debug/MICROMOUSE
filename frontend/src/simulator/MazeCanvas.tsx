import React, { useMemo, useRef, useState } from 'react';
import {
  Eye,
  EyeOff,
  Maximize2,
  MousePointerClick,
  Pencil,
  Route,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import type { CellCoord, MazeData, SimulationSnapshot } from '../types';

interface MazeCanvasProps {
  maze: MazeData;
  snapshot: SimulationSnapshot | null;
  editMode: 'none' | 'walls' | 'start' | 'goals';
  onEditModeChange: (mode: 'none' | 'walls' | 'start' | 'goals') => void;
  onToggleWall: (x: number, y: number, dir: 'n' | 'e' | 's' | 'w') => void;
  onSetStart: (x: number, y: number) => void;
  onToggleGoal: (x: number, y: number) => void;
  isRunning: boolean;
  savedRouteCells?: CellCoord[];
  showSavedRoute?: boolean;
  readOnly?: boolean;
}

const MMS_COLOR_MAP: Record<string, string> = {
  k: 'rgba(15, 23, 42, 0.85)',
  b: 'rgba(37, 99, 235, 0.35)',
  a: 'rgba(148, 163, 184, 0.25)',
  c: 'rgba(6, 182, 212, 0.42)',
  g: 'rgba(34, 197, 94, 0.35)',
  o: 'rgba(249, 115, 22, 0.35)',
  r: 'rgba(239, 68, 68, 0.38)',
  w: 'rgba(248, 250, 252, 0.25)',
  y: 'rgba(234, 179, 8, 0.32)',
  B: 'rgba(30, 58, 138, 0.45)',
  C: 'rgba(14, 116, 144, 0.26)',
  A: 'rgba(30, 41, 59, 0.55)',
  G: 'rgba(20, 83, 45, 0.45)',
  O: 'rgba(124, 45, 18, 0.45)',
  R: 'rgba(127, 29, 29, 0.45)',
  V: 'rgba(88, 28, 135, 0.45)',
  Y: 'rgba(113, 63, 18, 0.45)',
};

const DIR_DEG: Record<string, number> = {
  N: 0,
  NE: 45,
  E: 90,
  SE: 135,
  S: 180,
  SW: 225,
  W: 270,
  NW: 315,
};

export const MazeCanvas: React.FC<MazeCanvasProps> = ({
  maze,
  snapshot,
  editMode,
  onEditModeChange,
  onToggleWall,
  onSetStart,
  onToggleGoal,
  isRunning,
  savedRouteCells,
  showSavedRoute = true,
  readOnly = false,
}) => {
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [dragging, setDragging] = useState(false);
  const dragStart = useRef({ x: 0, y: 0, panX: 0, panY: 0 });

  const [showTruthOverlay, setShowTruthOverlay] = useState(true);
  const [showFloodCosts, setShowFloodCosts] = useState(true);
  const [showTrail, setShowTrail] = useState(true);
  const [knowledgeOnly, setKnowledgeOnly] = useState(false);

  const cellPx = useMemo(() => {
    const maxDim = Math.max(maze.width, maze.height);
    return maxDim <= 8 ? 48 : maxDim <= 16 ? 28 : 22;
  }, [maze.width, maze.height]);

  const pad = 28;
  const svgW = maze.width * cellPx + pad * 2;
  const svgH = maze.height * cellPx + pad * 2;

  // Convert MMS (x, y) where (0,0) is bottom-left to SVG top-left coordinates
  const cellToSvg = (cx: number, cy: number) => ({
    x: pad + cx * cellPx,
    y: pad + (maze.height - 1 - cy) * cellPx,
  });

  const visitedSet = useMemo(() => {
    const s = new Set<string>();
    snapshot?.visited_cells.forEach(([vx, vy]) => s.add(`${vx},${vy}`));
    return s;
  }, [snapshot]);

  const goalSet = useMemo(() => {
    const s = new Set<string>();
    maze.goals.forEach((g) => s.add(`${g.x},${g.y}`));
    return s;
  }, [maze.goals]);

  const trailPath = useMemo(() => {
    if (!snapshot?.trail.length) return '';
    return snapshot.trail
      .map((pt, idx) => {
        const p = cellToSvg(pt.x, pt.y);
        const cx = p.x + cellPx / 2;
        const cy = p.y + cellPx / 2;
        return `${idx === 0 ? 'M' : 'L'} ${cx.toFixed(1)} ${cy.toFixed(1)}`;
      })
      .join(' ');
  }, [snapshot, cellPx, maze.height]);

  const savedRoutePath = useMemo(() => {
    if (!savedRouteCells?.length) return '';
    return savedRouteCells
      .map((pt, idx) => {
        const p = cellToSvg(pt.x, pt.y);
        const cx = p.x + cellPx / 2;
        const cy = p.y + cellPx / 2;
        return `${idx === 0 ? 'M' : 'L'} ${cx.toFixed(1)} ${cy.toFixed(1)}`;
      })
      .join(' ');
  }, [savedRouteCells, cellPx, maze.height]);

  const robotX = snapshot ? snapshot.robot.x : maze.start.x;
  const robotY = snapshot ? snapshot.robot.y : maze.start.y;
  const robotDir = snapshot ? snapshot.robot.orientation : maze.start.orientation;
  const robotCenter = (() => {
    const p = cellToSvg(robotX, robotY);
    return { x: p.x + cellPx / 2, y: p.y + cellPx / 2 };
  })();
  const robotAngle = DIR_DEG[robotDir] ?? 0;

  const handleWheel = (e: React.WheelEvent) => {
    e.preventDefault();
    const delta = e.deltaY < 0 ? 0.1 : -0.1;
    setZoom((z) => Math.max(0.5, Math.min(2.6, Number((z + delta).toFixed(2)))));
  };

  const handleMouseDown = (e: React.MouseEvent) => {
    if (editMode !== 'none' || e.button !== 0) return;
    setDragging(true);
    dragStart.current = { x: e.clientX, y: e.clientY, panX: pan.x, panY: pan.y };
  };

  const handleMouseMove = (e: React.MouseEvent) => {
    if (!dragging) return;
    setPan({
      x: dragStart.current.panX + (e.clientX - dragStart.current.x),
      y: dragStart.current.panY + (e.clientY - dragStart.current.y),
    });
  };

  const handleMouseUp = () => setDragging(false);

  return (
    <div className="relative flex flex-col h-full w-full bg-[#1E293B] rounded-xl border border-[#CBD5E1] shadow-sm overflow-hidden select-none">
      {/* Simulator Canvas Header Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 bg-[#FFFFFF] border-b border-[#E2D9CE] z-10">
        <div className="flex items-center gap-1.5">
          {!readOnly && (
            <>
              <button
                type="button"
                disabled={isRunning}
                onClick={() => onEditModeChange(editMode === 'walls' ? 'none' : 'walls')}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-xs font-semibold transition ${
                  editMode === 'walls'
                    ? 'bg-[#EA6C1A] text-white border-[#C2530E]'
                    : 'bg-[#FAF6F0] text-[#1E293B] border-[#D6CCC2] hover:bg-[#F3ECE2]'
                } disabled:opacity-40`}
                title="Click cell boundaries to add or remove walls"
              >
                <Pencil className="w-3.5 h-3.5" />
                Edit Walls
              </button>
              <button
                type="button"
                disabled={isRunning}
                onClick={() => onEditModeChange(editMode === 'start' ? 'none' : 'start')}
                className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg border text-xs font-semibold transition ${
                  editMode === 'start'
                    ? 'bg-[#16A34A] text-white border-[#15803D]'
                    : 'bg-[#FAF6F0] text-[#1E293B] border-[#D6CCC2] hover:bg-[#F3ECE2]'
                } disabled:opacity-40`}
                title="Click a cell to set robot start position"
              >
                <MousePointerClick className="w-3.5 h-3.5" />
                Start
              </button>
              <button
                type="button"
                disabled={isRunning}
                onClick={() => onEditModeChange(editMode === 'goals' ? 'none' : 'goals')}
                className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg border text-xs font-semibold transition ${
                  editMode === 'goals'
                    ? 'bg-[#FFF3E6] text-[#C2530E] border-[#EA6C1A]'
                    : 'bg-[#FAF6F0] text-[#1E293B] border-[#D6CCC2] hover:bg-[#F3ECE2]'
                } disabled:opacity-40`}
                title="Click cells to toggle goal cells"
              >
                Goal
              </button>
            </>
          )}
        </div>

        {/* Layer toggles */}
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <button
            type="button"
            onClick={() => setKnowledgeOnly((v) => !v)}
            className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg border font-medium transition ${
              knowledgeOnly
                ? 'bg-[#334155] text-white border-[#334155]'
                : 'bg-[#FAF6F0] text-[#1E293B] border-[#D6CCC2] hover:bg-[#F3ECE2]'
            }`}
            title="Show only the robot's internal discovered map vs ground-truth track"
          >
            {knowledgeOnly ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
            {knowledgeOnly ? 'Robot Map Only' : 'Truth + Known'}
          </button>
          {!knowledgeOnly && (
            <button
              type="button"
              onClick={() => setShowTruthOverlay((v) => !v)}
              className={`px-2 py-1 rounded-lg border font-medium transition ${
                showTruthOverlay
                  ? 'bg-[#F5E6D3] text-[#9A3412] border-[#FDBA74]'
                  : 'bg-[#FFFFFF] text-[#64748B] border-[#E2D9CE]'
              }`}
            >
              Undiscovered Walls
            </button>
          )}
          <button
            type="button"
            onClick={() => setShowFloodCosts((v) => !v)}
            className={`px-2 py-1 rounded-lg border font-medium transition ${
              showFloodCosts
                ? 'bg-[#FFF3E6] text-[#C2530E] border-[#FDBA74]'
                : 'bg-[#FFFFFF] text-[#64748B] border-[#E2D9CE]'
            }`}
          >
            Flood Costs
          </button>
          <button
            type="button"
            onClick={() => setShowTrail((v) => !v)}
            className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg border font-medium transition ${
              showTrail
                ? 'bg-sky-50 text-sky-700 border-sky-200'
                : 'bg-[#FFFFFF] text-[#64748B] border-[#E2D9CE]'
            }`}
          >
            <Route className="w-3.5 h-3.5" />
            Trail
          </button>

          <div className="flex items-center gap-1 ml-1 pl-2 border-l border-[#E2D9CE]">
            <button
              type="button"
              onClick={() => setZoom((z) => Math.max(0.5, Number((z - 0.15).toFixed(2))))}
              className="p-1 rounded-md bg-[#FAF6F0] hover:bg-[#F3ECE2] border border-[#D6CCC2] text-[#475569]"
              title="Zoom Out"
            >
              <ZoomOut className="w-3.5 h-3.5" />
            </button>
            <span className="w-10 text-center font-mono text-[11px] font-semibold text-[#1E293B]">
              {Math.round(zoom * 100)}%
            </span>
            <button
              type="button"
              onClick={() => setZoom((z) => Math.min(2.6, Number((z + 0.15).toFixed(2))))}
              className="p-1 rounded-md bg-[#FAF6F0] hover:bg-[#F3ECE2] border border-[#D6CCC2] text-[#475569]"
              title="Zoom In"
            >
              <ZoomIn className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={() => {
                setZoom(1);
                setPan({ x: 0, y: 0 });
              }}
              className="p-1 rounded-md bg-[#FAF6F0] hover:bg-[#F3ECE2] border border-[#D6CCC2] text-[#475569]"
              title="Reset View"
            >
              <Maximize2 className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </div>

      {/* Main Viewport */}
      <div
        className={`relative flex-1 flex items-center justify-center overflow-hidden ${
          editMode === 'none' ? (dragging ? 'cursor-grabbing' : 'cursor-grab') : 'cursor-crosshair'
        }`}
        onWheel={handleWheel}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
        onMouseLeave={handleMouseUp}
      >
        {editMode !== 'none' && (
          <div className="absolute top-2.5 left-1/2 -translate-x-1/2 z-20 px-3 py-1 rounded-full bg-slate-950/90 border border-amber-500/50 text-[11px] text-amber-200 shadow-lg pointer-events-none">
            {editMode === 'goals' && 'Goal Picker Active: Click any cell on the maze to toggle it as a Goal.'}
            {editMode === 'start' && 'Start Picker Active: Click any cell on the maze to set Start position.'}
            {editMode === 'walls' && 'Wall Editor Active: Click any cell boundary to add or remove a wall.'}
          </div>
        )}
        {/* Subtle technical grid backdrop */}
        <div
          className="absolute inset-0 opacity-20 pointer-events-none"
          style={{
            backgroundImage:
              'radial-gradient(circle at 1px 1px, rgba(56, 189, 248, 0.35) 1px, transparent 0)',
            backgroundSize: '24px 24px',
          }}
        />

        <div
          style={{
            transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
            transformOrigin: 'center center',
            transition: dragging ? 'none' : 'transform 120ms ease-out',
          }}
        >
          <svg
            width={svgW}
            height={svgH}
            viewBox={`0 0 ${svgW} ${svgH}`}
            className="drop-shadow-[0_0_28px_rgba(8,145,178,0.12)]"
          >
            {/* Outer arena base — Brushed Gunmetal Slate */}
            <rect
              x={pad}
              y={pad}
              width={maze.width * cellPx}
              height={maze.height * cellPx}
              fill="#263347"
              stroke="#475569"
              strokeWidth={1.5}
              rx={4}
            />

            {/* Coordinate axis labels */}
            {Array.from({ length: maze.width }).map((_, x) => (
              <text
                key={`cx-${x}`}
                x={pad + x * cellPx + cellPx / 2}
                y={svgH - 8}
                textAnchor="middle"
                className="fill-slate-400 font-mono"
                fontSize={9}
              >
                {x}
              </text>
            ))}
            {Array.from({ length: maze.height }).map((_, y) => (
              <text
                key={`cy-${y}`}
                x={12}
                y={pad + (maze.height - 1 - y) * cellPx + cellPx / 2 + 3}
                textAnchor="middle"
                className="fill-slate-400 font-mono"
                fontSize={9}
              >
                {y}
              </text>
            ))}

            {/* Cells */}
            {Array.from({ length: maze.width }).map((_, x) =>
              Array.from({ length: maze.height }).map((__, y) => {
                const pos = cellToSvg(x, y);
                const key = `${x},${y}`;
                const isStart = maze.start.x === x && maze.start.y === y;
                const isGoal = goalSet.has(key);
                const isVisited = visitedSet.has(key);
                const mmsColor = snapshot?.tile_colors[key];
                const floodText = snapshot?.tile_texts[key];

                let fill = '#263347';
                if (isVisited) fill = 'rgba(56, 189, 248, 0.14)';
                if (mmsColor && MMS_COLOR_MAP[mmsColor]) fill = MMS_COLOR_MAP[mmsColor];
                if (isStart) fill = 'rgba(34, 197, 94, 0.24)';
                if (isGoal) fill = 'rgba(255, 138, 50, 0.26)';

                return (
                  <g
                    key={`cell-${x}-${y}`}
                    onClick={() => {
                      if (editMode === 'start') onSetStart(x, y);
                      else if (editMode === 'goals') onToggleGoal(x, y);
                    }}
                  >
                    <rect
                      x={pos.x}
                      y={pos.y}
                      width={cellPx}
                      height={cellPx}
                      fill={fill}
                      stroke="#334155"
                      strokeWidth={0.75}
                    />
                    {isStart && (
                      <text
                        x={pos.x + 4}
                        y={pos.y + 10}
                        fontSize={8}
                        className="fill-emerald-400 font-mono font-bold pointer-events-none"
                      >
                        S
                      </text>
                    )}
                    {isGoal && (
                      <text
                        x={pos.x + cellPx - 10}
                        y={pos.y + 10}
                        fontSize={8}
                        className="fill-amber-400 font-mono font-bold pointer-events-none"
                      >
                        G
                      </text>
                    )}
                    {showFloodCosts && floodText && (
                      <text
                        x={pos.x + cellPx / 2}
                        y={pos.y + cellPx / 2 + 3.5}
                        textAnchor="middle"
                        fontSize={maze.width > 12 ? 8.5 : 11}
                        className="fill-cyan-200/80 font-mono pointer-events-none"
                      >
                        {floodText}
                      </text>
                    )}
                  </g>
                );
              })
            )}

            {/* Ground truth walls (undiscovered or preview) & known walls */}
            {Array.from({ length: maze.width }).map((_, x) =>
              Array.from({ length: maze.height }).map((__, y) => {
                const pos = cellToSvg(x, y);
                const truth = maze.walls[x]?.[y];
                const known = snapshot?.known_walls?.[x]?.[y];
                if (!truth) return null;

                const renderEdge = (
                  dir: 'n' | 'e' | 's' | 'w',
                  x1: number,
                  y1: number,
                  x2: number,
                  y2: number
                ) => {
                  const hasTruth = truth[dir];
                  const knownVal = known ? known[dir] : null; // true = known wall, false = known open, null = unknown

                  let stroke = 'transparent';
                  let strokeWidth = 2;
                  let dash: string | undefined = undefined;

                  if (!snapshot) {
                    // Static / editor view: show truth walls clearly
                    if (hasTruth) {
                      stroke = '#e2e8f0';
                      strokeWidth = 3;
                    }
                  } else if (knownVal === true) {
                    // Discovered wall (bright cyan/amber MMS style)
                    stroke = '#22d3ee';
                    strokeWidth = 3.2;
                  } else if (knownVal === false) {
                    // Known open passage — very subtle indicator
                    stroke = 'rgba(34, 197, 94, 0.12)';
                    strokeWidth = 1;
                  } else if (!knowledgeOnly && showTruthOverlay && hasTruth) {
                    // Undiscovered ground-truth wall
                    stroke = 'rgba(148, 163, 184, 0.34)';
                    strokeWidth = 2.2;
                    dash = '4 3';
                  }

                  return (
                    <g key={`edge-${x}-${y}-${dir}`}>
                      {stroke !== 'transparent' && (
                        <line
                          x1={x1}
                          y1={y1}
                          x2={x2}
                          y2={y2}
                          stroke={stroke}
                          strokeWidth={strokeWidth}
                          strokeDasharray={dash}
                          strokeLinecap="round"
                        />
                      )}
                      {editMode === 'walls' && (
                        <line
                          x1={x1}
                          y1={y1}
                          x2={x2}
                          y2={y2}
                          stroke="transparent"
                          strokeWidth={11}
                          className="cursor-pointer hover:stroke-cyan-400/50"
                          onClick={(e) => {
                            e.stopPropagation();
                            onToggleWall(x, y, dir);
                          }}
                        />
                      )}
                    </g>
                  );
                };

                return (
                  <g key={`walls-${x}-${y}`}>
                    {renderEdge('n', pos.x, pos.y, pos.x + cellPx, pos.y)}
                    {renderEdge('w', pos.x, pos.y, pos.x, pos.y + cellPx)}
                    {y === 0 && renderEdge('s', pos.x, pos.y + cellPx, pos.x + cellPx, pos.y + cellPx)}
                    {x === maze.width - 1 &&
                      renderEdge('e', pos.x + cellPx, pos.y, pos.x + cellPx, pos.y + cellPx)}
                  </g>
                );
              })
            )}

            {/* Corner posts */}
            {Array.from({ length: maze.width + 1 }).map((_, ix) =>
              Array.from({ length: maze.height + 1 }).map((__, iy) => (
                <circle
                  key={`post-${ix}-${iy}`}
                  cx={pad + ix * cellPx}
                  cy={pad + iy * cellPx}
                  r={1.8}
                  fill="#475569"
                />
              ))
            )}

            {/* Saved Shortest Route Overlay (Competition Mode) */}
            {showSavedRoute && savedRoutePath && (
              <path
                d={savedRoutePath}
                fill="none"
                stroke="#FF8A32"
                strokeWidth={3.4}
                strokeDasharray="6 4"
                strokeOpacity={0.95}
                strokeLinejoin="round"
                strokeLinecap="round"
              />
            )}

            {/* Movement Trail */}
            {showTrail && trailPath && (
              <path
                d={trailPath}
                fill="none"
                stroke="#00F0FF"
                strokeWidth={2.2}
                strokeOpacity={0.7}
                strokeLinejoin="round"
                strokeLinecap="round"
              />
            )}

            {/* Animated Robot Body */}
            <g
              style={{
                transform: `translate(${robotCenter.x}px, ${robotCenter.y}px) rotate(${robotAngle}deg)`,
                transition: 'transform 95ms linear',
              }}
            >
              {/* Sensor beams */}
              {snapshot && (
                <>
                  <line
                    x1={0}
                    y1={-cellPx * 0.28}
                    x2={0}
                    y2={-cellPx * 0.48}
                    stroke={snapshot.sensors.front ? '#FF5C68' : '#35D07F'}
                    strokeWidth={2.2}
                    strokeOpacity={0.9}
                  />
                  <line
                    x1={-cellPx * 0.25}
                    y1={0}
                    x2={-cellPx * 0.45}
                    y2={0}
                    stroke={snapshot.sensors.left ? '#FF5C68' : '#35D07F'}
                    strokeWidth={2.2}
                    strokeOpacity={0.85}
                  />
                  <line
                    x1={cellPx * 0.25}
                    y1={0}
                    x2={cellPx * 0.45}
                    y2={0}
                    stroke={snapshot.sensors.right ? '#FF5C68' : '#35D07F'}
                    strokeWidth={2.2}
                    strokeOpacity={0.85}
                  />
                </>
              )}

              {/* Wheels */}
              <rect
                x={-cellPx * 0.31}
                y={-cellPx * 0.14}
                width={cellPx * 0.1}
                height={cellPx * 0.28}
                rx={2}
                fill="#111C2E"
                stroke="#8EA3BD"
                strokeWidth={1}
              />
              <rect
                x={cellPx * 0.21}
                y={-cellPx * 0.14}
                width={cellPx * 0.1}
                height={cellPx * 0.28}
                rx={2}
                fill="#111C2E"
                stroke="#8EA3BD"
                strokeWidth={1}
              />

              {/* Chassis — Track Vision Racing Orange */}
              <polygon
                points={`0,${-cellPx * 0.33} ${cellPx * 0.23},${-cellPx * 0.08} ${cellPx * 0.23},${cellPx * 0.25} ${-cellPx * 0.23},${cellPx * 0.25} ${-cellPx * 0.23},${-cellPx * 0.08}`}
                fill={snapshot?.robot.crashed ? '#FF5C68' : '#FF8A32'}
                stroke="#FFF9F3"
                strokeWidth={1.5}
              />
              {/* Heading chevron */}
              <circle cx={0} cy={-cellPx * 0.15} r={cellPx * 0.06} fill="#0B1220" />
            </g>
          </svg>
        </div>
      </div>

      {/* Legend footer bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5 bg-[#FFFFFF] border-t border-[#E2D9CE] text-[11px] font-medium text-[#475569] shrink-0">
        <div className="flex flex-wrap items-center gap-3">
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3 h-0.5 bg-sky-500 inline-block" /> Known Wall
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3 h-0.5 border-t border-dashed border-[#64748B] inline-block" /> Undiscovered Wall
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rounded-xs bg-emerald-500/80 border border-emerald-700 inline-block" /> Start
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rounded-xs bg-[#FF8A32] border border-[#EA6C1A] inline-block" /> Goal
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rounded-xs bg-sky-200 border border-sky-400 inline-block" /> Visited
          </span>
        </div>
        <span className="font-mono text-[10px] font-semibold text-[#EA6C1A]">
          GRID {maze.width}×{maze.height}
        </span>
      </div>
    </div>
  );
};
