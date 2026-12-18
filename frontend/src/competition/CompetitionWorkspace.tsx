import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Award,
  CheckCircle2,
  Clock,
  Flag,
  Lock,
  Play,
  RotateCcw,
  Route as RouteIcon,
  ShieldAlert,
  Square,
  Timer,
  Trophy,
  Unlock,
  X,
} from 'lucide-react';
import { api } from '../services/api';
import { MazeCanvas } from '../simulator/MazeCanvas';
import type {
  CompetitionProfile,
  CompetitionSnapshot,
  FirmwareProject,
  MazeData,
  SimulationSnapshot,
} from '../types';

interface CompetitionWorkspaceProps {
  maze: MazeData | null;
  presets: MazeData[];
  projects: FirmwareProject[];
  activeProjectId: string;
  speed: number;
  onSelectMaze: (m: MazeData) => void;
  onSelectProject: (id: string) => void;
  onOpenTrackUpload: () => void;
}

function formatClock(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${String(m).padStart(2, '0')}:${String(rem).padStart(2, '0')}`;
}

export const CompetitionWorkspace: React.FC<CompetitionWorkspaceProps> = ({
  maze,
  presets,
  projects,
  activeProjectId,
  speed,
  onSelectMaze,
  onSelectProject,
  onOpenTrackUpload,
}) => {
  const [profiles, setProfiles] = useState<CompetitionProfile[]>([]);
  const [selectedProfileId, setSelectedProfileId] = useState<string>('iit_jodhpur_prometeo');
  const [editableProfile, setEditableProfile] = useState<CompetitionProfile | null>(null);

  const [session, setSession] = useState<CompetitionSnapshot | null>(null);
  const [liveSimState, setLiveSimState] = useState<SimulationSnapshot | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [showRouteModal, setShowRouteModal] = useState(false);
  const [showResultsModal, setShowResultsModal] = useState(false);
  const [busy, setBusy] = useState(false);

  const wsRef = useRef<WebSocket | null>(null);

  // Load competition profiles
  useEffect(() => {
    api
      .listCompetitionProfiles()
      .then((list) => {
        setProfiles(list);
        const def = list.find((p) => p.id === 'iit_jodhpur_prometeo') || list[0];
        if (def) {
          setSelectedProfileId(def.id);
          setEditableProfile(def);
        }
      })
      .catch((err) => setErrorMsg(err instanceof Error ? err.message : 'Failed to load profiles'));
  }, []);

  // Connect Competition WebSocket whenever a session is active
  useEffect(() => {
    if (!session?.id) return;
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/competition/${session.id}`);
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.competition) {
          setSession(msg.competition as CompetitionSnapshot);
          if (msg.competition.sim_state) {
            setLiveSimState(msg.competition.sim_state);
          }
        }
        if (msg.state) {
          setLiveSimState(msg.state as SimulationSnapshot);
        }
        if (msg.type === 'comp_error' && msg.message) {
          setErrorMsg(msg.message);
        }
      } catch {
        // ignore malformed WS frame
      }
    };
    wsRef.current = ws;
    return () => {
      ws.close();
      wsRef.current = null;
    };
  }, [session?.id]);

  // Forward speed changes to active competition session
  useEffect(() => {
    if (!session?.id) return;
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ action: 'speed', speed }));
    }
  }, [speed, session?.id]);

  const handleProfileChange = (id: string) => {
    if (session && session.locks_active) return;
    setSelectedProfileId(id);
    const found = profiles.find((p) => p.id === id);
    if (found) setEditableProfile({ ...found });
    setErrorMsg(null);
  };

  const state = session?.state || 'COMPETITION_SETUP';
  const activeProfile = session?.profile || editableProfile;

  const isLocked = Boolean(session?.locks_active);
  const canStartCompetition =
    Boolean(maze && editableProfile) &&
    (!session || ['COMPETITION_SETUP', 'FINAL_RESULTS', 'FAILED', 'CANCELLED'].includes(state)) &&
    Boolean(editableProfile?.allows_wall_micromouse_firmware);

  const canStartCalibration = state === 'MAZE_REVEALED';
  const canEndCalibration = state === 'CALIBRATION';
  const canStartAttempt =
    (state === 'READY_FOR_ATTEMPTS' || state === 'READY_FOR_NEXT_ATTEMPT') &&
    (session?.attempts_remaining ?? 0) > 0 &&
    (session?.competition_remaining_s ?? 0) > 0;
  const canStopAttempt = state === 'ATTEMPT_RUNNING';
  const canResetRobot =
    ['READY_FOR_ATTEMPTS', 'READY_FOR_NEXT_ATTEMPT', 'ATTEMPT_COMPLETED'].includes(state);
  const canFinishEarly = ['READY_FOR_ATTEMPTS', 'READY_FOR_NEXT_ATTEMPT'].includes(state);

  const runAction = useCallback(async (fn: () => Promise<CompetitionSnapshot>) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      const next = await fn();
      setSession(next);
      if (next.sim_state) setLiveSimState(next.sim_state);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Competition action failed');
    } finally {
      setBusy(false);
    }
  }, []);

  const handleStartCompetition = async () => {
    if (!maze || !editableProfile) return;
    setBusy(true);
    setErrorMsg(null);
    setLiveSimState(null);
    try {
      const created = await api.createCompetitionSession({
        profile_id: editableProfile.id,
        profile_overrides: editableProfile,
        maze,
        firmware_project_id: activeProjectId,
        speed,
      });
      const revealed = await api.revealCompetitionMaze(created.id);
      setSession(revealed);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to start competition');
    } finally {
      setBusy(false);
    }
  };

  const handleResetCompetition = async () => {
    if (session?.id && !['FINAL_RESULTS', 'CANCELLED', 'FAILED'].includes(state)) {
      await api.cancelCompetition(session.id).catch(() => {});
    }
    setSession(null);
    setLiveSimState(null);
    setErrorMsg(null);
  };

  // Display frozen map walls once frozen if simState hasn't emitted yet
  const canvasSnapshot = useMemo(() => {
    if (liveSimState) return liveSimState;
    if (session?.sim_state) return session.sim_state;
    return null;
  }, [liveSimState, session?.sim_state]);

  const stateBadgeStyle = (() => {
    if (['CALIBRATION', 'ATTEMPT_RUNNING'].includes(state))
      return 'bg-[#FFF3E6] text-[#C2530E] border-[#FDBA74]';
    if (['READY_FOR_ATTEMPTS', 'READY_FOR_NEXT_ATTEMPT', 'MAP_FROZEN', 'PATH_PLANNING'].includes(state))
      return 'bg-emerald-50 text-emerald-700 border-emerald-300';
    if (['FINAL_RESULTS', 'COMPETITION_COMPLETED'].includes(state))
      return 'bg-amber-50 text-amber-800 border-amber-300';
    if (['FAILED', 'TIME_EXPIRED', 'CANCELLED', 'MAX_ATTEMPTS_REACHED'].includes(state))
      return 'bg-rose-50 text-rose-700 border-rose-300';
    return 'bg-[#F3ECE2] text-[#475569] border-[#E2D9CE]';
  })();

  return (
    <div className="flex-1 flex flex-col min-h-0 overflow-hidden bg-[#FAF6F0]">
      {/* TOP COMPETITION HUD BAR */}
      <div className="shrink-0 flex flex-wrap items-center justify-between gap-3 px-4 py-2 bg-[#FFFFFF] border-b border-[#E2D9CE]">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <Trophy className="w-4 h-4 text-[#EA6C1A]" />
            <span className="font-digital text-xs font-bold text-[#1E293B] tracking-wide">
              {activeProfile?.name || 'IIT Competition'}
            </span>
          </div>
          <span className={`px-2 py-0.5 rounded-full text-[10px] font-mono font-bold border ${stateBadgeStyle}`}>
            {state}
          </span>
          {isLocked && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[#FFF3E6] border border-[#FDBA74] text-[10px] font-mono font-semibold text-[#C2530E]">
              <Lock className="w-3 h-3 text-[#EA6C1A]" /> Rules &amp; Maze Locked
            </span>
          )}
        </div>

        {/* Dual Independent Timers & Attempts Remaining */}
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[#FAF6F0] border border-[#E2D9CE]">
            <Timer className="w-3.5 h-3.5 text-[#0284C7]" />
            <span className="text-[#64748B] font-mono text-[10px]">CAL:</span>
            <span className="font-digital font-bold text-[#0284C7]">
              {formatClock(session ? session.calibration_remaining_s : editableProfile?.calibration_seconds ?? 300)}
            </span>
          </div>

          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[#FFF3E6] border border-[#FDBA74]">
            <Clock className="w-3.5 h-3.5 text-[#EA6C1A]" />
            <span className="text-[#9A3412] font-mono text-[10px]">COMP:</span>
            <span className="font-digital font-bold text-[#EA6C1A]">
              {formatClock(session ? session.competition_remaining_s : editableProfile?.competition_seconds ?? 600)}
            </span>
          </div>

          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-50 border border-emerald-200">
            <Flag className="w-3.5 h-3.5 text-emerald-600" />
            <span className="text-emerald-800 font-mono text-[10px]">ATTEMPTS:</span>
            <span className="font-digital font-bold text-emerald-700">
              {session ? session.attempts_remaining : editableProfile?.max_attempts ?? 5}/
              {activeProfile?.max_attempts ?? 5}
            </span>
          </div>
        </div>

        {/* Competition Workflow Action Controls */}
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            disabled={!canStartCompetition || busy}
            onClick={handleStartCompetition}
            className="tv-btn inline-flex items-center gap-1 px-3 py-1 bg-[#EA6C1A] hover:bg-[#D95F12] border-[#C2530E] disabled:opacity-40 text-xs font-semibold text-white"
          >
            <Play className="w-3.5 h-3.5" />
            Start Competition
          </button>

          <button
            type="button"
            disabled={!canStartCalibration || busy}
            onClick={() => session && runAction(() => api.startCalibration(session.id))}
            className="tv-btn px-2.5 py-1 bg-[#16A34A] hover:bg-[#15803D] border-[#15803D] disabled:opacity-40 text-xs font-semibold text-white"
          >
            Start Calibration
          </button>

          <button
            type="button"
            disabled={!canEndCalibration || busy}
            onClick={() => session && runAction(() => api.endCalibration(session.id))}
            className="tv-btn px-2.5 py-1 bg-[#F59E0B] hover:bg-[#D97706] border-[#D97706] disabled:opacity-40 text-xs font-semibold text-white"
          >
            End Calibration
          </button>

          <button
            type="button"
            disabled={!canStartAttempt || busy}
            onClick={() => session && runAction(() => api.startAttempt(session.id))}
            className="tv-btn px-2.5 py-1 bg-[#EA6C1A] hover:bg-[#D95F12] border-[#C2530E] disabled:opacity-40 text-xs font-semibold text-white"
          >
            Start Attempt
          </button>

          <button
            type="button"
            disabled={!canStopAttempt || busy}
            onClick={() => session && runAction(() => api.stopAttempt(session.id))}
            className="tv-btn inline-flex items-center gap-1 px-2.5 py-1 bg-rose-50 hover:bg-rose-100 border-rose-300 disabled:opacity-40 text-xs font-semibold text-rose-700"
          >
            <Square className="w-3 h-3 fill-current" />
            Stop Attempt
          </button>

          <button
            type="button"
            disabled={!canResetRobot || busy}
            onClick={() => session && runAction(() => api.resetCompetitionRobot(session.id))}
            className="tv-btn inline-flex items-center gap-1 px-2.5 py-1 bg-[#FFFFFF] hover:bg-[#FAF6F0] disabled:opacity-40 text-xs font-medium text-[#1E293B]"
          >
            <RotateCcw className="w-3 h-3" />
            Reset Robot
          </button>

          <button
            type="button"
            disabled={!session || !['ATTEMPT_RUNNING', 'READY_FOR_NEXT_ATTEMPT'].includes(state)}
            onClick={() => session && runAction(() => api.addTouchPenalty(session.id))}
            className="tv-btn px-2.5 py-1 bg-[#FFF3E6] hover:bg-[#F5E6D3] border-[#FDBA74] disabled:opacity-40 text-xs font-semibold text-[#C2530E]"
          >
            + Touch Penalty
          </button>

          <button
            type="button"
            disabled={!session?.saved_route}
            onClick={() => setShowRouteModal(true)}
            className="tv-btn inline-flex items-center gap-1 px-2.5 py-1 bg-[#FFFFFF] hover:bg-[#FAF6F0] disabled:opacity-40 text-xs font-medium text-[#1E293B]"
          >
            <RouteIcon className="w-3.5 h-3.5 text-[#EA6C1A]" />
            Saved Route
          </button>

          {canFinishEarly && (
            <button
              type="button"
              onClick={() => session && runAction(() => api.finishCompetition(session.id))}
              className="tv-btn px-2.5 py-1 bg-[#16A34A] hover:bg-[#15803D] border-[#15803D] text-xs font-semibold text-white"
            >
              Finish
            </button>
          )}

          <button
            type="button"
            disabled={!session}
            onClick={() => setShowResultsModal(true)}
            className="tv-btn inline-flex items-center gap-1 px-2.5 py-1 bg-[#FFFFFF] hover:bg-[#FAF6F0] disabled:opacity-40 text-xs font-semibold text-[#1E293B]"
          >
            <Award className="w-3.5 h-3.5 text-[#EA6C1A]" />
            Results
          </button>

          {session && (
            <button
              type="button"
              onClick={handleResetCompetition}
              className="tv-btn px-2.5 py-1 bg-[#FFFFFF] hover:bg-[#FAF6F0] text-xs font-medium text-[#475569]"
            >
              New Event
            </button>
          )}
        </div>
      </div>

      {errorMsg && (
        <div className="px-4 py-2 bg-rose-50 border-b border-rose-200 text-xs font-semibold text-rose-800 flex items-center justify-between">
          <span className="flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
            {errorMsg}
          </span>
          <button type="button" onClick={() => setErrorMsg(null)} className="text-rose-600 hover:text-rose-900">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* BODY 3-COLUMN LAYOUT */}
      <div className="flex-1 flex min-h-0 overflow-hidden">
        {/* LEFT PANEL — COMPETITION RULES & SETUP */}
        <aside className="w-72 shrink-0 bg-[#FAF6F0] border-r border-[#E2D9CE] overflow-y-auto p-3 space-y-3 text-xs">
          <section className="tv-panel p-3 space-y-2">
            <h2 className="text-[11px] font-bold uppercase tracking-wider text-[#475569]">
              Competition Profile
            </h2>
            <select
              disabled={isLocked || Boolean(session && state !== 'COMPETITION_SETUP')}
              value={selectedProfileId}
              onChange={(e) => handleProfileChange(e.target.value)}
              className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-lg px-2.5 py-1.5 text-xs font-semibold text-[#1E293B] disabled:opacity-50"
            >
              {profiles.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            {editableProfile && (
              <p className="text-[11px] text-[#64748B] leading-relaxed">{editableProfile.description}</p>
            )}
            {editableProfile && !editableProfile.allows_wall_micromouse_firmware && (
              <div className="p-2.5 rounded-lg bg-[#FFF3E6] border border-[#FDBA74] text-[#9A3412] text-[11px] flex items-start gap-2 font-medium">
                <ShieldAlert className="w-4 h-4 text-[#EA6C1A] shrink-0 mt-0.5" />
                <span>
                  Line-maze category (`{editableProfile.category}`): USI-27 wall-sensing flood-fill firmware is disabled under this profile. Select IIT Jodhpur Prometeo or Custom Competition for wall-sensing Micromouse runs.
                </span>
              </div>
            )}
          </section>

          {/* Competition Track & Firmware Selector */}
          <section className="tv-panel p-3 space-y-2">
            <div className="flex items-center justify-between">
              <h2 className="text-[11px] font-bold uppercase tracking-wider text-[#475569]">
                Arena &amp; Firmware
              </h2>
              <button
                type="button"
                disabled={isLocked}
                onClick={onOpenTrackUpload}
                className="text-[11px] text-[#EA6C1A] hover:underline font-semibold disabled:opacity-40"
              >
                Upload Maze
              </button>
            </div>
            <select
              disabled={isLocked || Boolean(session && state !== 'COMPETITION_SETUP')}
              value={presets.some((p) => p.id === maze?.id) ? maze?.id : '__custom__'}
              onChange={(e) => {
                const chosen = presets.find((p) => p.id === e.target.value);
                if (chosen) onSelectMaze(chosen);
              }}
              className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-lg px-2 py-1 text-xs font-medium text-[#1E293B] disabled:opacity-50"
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
            <select
              disabled={isLocked || Boolean(session && state !== 'COMPETITION_SETUP')}
              value={activeProjectId}
              onChange={(e) => onSelectProject(e.target.value)}
              className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-lg px-2 py-1 text-xs font-medium text-[#1E293B] disabled:opacity-50"
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </section>

          {/* Editable Rule Parameters */}
          {editableProfile && (
            <section className="tv-panel p-3 space-y-2">
              <div className="flex items-center justify-between">
                <h2 className="text-[11px] font-bold uppercase tracking-wider text-[#475569]">
                  Event Rules
                </h2>
                <button
                  type="button"
                  disabled={Boolean(session && state !== 'COMPETITION_SETUP')}
                  onClick={() =>
                    setEditableProfile({
                      ...editableProfile,
                      enforce_competition_locks: !editableProfile.enforce_competition_locks,
                    })
                  }
                  className="inline-flex items-center gap-1 text-[10px] font-semibold text-[#1E293B] hover:text-[#EA6C1A] disabled:opacity-40"
                >
                  {editableProfile.enforce_competition_locks ? (
                    <>
                      <Lock className="w-3 h-3 text-[#EA6C1A]" /> Strict Locks
                    </>
                  ) : (
                    <>
                      <Unlock className="w-3 h-3 text-emerald-600" /> Practice Mode
                    </>
                  )}
                </button>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <label className="space-y-0.5">
                  <span className="text-[10px] font-medium text-[#64748B]">Calibration (s)</span>
                  <input
                    type="number"
                    min={10}
                    max={3600}
                    disabled={Boolean(session && state !== 'COMPETITION_SETUP')}
                    value={editableProfile.calibration_seconds}
                    onChange={(e) =>
                      setEditableProfile({ ...editableProfile, calibration_seconds: Math.max(5, Number(e.target.value)) })
                    }
                    className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-md px-2 py-1 font-mono font-semibold text-[#1E293B] disabled:opacity-50"
                  />
                </label>
                <label className="space-y-0.5">
                  <span className="text-[10px] font-medium text-[#64748B]">Competition (s)</span>
                  <input
                    type="number"
                    min={10}
                    max={3600}
                    disabled={Boolean(session && state !== 'COMPETITION_SETUP')}
                    value={editableProfile.competition_seconds}
                    onChange={(e) =>
                      setEditableProfile({ ...editableProfile, competition_seconds: Math.max(5, Number(e.target.value)) })
                    }
                    className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-md px-2 py-1 font-mono font-semibold text-[#1E293B] disabled:opacity-50"
                  />
                </label>
                <label className="space-y-0.5">
                  <span className="text-[10px] font-medium text-[#64748B]">Max Attempts</span>
                  <input
                    type="number"
                    min={1}
                    max={20}
                    disabled={Boolean(session && state !== 'COMPETITION_SETUP')}
                    value={editableProfile.max_attempts}
                    onChange={(e) =>
                      setEditableProfile({ ...editableProfile, max_attempts: Math.max(1, Number(e.target.value)) })
                    }
                    className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-md px-2 py-1 font-mono font-semibold text-[#1E293B] disabled:opacity-50"
                  />
                </label>
                <label className="space-y-0.5">
                  <span className="text-[10px] font-medium text-[#64748B]">Touch Penalty (s)</span>
                  <input
                    type="number"
                    min={0}
                    max={300}
                    disabled={Boolean(session && state !== 'COMPETITION_SETUP')}
                    value={editableProfile.touch_penalty_seconds}
                    onChange={(e) =>
                      setEditableProfile({ ...editableProfile, touch_penalty_seconds: Math.max(0, Number(e.target.value)) })
                    }
                    className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-md px-2 py-1 font-mono font-semibold text-[#1E293B] disabled:opacity-50"
                  />
                </label>
              </div>

              <label className="block space-y-0.5">
                <span className="text-[10px] font-medium text-[#64748B]">Exploration Strategy</span>
                <select
                  disabled={Boolean(session && state !== 'COMPETITION_SETUP')}
                  value={editableProfile.exploration_strategy}
                  onChange={(e) =>
                    setEditableProfile({
                      ...editableProfile,
                      exploration_strategy: e.target.value as CompetitionProfile['exploration_strategy'],
                    })
                  }
                  className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-md px-2 py-1 text-[#1E293B] font-medium disabled:opacity-50"
                >
                  <option value="goal_directed">Goal-Directed Exploration</option>
                  <option value="exhaustive">Exhaustive Exploration (Backtracking)</option>
                </select>
              </label>

              <label className="block space-y-0.5">
                <span className="text-[10px] font-medium text-[#64748B]">Route Optimization</span>
                <select
                  disabled={Boolean(session && state !== 'COMPETITION_SETUP')}
                  value={editableProfile.route_optimization}
                  onChange={(e) =>
                    setEditableProfile({
                      ...editableProfile,
                      route_optimization: e.target.value as CompetitionProfile['route_optimization'],
                    })
                  }
                  className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-md px-2 py-1 text-[#1E293B] font-medium disabled:opacity-50"
                >
                  <option value="shortest_distance">Shortest Distance (Cells)</option>
                  <option value="fewest_turns">Fewest Turns</option>
                  <option value="balanced">Balanced Distance + Turns</option>
                </select>
              </label>

              <label className="block space-y-0.5">
                <span className="text-[10px] font-medium text-[#64748B]">Scoring Method</span>
                <select
                  disabled={Boolean(session && state !== 'COMPETITION_SETUP')}
                  value={editableProfile.scoring_method}
                  onChange={(e) =>
                    setEditableProfile({
                      ...editableProfile,
                      scoring_method: e.target.value as CompetitionProfile['scoring_method'],
                    })
                  }
                  className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-md px-2 py-1 text-[#1E293B] font-medium disabled:opacity-50"
                >
                  <option value="fastest_time">Fastest Valid Run (+ Penalties)</option>
                  <option value="shortest_distance">Shortest Valid Distance</option>
                  <option value="penalty_adjusted_time">Penalty-Adjusted Time</option>
                  <option value="mms_score">MMS Scoring Formula</option>
                  <option value="custom_formula">Custom Event Formula</option>
                </select>
              </label>

              {editableProfile.scoring_method === 'custom_formula' && (
                <label className="block space-y-0.5">
                  <span className="text-[10px] font-medium text-[#64748B]">Formula (time_s, cells, turns, touches...)</span>
                  <input
                    type="text"
                    disabled={Boolean(session && state !== 'COMPETITION_SETUP')}
                    value={editableProfile.custom_formula}
                    onChange={(e) => setEditableProfile({ ...editableProfile, custom_formula: e.target.value })}
                    className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-md px-2 py-1 font-mono text-[11px] text-[#0284C7]"
                  />
                </label>
              )}

              <label className="flex items-center justify-between pt-1 text-[11px] font-medium text-[#1E293B]">
                <span>Allow Unknown Passages</span>
                <input
                  type="checkbox"
                  disabled={Boolean(session && state !== 'COMPETITION_SETUP')}
                  checked={Boolean(editableProfile.allow_unknown_in_final_run)}
                  onChange={(e) =>
                    setEditableProfile({ ...editableProfile, allow_unknown_in_final_run: e.target.checked })
                  }
                  className="accent-[#EA6C1A]"
                />
              </label>

              {editableProfile.motion_timing && (
                <div className="p-2 rounded-lg bg-[#FAF6F0] border border-[#E2D9CE] space-y-1 text-[10px] text-[#64748B]">
                  <div className="font-semibold text-[#C2530E]">
                    Motion Timing Model (Estimated)
                  </div>
                  <div className="grid grid-cols-2 gap-1 font-mono text-[#1E293B]">
                    <span>Top: {editableProfile.motion_timing.max_linear_speed_mps} m/s</span>
                    <span>Accel: {editableProfile.motion_timing.linear_accel_mps2} m/s²</span>
                    <span>90°: {editableProfile.motion_timing.turn_90_seconds}s</span>
                    <span>180°: {editableProfile.motion_timing.turn_180_seconds}s</span>
                  </div>
                </div>
              )}
            </section>
          )}
        </aside>

        {/* CENTRE — SIMULATOR & COMPETITION EVENT LOG */}
        <main className="flex-1 flex flex-col min-w-0 min-h-0 bg-[#FAF6F0]">
          <div className="flex-1 p-3 min-h-0 flex flex-col">
            {maze ? (
              <MazeCanvas
                maze={maze}
                snapshot={canvasSnapshot}
                editMode="none"
                onEditModeChange={() => {}}
                onToggleWall={() => {}}
                onSetStart={() => {}}
                onToggleGoal={() => {}}
                isRunning={state === 'CALIBRATION' || state === 'ATTEMPT_RUNNING'}
                savedRouteCells={session?.saved_route?.cells}
                showSavedRoute={Boolean(session?.saved_route?.valid)}
                readOnly
              />
            ) : (
              <div className="flex-1 flex items-center justify-center text-[#64748B]">Select a maze track.</div>
            )}
          </div>

          <div className="h-36 shrink-0 bg-[#283548] border-t border-[#334155] flex flex-col">
            <div className="px-3 py-1 bg-[#334155] border-b border-[#475569] text-[11px] font-bold text-[#FDBA74] flex justify-between font-mono">
              <span>COMPETITION EVENT &amp; TELEMETRY LOG</span>
              <span className="text-[#CBD5E1]">{session?.events_log.length ?? 0} events</span>
            </div>
            <div className="flex-1 overflow-y-auto px-3 py-1.5 font-mono text-[11px] space-y-0.5 bg-[#1E293B] text-slate-100">
              {!session || session.events_log.length === 0 ? (
                <div className="text-[#94A3B8] italic">
                  Configure competition profile and click Start Competition to reveal the maze and begin Stage 1 (Calibration).
                </div>
              ) : (
                session.events_log.map((line, idx) => (
                  <div
                    key={idx}
                    className={
                      line.includes('WARNING') || line.includes('ERROR')
                        ? 'text-[#FDBA74]'
                        : line.includes('SUCCEEDED')
                        ? 'text-emerald-300'
                        : line.startsWith('[TRACE]')
                        ? 'text-sky-300'
                        : 'text-slate-100'
                    }
                  >
                    {line}
                  </div>
                ))
              )}
            </div>
          </div>
        </main>

        {/* RIGHT PANEL — STAGE INFO, SAVED ROUTE & ATTEMPT LEADERBOARD */}
        <aside className="w-80 shrink-0 bg-[#FAF6F0] border-l border-[#E2D9CE] overflow-y-auto p-3 space-y-3 text-xs">
          {/* Calibration & Frozen Map Card */}
          <div className="tv-panel p-3 space-y-2">
            <div className="text-[11px] font-bold uppercase tracking-wider text-[#475569]">
              Stage 1 &amp; 2 — Calibration &amp; Map
            </div>
            <div className="grid grid-cols-2 gap-1.5 text-[11px]">
              <div className="p-2 rounded-lg bg-[#FAF6F0] border border-[#E2D9CE]">
                <div className="text-[10px] text-[#64748B] font-mono">STRATEGY</div>
                <div className="font-mono font-bold text-[#0284C7]">{activeProfile?.exploration_strategy}</div>
              </div>
              <div className="p-2 rounded-lg bg-[#FAF6F0] border border-[#E2D9CE]">
                <div className="text-[10px] text-[#64748B] font-mono">COVERAGE</div>
                <div className="font-mono font-bold text-[#EA6C1A]">
                  {session?.frozen_map
                    ? `${session.frozen_map.visited_cells.length}/${session.frozen_map.total_cells} (${session.frozen_map.exploration_pct}%)`
                    : canvasSnapshot
                    ? `${canvasSnapshot.stats.visited_cells}/${canvasSnapshot.stats.total_cells} (${canvasSnapshot.stats.exploration_pct}%)`
                    : '0%'}
                </div>
              </div>
            </div>

            {session?.saved_route && (
              <div className="p-2 rounded-lg bg-[#FAF6F0] border border-[#E2D9CE] space-y-1 text-[11px]">
                <div className="flex items-center justify-between">
                  <span className="text-[#1E293B] font-semibold">Saved Route</span>
                  {session.saved_route.globally_proven_shortest ? (
                    <span className="text-emerald-700 font-mono text-[10px] font-bold">PROVEN SHORTEST</span>
                  ) : (
                    <span className="text-[#C2530E] font-mono text-[10px] font-bold">UNEXPLORED BYPASS POSSIBLE</span>
                  )}
                </div>
                {session.saved_route.valid ? (
                  <div className="font-mono font-semibold text-[#1E293B]">
                    {session.saved_route.distance_cells} cells • {session.saved_route.turns} turns (
                    {session.saved_route.method})
                  </div>
                ) : (
                  <div className="text-rose-600 font-semibold">{session.saved_route.failure_reason}</div>
                )}
                {session.saved_route.warning && (
                  <div className="text-[10px] text-[#9A3412] bg-[#FFF3E6] p-1.5 rounded border border-[#FDBA74]">
                    {session.saved_route.warning}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Attempt History / Leaderboard */}
          <div className="tv-panel p-3 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold uppercase tracking-wider text-[#475569]">
                Attempt Leaderboard
              </span>
              <span className="font-mono text-[10px] font-bold text-[#EA6C1A]">
                {session?.attempts.length ?? 0} / {activeProfile?.max_attempts ?? 5}
              </span>
            </div>

            {!session || session.attempts.length === 0 ? (
              <div className="text-[11px] text-[#64748B] italic">No competition attempts run yet.</div>
            ) : (
              <div className="space-y-1.5">
                {session.attempts.map((att) => {
                  const isBest = session.results.best_attempt?.attempt_number === att.attempt_number;
                  return (
                    <div
                      key={att.attempt_number}
                      className={`p-2 rounded-lg border text-[11px] ${
                        isBest
                          ? 'bg-emerald-50/70 border-emerald-300 text-[#1E293B]'
                          : att.succeeded
                          ? 'bg-[#FAF6F0] border-[#E2D9CE] text-[#1E293B]'
                          : 'bg-rose-50 border-rose-200 text-[#1E293B]'
                      }`}
                    >
                      <div className="flex items-center justify-between font-mono">
                        <span className="font-bold text-[#1E293B]">
                          #{att.attempt_number} {isBest && '★ BEST'}{' '}
                          <span className="text-[9px] px-1.5 py-0.5 rounded bg-[#FFFFFF] text-[#0284C7] border border-[#CBD5E1]">
                            {att.used_cpp_firmware !== false ? 'C++ findGoal()' : 'Replay'}
                          </span>
                        </span>
                        <span className={att.succeeded ? 'text-emerald-700 font-bold' : 'text-rose-700 font-bold'}>
                          {att.status}
                        </span>
                      </div>
                      <div className="grid grid-cols-3 gap-1 mt-1 font-mono text-[10px] text-[#475569]">
                        <span title="Simulated robot execution time (estimated, independent of UI playback speed)">
                          SimT: {att.execution_time_s.toFixed(2)}s
                        </span>
                        <span>Dist: {att.distance_cells}c</span>
                        <span>Turns: {att.turns}</span>
                      </div>
                      {att.route_comparison && (
                        <div className="text-[10px] text-[#64748B] mt-0.5 truncate" title={att.route_comparison.discrepancy_note}>
                          {att.route_comparison.discrepancy_note}
                        </div>
                      )}
                      <div className="flex items-center justify-between mt-1 text-[10px]">
                        <span className="text-[#64748B]">Penalties: {att.penalties_s}s</span>
                        <span className="font-digital font-bold text-[#EA6C1A]">
                          {att.final_score !== null ? `Score: ${att.final_score}` : 'NOT SCORED'}
                        </span>
                      </div>
                      {att.failure_reason && (
                        <div className="text-[10px] text-rose-700 mt-1">{att.failure_reason}</div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* Final Result Summary */}
          {session && (
            <div className="tv-panel p-3 space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-bold uppercase tracking-wider text-[#475569]">
                  Competition Result
                </span>
                <span
                  className={`font-mono text-[11px] font-bold ${
                    session.results.result_status === 'COMPLETED' ? 'text-emerald-700' : 'text-rose-700'
                  }`}
                >
                  {session.results.result_status}
                </span>
              </div>
              {session.results.best_attempt ? (
                <div className="p-2 rounded-lg bg-emerald-50 border border-emerald-200 text-[11px] space-y-0.5">
                  <div className="flex items-center gap-1.5 text-emerald-800 font-bold">
                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                    Best Run: Attempt #{session.results.best_attempt.attempt_number}
                  </div>
                  <div className="font-mono text-[#1E293B]">
                    Score: <span className="text-[#EA6C1A] font-bold">{session.results.best_attempt.final_score}</span> | Time:{' '}
                    {session.results.best_attempt.execution_time_s.toFixed(2)}s
                  </div>
                </div>
              ) : (
                <div className="text-[11px] text-[#64748B]">
                  No valid successful attempt recorded yet.
                </div>
              )}
            </div>
          )}
        </aside>
      </div>

      {/* SAVED ROUTE MODAL */}
      {showRouteModal && session?.saved_route && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-xs p-4">
          <div className="tv-panel w-full max-w-xl p-4 space-y-3 bg-[#FFFFFF]">
            <div className="flex items-center justify-between">
              <h3 className="font-digital text-sm font-bold text-[#1E293B]">
                Frozen Map &amp; Reference Shortest Path (Python Verifier)
              </h3>
              <button type="button" onClick={() => setShowRouteModal(false)} className="text-[#64748B] hover:text-[#1E293B]">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="text-[11px] text-[#64748B]">
              Reference route computed by Python Dijkstra for independent verification only. Competition attempts execute real C++ firmware (<span className="font-mono text-[#EA6C1A] font-semibold">findGoal()</span>).
            </div>
            <div className="text-xs text-[#1E293B] font-medium space-y-1">
              <div>Distance: {session.saved_route.distance_cells} cells ({session.saved_route.distance_half_steps} half-steps)</div>
              <div>Turns: {session.saved_route.turns} | Method: {session.saved_route.method}</div>
              <div>Maze Hash: <span className="font-mono font-bold text-[#EA6C1A]">{session.frozen_map?.maze_hash}</span></div>
            </div>
            <div className="max-h-40 overflow-y-auto p-2.5 rounded-lg bg-[#1E293B] border border-[#334155] font-mono text-[11px] text-sky-300">
              {session.saved_route.cells.map((c) => `(${c.x},${c.y})`).join(' → ')}
            </div>
            <div className="max-h-32 overflow-y-auto p-2.5 rounded-lg bg-[#1E293B] border border-[#334155] font-mono text-[11px] text-[#FDBA74]">
              {session.saved_route.movement_sequence.join(', ')}
            </div>
          </div>
        </div>
      )}

      {/* FINAL RESULTS MODAL */}
      {showResultsModal && session && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-xs p-4">
          <div className="tv-panel w-full max-w-lg p-5 space-y-3 bg-[#FFFFFF]">
            <div className="flex items-center justify-between">
              <h3 className="font-digital text-base font-bold text-[#1E293B] flex items-center gap-2">
                <Trophy className="w-5 h-5 text-[#EA6C1A]" />
                Final Competition Results
              </h3>
              <button type="button" onClick={() => setShowResultsModal(false)} className="text-[#64748B] hover:text-[#1E293B]">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="grid grid-cols-2 gap-2 text-xs">
              <div className="p-2.5 rounded-lg bg-[#FAF6F0] border border-[#E2D9CE]">
                <div className="text-[#64748B] text-[10px] font-mono">STATUS</div>
                <div className="font-digital font-bold text-[#0284C7]">{session.results.result_status}</div>
              </div>
              <div className="p-2.5 rounded-lg bg-[#FAF6F0] border border-[#E2D9CE]">
                <div className="text-[#64748B] text-[10px] font-mono">ATTEMPTS (VALID / FAILED)</div>
                <div className="font-mono font-bold text-[#1E293B]">
                  {session.results.total_attempts} ({session.results.successful_attempts} / {session.results.failed_attempts})
                </div>
              </div>
              <div className="p-2.5 rounded-lg bg-[#FAF6F0] border border-[#E2D9CE]">
                <div className="text-[#64748B] text-[10px] font-semibold">Calibration Time</div>
                <div className="font-mono font-bold text-[#1E293B]">{session.results.calibration_elapsed_s}s</div>
              </div>
              <div className="p-2.5 rounded-lg bg-[#FAF6F0] border border-[#E2D9CE]">
                <div className="text-[#64748B] text-[10px] font-semibold">Competition Time</div>
                <div className="font-mono font-bold text-[#1E293B]">{session.results.competition_elapsed_s}s</div>
              </div>
            </div>
            {session.results.best_attempt ? (
              <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-xs space-y-1">
                <div className="font-bold text-emerald-800">
                  Winner: Attempt #{session.results.best_attempt.attempt_number}
                </div>
                <div className="font-mono text-[#1E293B]">
                  Final Score: <span className="text-[#EA6C1A] font-bold">{session.results.best_attempt.final_score}</span> | Run Time:{' '}
                  {session.results.best_attempt.execution_time_s.toFixed(2)}s | Dist:{' '}
                  {session.results.best_attempt.distance_cells} cells | Turns:{' '}
                  {session.results.best_attempt.turns}
                </div>
              </div>
            ) : (
              <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800">
                NOT COMPLETED — No successful attempt reached the goal within the competition rules.
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
