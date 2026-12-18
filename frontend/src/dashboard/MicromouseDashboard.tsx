import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Code2,
  Compass,
  Cpu,
  Download,
  Hammer,
  Pause,
  Play,
  Radar,
  RotateCcw,
  Square,
  StepForward,
  Trash2,
  Trophy,
  Upload,
} from 'lucide-react';
import { FirmwareEditorPanel } from '../code-editor/FirmwareEditorPanel';
import { CompetitionWorkspace } from '../competition/CompetitionWorkspace';
import { useSimulationSocket } from '../hooks/useSimulationSocket';
import { TrackUploadModal } from '../maze-editor/TrackUploadModal';
import { api } from '../services/api';
import { MazeCanvas } from '../simulator/MazeCanvas';
import type {
  CompileResult,
  FirmwareProject,
  LogEntry,
  MazeData,
  MazeValidationResult,
  Orientation,
} from '../types';

export const MicromouseDashboard: React.FC = () => {
  const [presets, setPresets] = useState<MazeData[]>([]);
  const [maze, setMaze] = useState<MazeData | null>(null);
  const [validation, setValidation] = useState<MazeValidationResult | null>(null);

  const [projects, setProjects] = useState<FirmwareProject[]>([]);
  const [activeProjectId, setActiveProjectId] = useState<string>('usi-27-default');
  const [firmwareProfileSize, setFirmwareProfileSize] = useState<number>(8);
  const [explorationRounds, setExplorationRounds] = useState<number>(2);
  const [strictUsiParity, setStrictUsiParity] = useState<boolean>(false);
  const [speed, setSpeed] = useState<number>(60);

  const [centerTab, setCenterTab] = useState<'simulator' | 'code'>('simulator');
  const [appMode, setAppMode] = useState<'sandbox' | 'competition'>('sandbox');
  const [bottomTab, setBottomTab] = useState<'all' | 'build' | 'runtime' | 'error' | 'events'>('all');
  const [editMode, setEditMode] = useState<'none' | 'walls' | 'start' | 'goals'>('none');
  const [uploadModalOpen, setUploadModalOpen] = useState(false);
  const [goalInputX, setGoalInputX] = useState<number>(3);
  const [goalInputY, setGoalInputY] = useState<number>(3);

  const [buildLogs, setBuildLogs] = useState<LogEntry[]>([]);
  const [building, setBuilding] = useState(false);

  const {
    connected,
    snapshot,
    status,
    navMode,
    logs,
    moveHistory,
    appendLog,
    startSimulation,
    pauseSimulation,
    resumeSimulation,
    stepForward,
    stopSimulation,
    setSpeed: sendSpeed,
    clearHistory,
  } = useSimulationSocket();

  const activeProject = useMemo(
    () => projects.find((p) => p.id === activeProjectId) || projects[0] || null,
    [projects, activeProjectId]
  );

  // Initial load
  useEffect(() => {
    (async () => {
      try {
        const [presetList, projList] = await Promise.all([
          api.getPresets(),
          api.listFirmwareProjects(),
        ]);
        setPresets(presetList);
        if (presetList.length > 0) {
          setMaze(presetList[0]);
          setFirmwareProfileSize(presetList[0].width);
        }
        setProjects(projList);
        if (projList.length > 0) {
          setActiveProjectId(projList[0].id);
          setExplorationRounds(projList[0].exploration_rounds);
        }
      } catch (err) {
        appendLog('error', `Initialization failed: ${err instanceof Error ? err.message : String(err)}`);
      }
    })();
  }, [appendLog]);

  // Re-validate maze whenever maze or firmware profile changes
  useEffect(() => {
    if (!maze) return;
    let cancelled = false;
    api
      .validateMaze(maze, firmwareProfileSize)
      .then((res) => {
        if (!cancelled) setValidation(res);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [maze, firmwareProfileSize]);

  const isRunning = status === 'RUNNING' || status === 'PAUSED';

  const handleCompile = useCallback(
    async (sizeOverride?: number): Promise<boolean> => {
      if (!activeProject) return false;
      const targetSize = sizeOverride ?? firmwareProfileSize;
      setBuilding(true);
      try {
        const res = await api.compileFirmware(activeProject.id, targetSize);
        const now = new Date().toLocaleTimeString('en-US', { hour12: false });
        setBuildLogs((prev) => [
          ...prev.slice(-100),
          {
            id: Date.now(),
            timestamp: now,
            channel: res.success ? 'build' : 'error',
            message: res.success
              ? `[BUILD OK] ${activeProject.name} (${targetSize}×${targetSize}) compiled in ${res.duration_ms}ms.`
              : `[BUILD FAILED] ${res.errors.join(' | ') || res.stderr}`,
          },
        ]);
        if (res.stderr && res.success) {
          appendLog('build', res.stderr);
        }
        const refreshed = await api.listFirmwareProjects();
        setProjects(refreshed);
        return res.success;
      } catch (err) {
        appendLog('error', `Build error: ${err instanceof Error ? err.message : String(err)}`);
        return false;
      } finally {
        setBuilding(false);
      }
    },
    [activeProject, firmwareProfileSize, appendLog]
  );

  const handleCompileResult = useCallback((res: CompileResult) => {
    const now = new Date().toLocaleTimeString('en-US', { hour12: false });
    setBuildLogs((prev) => [
      ...prev.slice(-100),
      {
        id: Date.now(),
        timestamp: now,
        channel: res.success ? 'build' : 'error',
        message: res.success
          ? `[BUILD OK] Compiled for ${res.maze_size}×${res.maze_size} in ${res.duration_ms}ms.`
          : `[BUILD FAILED] ${res.stderr || res.errors.join(' | ')}`,
      },
    ]);
  }, []);

  const canRun = Boolean(
    maze &&
      activeProject &&
      validation?.valid &&
      validation?.firmware_compatible &&
      !building
  );

  const handleRun = () => {
    if (!maze || !activeProject) return;
    if (!validation?.valid || !validation?.firmware_compatible) {
      appendLog(
        'error',
        validation?.firmware_compatibility_error || validation?.errors.join('; ') || 'Maze invalid.'
      );
      return;
    }
    setEditMode('none');
    setCenterTab('simulator');
    startSimulation({
      maze,
      projectId: activeProject.id,
      mazeSizeProfile: firmwareProfileSize,
      explorationRounds: strictUsiParity ? 2 : explorationRounds,
      speed,
      stepMode: false,
      strictUsiParity,
    });
  };

  const handleStep = () => {
    if (!maze || !activeProject) return;
    if (!isRunning) {
      if (!validation?.valid || !validation?.firmware_compatible) return;
      setEditMode('none');
      setCenterTab('simulator');
      startSimulation({
        maze,
        projectId: activeProject.id,
        mazeSizeProfile: firmwareProfileSize,
        explorationRounds: strictUsiParity ? 2 : explorationRounds,
        speed,
        stepMode: true,
        strictUsiParity,
      });
      setTimeout(() => stepForward(), 150);
    } else {
      stepForward();
    }
  };

  const handleReset = () => {
    if (isRunning) {
      stopSimulation();
    }
    clearHistory();
  };

  const handleToggleWall = (x: number, y: number, dir: 'n' | 'e' | 's' | 'w') => {
    if (!maze || isRunning) return;
    const nextWalls = maze.walls.map((col) => col.map((c) => ({ ...c })));
    const val = !nextWalls[x][y][dir];
    nextWalls[x][y][dir] = val;
    if (dir === 'n' && y + 1 < maze.height) nextWalls[x][y + 1].s = val;
    if (dir === 's' && y - 1 >= 0) nextWalls[x][y - 1].n = val;
    if (dir === 'e' && x + 1 < maze.width) nextWalls[x + 1][y].w = val;
    if (dir === 'w' && x - 1 >= 0) nextWalls[x - 1][y].e = val;
    setMaze({ ...maze, walls: nextWalls });
  };

  const handleSetStart = (x: number, y: number) => {
    if (!maze || isRunning) return;
    setMaze({ ...maze, start: { ...maze.start, x, y } });
  };

  const handleToggleGoal = (x: number, y: number) => {
    if (!maze || isRunning) return;
    const exists = maze.goals.some((g) => g.x === x && g.y === y);
    const nextGoals = exists
      ? maze.goals.filter((g) => !(g.x === x && g.y === y))
      : [...maze.goals, { x, y }];
    setMaze({ ...maze, goals: nextGoals });
  };

  const handleSetSingleGoal = (gx: number, gy: number) => {
    if (!maze || isRunning) return;
    const cx = Math.max(0, Math.min(maze.width - 1, gx));
    const cy = Math.max(0, Math.min(maze.height - 1, gy));
    setMaze({ ...maze, goals: [{ x: cx, y: cy }] });
    clearHistory();
  };

  const handleAddGoal = (gx: number, gy: number) => {
    if (!maze || isRunning) return;
    const cx = Math.max(0, Math.min(maze.width - 1, gx));
    const cy = Math.max(0, Math.min(maze.height - 1, gy));
    if (maze.goals.some((g) => g.x === cx && g.y === cy)) return;
    setMaze({ ...maze, goals: [...maze.goals, { x: cx, y: cy }] });
    clearHistory();
  };

  const handleClearGoals = () => {
    if (!maze || isRunning) return;
    setMaze({ ...maze, goals: [] });
    clearHistory();
  };

  const handleResetCenterGoals = () => {
    if (!maze || isRunning) return;
    const w = maze.width;
    const h = maze.height;
    const a = { x: Math.floor((w - 1) / 2), y: Math.floor((h - 1) / 2) };
    const b = { x: Math.floor(w / 2), y: Math.floor((h - 1) / 2) };
    const c = { x: Math.floor((w - 1) / 2), y: Math.floor(h / 2) };
    const d = { x: Math.floor(w / 2), y: Math.floor(h / 2) };
    const center =
      w % 2 === 0 && h % 2 === 0 ? [a, b, c, d] : w % 2 === 0 ? [a, b] : h % 2 === 0 ? [a, c] : [a];
    setMaze({ ...maze, goals: center });
    clearHistory();
  };

  const handleResizeMaze = async (size: number) => {
    if (isRunning) return;
    const empty = await api.createEmptyMaze(size, size, `Blank ${size}×${size} Maze`);
    setMaze(empty);
    clearHistory();
  };

  const handleExport = async (fmt: 'map' | 'num') => {
    if (!maze) return;
    const res = await api.exportMaze(maze, fmt);
    const blob = new Blob([res.content], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = res.filename;
    a.click();
    URL.revokeObjectURL(url);
    appendLog('sim', `Exported maze as ${res.filename}`);
  };

  const combinedLogs = useMemo(() => {
    const merged = [...buildLogs, ...logs];
    if (bottomTab === 'all') return merged.slice(-200);
    if (bottomTab === 'build') return merged.filter((l) => l.channel === 'build').slice(-200);
    if (bottomTab === 'runtime') return merged.filter((l) => l.channel === 'runtime').slice(-200);
    if (bottomTab === 'error') return merged.filter((l) => l.channel === 'error').slice(-200);
    return merged.filter((l) => l.channel === 'sim').slice(-200);
  }, [buildLogs, logs, bottomTab]);

  const stats = snapshot?.stats;

  const statusBadgeClass = (() => {
    switch (status) {
      case 'RUNNING':
        return 'bg-[#FFF3E6] text-[#C2530E] border-[#FDBA74]';
      case 'PAUSED':
        return 'bg-amber-50 text-amber-800 border-amber-300';
      case 'COMPLETED':
        return 'bg-emerald-50 text-emerald-700 border-emerald-300';
      case 'CRASHED':
      case 'FAILED':
      case 'TERMINATED':
      case 'INCOMPLETE':
        return 'bg-rose-50 text-rose-700 border-rose-300';
      default:
        return 'bg-[#F3ECE2] text-[#475569] border-[#E2D9CE]';
    }
  })();

  return (
    <div className="h-screen w-screen flex flex-col bg-[#FAF6F0] text-[#1E293B] overflow-hidden">
      {/* TOP TOOLBAR */}
      <header className="h-13 shrink-0 flex items-center justify-between gap-2 px-3 bg-[#FFFFFF] border-b border-[#E2D9CE] overflow-x-auto">
        <div className="flex items-center gap-2.5 shrink-0">
          <div className="w-8 h-8 rounded-lg bg-[#EA6C1A] flex items-center justify-center shadow-xs">
            <Cpu className="w-4 h-4 text-white" />
          </div>
          <div>
            <div className="flex items-center gap-1.5">
              <h1 className="font-digital text-xs font-bold tracking-wider text-[#1E293B] whitespace-nowrap">MICROMOUSE LAB</h1>
              <span className="text-[9px] font-mono font-semibold px-1.5 py-0.5 rounded bg-[#FFF3E6] text-[#C2530E] border border-[#FDBA74] whitespace-nowrap">
                TRACK VISION
              </span>
              <div className="ml-1 flex items-center bg-[#F3ECE2] border border-[#E2D9CE] rounded-lg p-0.5 text-[11px]">
                <button
                  type="button"
                  onClick={() => setAppMode('sandbox')}
                  className={`px-2 py-0.5 rounded-md font-semibold whitespace-nowrap transition ${
                    appMode === 'sandbox'
                      ? 'bg-[#FFFFFF] text-[#EA6C1A] shadow-xs'
                      : 'text-[#64748B] hover:text-[#1E293B]'
                  }`}
                >
                  Sandbox Lab
                </button>
                <button
                  type="button"
                  onClick={() => setAppMode('competition')}
                  className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md font-semibold whitespace-nowrap transition ${
                    appMode === 'competition'
                      ? 'bg-[#EA6C1A] text-white shadow-xs'
                      : 'text-[#64748B] hover:text-[#1E293B]'
                  }`}
                >
                  <Trophy className="w-3 h-3" />
                  IIT Competition
                </button>
              </div>
            </div>
          </div>
        </div>

        {/* Center Execution Controls */}
        <div className="flex items-center gap-1 shrink-0">
          <button
            type="button"
            onClick={() => setUploadModalOpen(true)}
            disabled={isRunning}
            className="tv-btn inline-flex items-center gap-1 px-2 py-1 bg-[#FFFFFF] hover:bg-[#FAF6F0] text-[11px] font-medium text-[#1E293B] whitespace-nowrap disabled:opacity-40"
          >
            <Upload className="w-3 h-3 text-[#EA6C1A]" />
            Upload Track
          </button>

          <button
            type="button"
            onClick={() => setCenterTab((t) => (t === 'simulator' ? 'code' : 'simulator'))}
            className={`tv-btn inline-flex items-center gap-1 px-2 py-1 text-[11px] font-medium whitespace-nowrap ${
              centerTab === 'code'
                ? 'bg-[#334155] text-white border-[#334155]'
                : 'bg-[#FFFFFF] hover:bg-[#FAF6F0] text-[#1E293B]'
            }`}
          >
            <Code2 className="w-3 h-3" />
            {centerTab === 'code' ? 'Simulator' : 'Firmware IDE'}
          </button>

          <button
            type="button"
            disabled={building || isRunning}
            onClick={() => handleCompile()}
            className="tv-btn inline-flex items-center gap-1 px-2.5 py-1 bg-[#FFF3E6] hover:bg-[#F5E6D3] border-[#FDBA74] text-[11px] font-semibold text-[#C2530E] disabled:opacity-40 whitespace-nowrap"
          >
            <Hammer className="w-3 h-3 text-[#EA6C1A]" />
            {building ? 'Building...' : 'Build'}
          </button>

          <div className="h-4 w-px bg-[#E2D9CE] mx-0.5" />

          {!isRunning ? (
            <button
              type="button"
              disabled={!canRun}
              onClick={handleRun}
              className="tv-btn inline-flex items-center gap-1 px-3 py-1 bg-[#EA6C1A] hover:bg-[#D95F12] border-[#C2530E] disabled:opacity-40 text-[11px] font-semibold text-white whitespace-nowrap"
            >
              <Play className="w-3 h-3 fill-current" />
              Run
            </button>
          ) : status === 'PAUSED' ? (
            <button
              type="button"
              onClick={resumeSimulation}
              className="tv-btn inline-flex items-center gap-1 px-3 py-1 bg-[#16A34A] hover:bg-[#15803D] border-[#15803D] text-[11px] font-semibold text-white whitespace-nowrap"
            >
              <Play className="w-3 h-3 fill-current" />
              Resume
            </button>
          ) : (
            <button
              type="button"
              onClick={pauseSimulation}
              className="tv-btn inline-flex items-center gap-1 px-3 py-1 bg-[#F59E0B] hover:bg-[#D97706] border-[#D97706] text-[11px] font-semibold text-white whitespace-nowrap"
            >
              <Pause className="w-3 h-3" />
              Pause
            </button>
          )}

          <button
            type="button"
            disabled={!canRun && !isRunning}
            onClick={handleStep}
            className="tv-btn inline-flex items-center gap-1 px-2 py-1 bg-[#FFFFFF] hover:bg-[#FAF6F0] text-[11px] font-medium text-[#1E293B] disabled:opacity-40 whitespace-nowrap"
            title="Execute one logical movement step"
          >
            <StepForward className="w-3 h-3 text-[#EA6C1A]" />
            Step
          </button>

          <button
            type="button"
            disabled={!isRunning}
            onClick={stopSimulation}
            className="tv-btn inline-flex items-center gap-1 px-2 py-1 bg-rose-50 hover:bg-rose-100 border-rose-300 text-[11px] font-semibold text-rose-700 disabled:opacity-40 whitespace-nowrap"
          >
            <Square className="w-2.5 h-2.5 fill-current" />
            Stop
          </button>

          <button
            type="button"
            onClick={handleReset}
            className="tv-btn inline-flex items-center gap-1 px-2 py-1 bg-[#FFFFFF] hover:bg-[#FAF6F0] text-[11px] font-medium text-[#475569] whitespace-nowrap"
            title="Reset simulator state"
          >
            <RotateCcw className="w-3 h-3" />
            Reset
          </button>

          <button
            type="button"
            onClick={clearHistory}
            className="tv-btn p-1 bg-[#FFFFFF] hover:bg-[#FAF6F0] text-[#64748B] hover:text-[#1E293B]"
            title="Clear Simulation History & Logs"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        </div>

        {/* Speed & WS Status */}
        <div className="flex items-center gap-1.5 shrink-0">
          <div className="flex items-center gap-1 text-[11px] text-[#475569] font-medium bg-[#FAF6F0] border border-[#E2D9CE] rounded-lg px-1.5 py-1">
            <span>Speed</span>
            <input
              type="range"
              min={1}
              max={100}
              value={speed}
              onChange={(e) => {
                const v = Number(e.target.value);
                setSpeed(v);
                sendSpeed(v);
              }}
              className="w-12 accent-[#EA6C1A]"
            />
            <span className="font-mono font-semibold text-[#EA6C1A] w-7 text-right">{speed}%</span>
          </div>
          <span
            className={`inline-flex items-center gap-1 px-2 py-1 rounded-full text-[11px] font-mono font-semibold border whitespace-nowrap ${
              connected
                ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                : 'bg-rose-50 text-rose-700 border-rose-200'
            }`}
          >
            <span className={`w-1.5 h-1.5 rounded-full ${connected ? 'bg-emerald-500 animate-pulse' : 'bg-rose-500'}`} />
            {connected ? 'Live' : 'Offline'}
          </span>
        </div>
      </header>

      {/* MAIN WORKSPACE GRID */}
      {appMode === 'competition' ? (
        <CompetitionWorkspace
          maze={maze}
          presets={presets}
          projects={projects}
          activeProjectId={activeProjectId}
          speed={speed}
          onSelectMaze={(chosen) => {
            setMaze(chosen);
            setFirmwareProfileSize(chosen.width);
          }}
          onSelectProject={setActiveProjectId}
          onOpenTrackUpload={() => setUploadModalOpen(true)}
        />
      ) : (
      <div className="flex-1 flex min-h-0 overflow-hidden">
        {/* LEFT PANEL — PROJECT CONFIGURATION */}
        <aside className="w-64 xl:w-72 shrink-0 bg-[#FAF6F0] border-r border-[#E2D9CE] overflow-y-auto p-3 space-y-3">
          {/* Track Selector */}
          <section className="tv-panel p-3 space-y-2">
            <div className="flex items-center justify-between">
              <h2 className="text-[11px] font-bold uppercase tracking-wider text-[#475569]">
                Track &amp; Maze
              </h2>
              <button
                type="button"
                disabled={isRunning}
                onClick={() => setUploadModalOpen(true)}
                className="text-[11px] text-[#EA6C1A] hover:underline font-semibold disabled:opacity-40"
              >
                + Import File/PDF
              </button>
            </div>
            <select
              disabled={isRunning}
              value={presets.some((p) => p.id === maze?.id) ? maze?.id : '__custom__'}
              onChange={(e) => {
                const chosen = presets.find((p) => p.id === e.target.value);
                if (chosen) {
                  setMaze(chosen);
                  setFirmwareProfileSize(chosen.width);
                  clearHistory();
                }
              }}
              className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-lg px-2.5 py-1.5 text-xs font-medium text-[#1E293B]"
            >
              {presets.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.width}×{p.height})
                </option>
              ))}
              {!presets.some((p) => p.id === maze?.id) && maze && (
                <option value="__custom__">
                  {maze.name} ({maze.width}×{maze.height})
                </option>
              )}
            </select>

            {/* Dimensions & Export */}
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                disabled={isRunning}
                onClick={() => handleResizeMaze(8)}
                className={`py-1 rounded-lg border text-xs font-mono font-semibold transition ${
                  maze?.width === 8
                    ? 'bg-[#FFF3E6] border-[#EA6C1A] text-[#C2530E]'
                    : 'bg-[#FAF6F0] border-[#D6CCC2] text-[#475569] hover:bg-[#F3ECE2]'
                }`}
              >
                Blank 8×8
              </button>
              <button
                type="button"
                disabled={isRunning}
                onClick={() => handleResizeMaze(16)}
                className={`py-1 rounded-lg border text-xs font-mono font-semibold transition ${
                  maze?.width === 16
                    ? 'bg-[#FFF3E6] border-[#EA6C1A] text-[#C2530E]'
                    : 'bg-[#FAF6F0] border-[#D6CCC2] text-[#475569] hover:bg-[#F3ECE2]'
                }`}
              >
                Blank 16×16
              </button>
            </div>

            <div className="flex items-center gap-2 pt-1">
              <button
                type="button"
                onClick={() => handleExport('map')}
                className="flex-1 inline-flex items-center justify-center gap-1 py-1 rounded-lg bg-[#FAF6F0] hover:bg-[#F3ECE2] border border-[#D6CCC2] text-[11px] font-medium text-[#1E293B]"
              >
                <Download className="w-3 h-3 text-[#EA6C1A]" />
                Export .map
              </button>
              <button
                type="button"
                onClick={() => handleExport('num')}
                className="flex-1 inline-flex items-center justify-center gap-1 py-1 rounded-lg bg-[#FAF6F0] hover:bg-[#F3ECE2] border border-[#D6CCC2] text-[11px] font-medium text-[#1E293B]"
              >
                <Download className="w-3 h-3 text-[#EA6C1A]" />
                Export .num
              </button>
            </div>
          </section>

          {/* Start & Goal Config */}
          {maze && (
            <section className="tv-panel p-3 space-y-2">
              <h2 className="text-[11px] font-bold uppercase tracking-wider text-[#475569]">
                Start &amp; Goal Config
              </h2>
              <div className="grid grid-cols-3 gap-1.5 text-xs">
                <label className="space-y-0.5">
                  <span className="text-[10px] font-medium text-[#64748B]">Start X</span>
                  <input
                    type="number"
                    min={0}
                    max={maze.width - 1}
                    disabled={isRunning}
                    value={maze.start.x}
                    onChange={(e) =>
                      setMaze({
                        ...maze,
                        start: { ...maze.start, x: Math.max(0, Math.min(maze.width - 1, Number(e.target.value))) },
                      })
                    }
                    className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-md px-2 py-1 font-mono font-semibold text-[#1E293B]"
                  />
                </label>
                <label className="space-y-0.5">
                  <span className="text-[10px] font-medium text-[#64748B]">Start Y</span>
                  <input
                    type="number"
                    min={0}
                    max={maze.height - 1}
                    disabled={isRunning}
                    value={maze.start.y}
                    onChange={(e) =>
                      setMaze({
                        ...maze,
                        start: { ...maze.start, y: Math.max(0, Math.min(maze.height - 1, Number(e.target.value))) },
                      })
                    }
                    className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-md px-2 py-1 font-mono font-semibold text-[#1E293B]"
                  />
                </label>
                <label className="space-y-0.5">
                  <span className="text-[10px] font-medium text-[#64748B]">Heading</span>
                  <select
                    disabled={isRunning}
                    value={maze.start.orientation}
                    onChange={(e) =>
                      setMaze({
                        ...maze,
                        start: { ...maze.start, orientation: e.target.value as Orientation },
                      })
                    }
                    className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-md px-1.5 py-1 font-mono font-semibold text-[#1E293B]"
                  >
                    <option value="N">N</option>
                    <option value="E">E</option>
                    <option value="S">S</option>
                    <option value="W">W</option>
                  </select>
                </label>
              </div>
              <div className="space-y-1.5 pt-1">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-[#64748B]">
                    Goal Cells ({maze.goals.length})
                  </span>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      disabled={isRunning}
                      onClick={() => setEditMode(editMode === 'goals' ? 'none' : 'goals')}
                      className={`px-1.5 py-0.5 rounded text-[10px] font-semibold border transition ${
                        editMode === 'goals'
                          ? 'bg-[#EA6C1A] text-white border-[#EA6C1A]'
                          : 'bg-[#FAF6F0] text-[#475569] border-[#D6CCC2] hover:bg-[#F3ECE2]'
                      } disabled:opacity-40`}
                    >
                      {editMode === 'goals' ? 'Picking...' : 'Pick'}
                    </button>
                    <button
                      type="button"
                      disabled={isRunning}
                      onClick={handleClearGoals}
                      className="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-[#FAF6F0] hover:bg-[#F3ECE2] border border-[#D6CCC2] text-[#475569] disabled:opacity-40"
                    >
                      Clear
                    </button>
                    <button
                      type="button"
                      disabled={isRunning}
                      onClick={handleResetCenterGoals}
                      className="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-[#FAF6F0] hover:bg-[#F3ECE2] border border-[#D6CCC2] text-[#475569] disabled:opacity-40"
                      title="Restore standard 4 center goals"
                    >
                      Center 4
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-4 gap-1 text-xs items-end">
                  <label className="space-y-0.5">
                    <span className="text-[10px] font-medium text-[#64748B]">Goal X</span>
                    <input
                      type="number"
                      min={0}
                      max={maze.width - 1}
                      disabled={isRunning}
                      value={goalInputX}
                      onChange={(e) => setGoalInputX(Math.max(0, Math.min(maze.width - 1, Number(e.target.value))))}
                      className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-md px-1.5 py-1 font-mono font-semibold text-[#1E293B]"
                    />
                  </label>
                  <label className="space-y-0.5">
                    <span className="text-[10px] font-medium text-[#64748B]">Goal Y</span>
                    <input
                      type="number"
                      min={0}
                      max={maze.height - 1}
                      disabled={isRunning}
                      value={goalInputY}
                      onChange={(e) => setGoalInputY(Math.max(0, Math.min(maze.height - 1, Number(e.target.value))))}
                      className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-md px-1.5 py-1 font-mono font-semibold text-[#1E293B]"
                    />
                  </label>
                  <button
                    type="button"
                    disabled={isRunning}
                    onClick={() => handleSetSingleGoal(goalInputX, goalInputY)}
                    className="py-1 rounded-md bg-[#EA6C1A] hover:bg-[#D95F12] text-white text-[11px] font-semibold disabled:opacity-40"
                    title="Replace goals with this single cell"
                  >
                    Set 1
                  </button>
                  <button
                    type="button"
                    disabled={isRunning}
                    onClick={() => handleAddGoal(goalInputX, goalInputY)}
                    className="py-1 rounded-md bg-[#FFF3E6] hover:bg-[#F5E6D3] border border-[#FDBA74] text-[#C2530E] text-[11px] font-semibold disabled:opacity-40"
                    title="Add this cell to goals"
                  >
                    + Add
                  </button>
                </div>

                <div className="flex flex-wrap gap-1 min-h-7 p-1.5 rounded-md bg-[#FAF6F0] border border-[#E2D9CE]">
                  {maze.goals.length === 0 ? (
                    <span className="text-[11px] font-medium text-rose-600">
                      No goal set — click Pick or Set 1.
                    </span>
                  ) : (
                    maze.goals.map((g) => (
                      <button
                        key={`${g.x},${g.y}`}
                        type="button"
                        disabled={isRunning}
                        onClick={() => handleToggleGoal(g.x, g.y)}
                        className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-[#FFF3E6] border border-[#FDBA74] text-[#C2530E] font-mono text-[11px] font-semibold hover:bg-rose-50 hover:border-rose-300 hover:text-rose-700 disabled:opacity-40"
                        title="Click to remove this goal cell"
                      >
                        ({g.x},{g.y}) ×
                      </button>
                    ))
                  )}
                </div>
              </div>
            </section>
          )}

          {/* Firmware Configuration */}
          <section className="tv-panel p-3 space-y-2">
            <div className="flex items-center justify-between">
              <h2 className="text-[11px] font-bold uppercase tracking-wider text-[#475569]">
                Robot Firmware
              </h2>
              <button
                type="button"
                onClick={() => setCenterTab('code')}
                className="text-[11px] text-[#EA6C1A] hover:underline font-semibold"
              >
                Open IDE
              </button>
            </div>
            <select
              disabled={isRunning}
              value={activeProjectId}
              onChange={(e) => setActiveProjectId(e.target.value)}
              className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-lg px-2.5 py-1.5 text-xs font-medium text-[#1E293B]"
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>

            <div className="grid grid-cols-2 gap-2 text-xs">
              <label className="space-y-0.5">
                <span className="text-[10px] font-medium text-[#64748B]">Firmware Profile</span>
                <select
                  disabled={isRunning}
                  value={firmwareProfileSize}
                  onChange={(e) => setFirmwareProfileSize(Number(e.target.value))}
                  className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-md px-2 py-1 font-mono font-semibold text-[#1E293B]"
                >
                  <option value={8}>8×8 (Default)</option>
                  <option value={16}>16×16 (Generalized)</option>
                  <option value={6}>6×6</option>
                  <option value={10}>10×10</option>
                  <option value={12}>12×12</option>
                </select>
              </label>

              <label className="space-y-0.5">
                <span className="text-[10px] font-medium text-[#64748B]">Exploration Rounds</span>
                <input
                  type="number"
                  min={0}
                  max={5}
                  disabled={isRunning}
                  value={explorationRounds}
                  onChange={(e) => setExplorationRounds(Math.max(0, Math.min(5, Number(e.target.value))))}
                  className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-md px-2 py-1 font-mono font-semibold text-[#1E293B]"
                />
              </label>
            </div>

            <div className="p-2.5 rounded-lg bg-[#FAF6F0] border border-[#E2D9CE] text-[11px] space-y-1 text-[#475569]">
              <label className="flex items-center justify-between text-[#1E293B] pb-1 border-b border-[#E2D9CE] font-medium">
                <span title="Enforce exact USI-27 hardware setup(): (0,0) N, hardcoded start walls, 2 rounds + final run">
                  Strict USI-27 Parity
                </span>
                <input
                  type="checkbox"
                  disabled={isRunning}
                  checked={strictUsiParity}
                  onChange={(e) => setStrictUsiParity(e.target.checked)}
                  className="accent-[#EA6C1A]"
                />
              </label>
              <div className="flex justify-between">
                <span>Build Target</span>
                <span className="font-mono font-semibold text-[#0284C7]">SIMULATION_MODE</span>
              </div>
              <div className="flex justify-between">
                <span>Sensor Model</span>
                <span className="font-mono font-medium text-[#1E293B]">Substep MMS IR</span>
              </div>
              <div className="flex justify-between">
                <span>Build Status</span>
                <span
                  className={`font-mono font-bold ${
                    activeProject?.compiled ? 'text-emerald-600' : 'text-[#EA6C1A]'
                  }`}
                >
                  {activeProject?.compiled ? 'COMPILED' : 'BUILD ON RUN'}
                </span>
              </div>
            </div>
          </section>

          {/* Validation Box */}
          {validation && (
            <section className="space-y-1.5 text-xs">
              {validation.valid && validation.firmware_compatible ? (
                <div className="flex items-start gap-2 p-2.5 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-900">
                  <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5 text-emerald-600" />
                  <div>
                    <div className="font-semibold">Ready to Simulate</div>
                    <div className="text-[11px] font-mono text-emerald-700">
                      Optimal path: {validation.shortest_path_steps} cells
                    </div>
                  </div>
                </div>
              ) : (
                <div className="space-y-1.5">
                  {validation.errors.map((err, i) => (
                    <div
                      key={i}
                      className="flex items-start gap-1.5 p-2 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 text-[11px] font-medium"
                    >
                      <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5 text-rose-600" />
                      <span>{err}</span>
                    </div>
                  ))}
                  {!validation.firmware_compatible && validation.firmware_compatibility_error && (
                    <div className="flex items-start gap-1.5 p-2 rounded-lg bg-[#FFF3E6] border border-[#FDBA74] text-[#9A3412] text-[11px] font-medium">
                      <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5 text-[#EA6C1A]" />
                      <span>{validation.firmware_compatibility_error}</span>
                    </div>
                  )}
                </div>
              )}
            </section>
          )}
        </aside>

        {/* CENTRE + BOTTOM AREA */}
        <main className="flex-1 flex flex-col min-w-0 min-h-0 bg-[#FAF6F0]">
          {/* Centre Viewport */}
          <div className="flex-1 p-3 min-h-0 flex flex-col">
            {centerTab === 'simulator' ? (
              maze ? (
                <MazeCanvas
                  maze={maze}
                  snapshot={snapshot}
                  editMode={editMode}
                  onEditModeChange={setEditMode}
                  onToggleWall={handleToggleWall}
                  onSetStart={handleSetStart}
                  onToggleGoal={handleToggleGoal}
                  isRunning={isRunning}
                />
              ) : (
                <div className="flex-1 flex items-center justify-center text-[#64748B] text-sm font-medium">
                  Loading maze workspace...
                </div>
              )
            ) : (
              <FirmwareEditorPanel
                projects={projects}
                activeProject={activeProject}
                mazeSizeProfile={firmwareProfileSize}
                onSelectProject={setActiveProjectId}
                onProjectsUpdated={(list, selectId) => {
                  setProjects(list);
                  if (selectId) setActiveProjectId(selectId);
                }}
                onCompileResult={handleCompileResult}
              />
            )}
          </div>

          {/* BOTTOM PANEL — STEEL TELEMETRY CONSOLE */}
          <div className="h-44 shrink-0 bg-[#283548] border-t border-[#334155] flex flex-col">
            <div className="flex items-center justify-between gap-2 px-3 py-1.5 bg-[#334155] border-b border-[#475569]">
              <div className="flex items-center gap-1.5 overflow-x-auto min-w-0">
                {[
                  { id: 'all', label: 'All Output' },
                  { id: 'build', label: 'Build Output' },
                  { id: 'runtime', label: 'Firmware Logs' },
                  { id: 'events', label: 'Execution Events' },
                  { id: 'error', label: 'Errors & Warnings' },
                ].map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setBottomTab(t.id as typeof bottomTab)}
                    className={`px-2.5 py-0.5 rounded-md text-[11px] font-mono font-semibold whitespace-nowrap shrink-0 transition ${
                      bottomTab === t.id
                        ? 'bg-[#EA6C1A] text-white'
                        : 'text-[#CBD5E1] hover:text-white'
                    }`}
                  >
                    {t.label}
                  </button>
                ))}
              </div>
              <span className="text-[11px] font-mono text-[#CBD5E1] whitespace-nowrap shrink-0">{combinedLogs.length} lines</span>
            </div>
            <div className="flex-1 overflow-y-auto px-3 py-1.5 font-mono text-[11px] space-y-0.5 bg-[#1E293B]">
              {combinedLogs.length === 0 ? (
                <div className="text-[#94A3B8] italic">
                  Ready. Click Build or Run to compile and execute real C++ firmware against the active track.
                </div>
              ) : (
                combinedLogs.map((l) => (
                  <div
                    key={l.id}
                    className={`leading-relaxed ${
                      l.channel === 'error'
                        ? 'text-rose-300'
                        : l.channel === 'build'
                        ? 'text-[#FDBA74]'
                        : l.channel === 'sim'
                        ? 'text-sky-300'
                        : 'text-slate-100'
                    }`}
                  >
                    <span className="text-[#94A3B8] mr-2">[{l.timestamp}]</span>
                    <span>{l.message}</span>
                  </div>
                ))
              )}
            </div>
          </div>
        </main>

        {/* RIGHT PANEL — ROBOT MONITOR & TRACK VISION TELEMETRY */}
        <aside className="w-72 xl:w-80 shrink-0 bg-[#FAF6F0] border-l border-[#E2D9CE] overflow-y-auto p-3 space-y-3">
          {/* Status & Mode */}
          <div className="tv-panel p-3 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold uppercase tracking-wider text-[#475569] flex items-center gap-1.5">
                <Activity className="w-3.5 h-3.5 text-[#EA6C1A]" />
                Execution Status
              </span>
              <span className={`px-2 py-0.5 rounded-full text-[10px] font-mono font-bold border ${statusBadgeClass}`}>
                {status}
              </span>
            </div>
            <div className="grid grid-cols-2 gap-2 text-xs">
              <div className="bg-[#FAF6F0] rounded-lg p-2 border border-[#E2D9CE]">
                <div className="text-[10px] text-[#64748B] font-mono">COORDINATES</div>
                <div className="font-digital text-sm font-bold text-[#0284C7]">
                  ({snapshot ? snapshot.robot.x : maze?.start.x ?? 0},{' '}
                  {snapshot ? snapshot.robot.y : maze?.start.y ?? 0})
                </div>
              </div>
              <div className="bg-[#FAF6F0] rounded-lg p-2 border border-[#E2D9CE]">
                <div className="text-[10px] text-[#64748B] font-mono flex items-center gap-1">
                  <Compass className="w-3 h-3 text-[#EA6C1A]" /> HEADING
                </div>
                <div className="font-digital text-sm font-bold text-[#EA6C1A]">
                  {snapshot ? snapshot.robot.orientation : maze?.start.orientation ?? 'N'}
                </div>
              </div>
            </div>
            <div className="flex items-center justify-between text-xs pt-0.5">
              <span className="text-[#64748B] font-medium">Navigation Mode</span>
              <span className="font-mono text-[11px] font-semibold text-[#C2530E]">{navMode}</span>
            </div>
          </div>

          {/* Virtual IR Sensors */}
          <div className="tv-panel p-3 space-y-2">
            <div className="text-[11px] font-bold uppercase tracking-wider text-[#475569] flex items-center gap-1.5">
              <Radar className="w-3.5 h-3.5 text-[#EA6C1A]" />
              Virtual IR Sensors
            </div>
            <div className="grid grid-cols-4 gap-1.5 text-center text-[11px]">
              {(['front', 'left', 'right', 'back'] as const).map((dir) => {
                const blocked = snapshot?.sensors?.[dir] ?? false;
                return (
                  <div
                    key={dir}
                    className={`p-1.5 rounded-lg border font-mono ${
                      blocked
                        ? 'bg-rose-50 border-rose-200 text-rose-700'
                        : 'bg-emerald-50 border-emerald-200 text-emerald-700'
                    }`}
                  >
                    <div className="text-[9px] uppercase text-[#64748B]">{dir}</div>
                    <div className="font-bold">{blocked ? 'WALL' : 'OPEN'}</div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* MMS Scoring & Statistics */}
          <div className="tv-panel p-3 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold uppercase tracking-wider text-[#475569]">
                MMS Statistics
              </span>
              <span
                className={`text-[10px] font-mono font-bold px-2 py-0.5 rounded-full border ${
                  stats?.goal_reached
                    ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                    : 'bg-[#FFF3E6] text-[#C2530E] border-[#FDBA74]'
                }`}
              >
                {stats?.goal_reached ? 'GOAL REACHED' : 'UNSOLVED'}
              </span>
            </div>

            <div className="p-2.5 rounded-lg bg-[#FFF3E6] border border-[#FDBA74] flex items-center justify-between">
              <span className="text-xs text-[#9A3412] font-mono font-bold">MMS SCORE</span>
              <span className="font-digital text-base font-extrabold text-[#EA6C1A]">
                {stats ? stats.score.toFixed(1) : '2000.0'}
              </span>
            </div>

            <div className="grid grid-cols-2 gap-1.5 text-[11px]">
              {[
                [
                  'Total Distance',
                  stats ? `${stats.total_distance} (${(stats.total_distance / 2).toFixed(0)}c)` : '0',
                ],
                ['Total Turns', stats?.total_turns ?? 0],
                [
                  'Current Run Dist',
                  stats
                    ? `${stats.current_run_distance} (${(stats.current_run_distance / 2).toFixed(0)}c)`
                    : '0',
                ],
                ['Current Run Turns', stats?.current_run_turns ?? 0],
                [
                  'Best Run Dist',
                  stats?.best_run_distance != null
                    ? `${stats.best_run_distance} (${(stats.best_run_distance / 2).toFixed(0)}c)`
                    : '—',
                ],
                ['Best Run Turns', stats?.best_run_turns ?? '—'],
                ['Effective Dist', stats?.total_effective_distance ?? 0],
                ['Best Eff Dist', stats?.best_run_effective_distance ?? '—'],
                ['Visited Cells', `${stats?.visited_cells ?? 0}/${stats?.total_cells ?? (maze ? maze.width * maze.height : 64)}`],
                ['Explored', `${stats?.exploration_pct ?? 0}%`],
                ['Completed Runs', stats?.run_count ?? 0],
                ['Exec Time', `${stats?.execution_time_ms ?? 0} ms`],
              ].map(([label, val]) => (
                <div key={String(label)} className="flex items-center justify-between px-2 py-1 rounded bg-[#FAF6F0] border border-[#E2D9CE]">
                  <span className="text-[#64748B] truncate mr-1">{label}</span>
                  <span className="font-mono text-[#1E293B] font-semibold">{val}</span>
                </div>
              ))}
            </div>
          </div>

          {/* Movement History */}
          <div className="tv-panel p-3 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold uppercase tracking-wider text-[#475569]">
                Movement History
              </span>
              <span className="text-[10px] font-mono font-semibold text-[#EA6C1A]">{moveHistory.length} steps</span>
            </div>
            <div className="max-h-48 overflow-y-auto space-y-1 font-mono text-[11px] p-1.5 rounded-lg bg-[#FAF6F0] border border-[#E2D9CE]">
              {moveHistory.length === 0 ? (
                <div className="text-[#64748B] italic p-1">No movements recorded yet.</div>
              ) : (
                [...moveHistory].reverse().slice(0, 80).map((m) => (
                  <div
                    key={m.step}
                    title={m.source_trace || undefined}
                    className="flex items-center justify-between px-2 py-1 rounded bg-[#FFFFFF] border border-[#E2D9CE]"
                  >
                    <span className="text-[#64748B]">#{m.step}</span>
                    <span className="text-[#0284C7] font-semibold">{m.action}</span>
                    <span className="text-[#1E293B]">
                      ({m.x},{m.y}) <span className="text-[#EA6C1A] font-semibold">{m.orientation}</span>
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>
        </aside>
      </div>
      )}

      {/* Track Upload Modal */}
      <TrackUploadModal
        open={uploadModalOpen}
        firmwareMazeSize={firmwareProfileSize}
        onClose={() => setUploadModalOpen(false)}
        onConfirmMaze={(confirmedMaze) => {
          if (isRunning) stopSimulation();
          setMaze(confirmedMaze);
          if (confirmedMaze.width === confirmedMaze.height && [6, 8, 10, 12, 16].includes(confirmedMaze.width)) {
            setFirmwareProfileSize(confirmedMaze.width);
          }
          clearHistory();
          appendLog('sim', `Loaded confirmed maze '${confirmedMaze.name}' (${confirmedMaze.width}×${confirmedMaze.height}).`);
        }}
      />
    </div>
  );
};
