import { useCallback, useEffect, useRef, useState } from 'react';
import type { LogEntry, MazeData, MoveEvent, SimulationSnapshot } from '../types';

export function useSimulationSocket() {
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimerRef = useRef<number | null>(null);
  const unmountedRef = useRef(false);
  const logIdRef = useRef(1);

  const [connected, setConnected] = useState(false);
  const [snapshot, setSnapshot] = useState<SimulationSnapshot | null>(null);
  const [status, setStatus] = useState<string>('IDLE');
  const [navMode, setNavMode] = useState<string>('IDLE');
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [moveHistory, setMoveHistory] = useState<MoveEvent[]>([]);

  const appendLog = useCallback((channel: LogEntry['channel'], message: string) => {
    const now = new Date().toLocaleTimeString('en-US', { hour12: false });
    setLogs((prev) => {
      const next = [...prev, { id: logIdRef.current++, timestamp: now, channel, message }];
      return next.length > 500 ? next.slice(-500) : next;
    });
  }, []);

  const connect = useCallback(() => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      return wsRef.current;
    }
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/simulate`);
    ws.onopen = () => {
      setConnected(true);
      if (reconnectTimerRef.current) {
        window.clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
    };
    ws.onclose = () => {
      setConnected(false);
      wsRef.current = null;
      if (!unmountedRef.current && !reconnectTimerRef.current) {
        reconnectTimerRef.current = window.setTimeout(() => {
          reconnectTimerRef.current = null;
          if (!unmountedRef.current) connect();
        }, 1500);
      }
    };
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.state) {
          setSnapshot(msg.state);
          if (msg.state.stats?.status) {
            setStatus(msg.state.stats.status);
          }
        }
        if (msg.mode) {
          setNavMode(msg.mode);
        }
        if (msg.type === 'started') {
          setStatus('RUNNING');
          setMoveHistory([]);
          appendLog('sim', 'Simulation session started.');
        } else if (msg.type === 'step') {
          if (msg.event) {
            setMoveHistory((prev) => {
              const next = [...prev, msg.event as MoveEvent];
              return next.length > 400 ? next.slice(-400) : next;
            });
          }
        } else if (msg.type === 'log') {
          appendLog(msg.stream === 'sim' ? 'sim' : 'runtime', msg.line);
        } else if (msg.type === 'build_log') {
          if (msg.stdout) appendLog('build', msg.stdout);
          if (msg.stderr) appendLog(msg.success ? 'build' : 'error', msg.stderr);
        } else if (msg.type === 'error') {
          setStatus('FAILED');
          appendLog('error', msg.message || 'Simulation error');
        } else if (msg.type === 'status') {
          if (msg.status) setStatus(msg.status);
        } else if (msg.type === 'finished') {
          setStatus(msg.status || 'COMPLETED');
          appendLog(
            msg.status === 'COMPLETED' ? 'sim' : 'error',
            `Simulation finished with status: ${msg.status} (exit code ${msg.return_code})`
          );
        }
      } catch {
        // ignore malformed frame
      }
    };
    wsRef.current = ws;
    return ws;
  }, [appendLog]);

  useEffect(() => {
    unmountedRef.current = false;
    connect();
    return () => {
      unmountedRef.current = true;
      if (reconnectTimerRef.current) {
        window.clearTimeout(reconnectTimerRef.current);
      }
      wsRef.current?.close();
    };
  }, [connect]);

  const sendAction = useCallback(
    (payload: Record<string, unknown>) => {
      const ws = wsRef.current;
      if (!ws || ws.readyState !== WebSocket.OPEN) {
        const fresh = connect();
        fresh.addEventListener(
          'open',
          () => {
            fresh.send(JSON.stringify(payload));
          },
          { once: true }
        );
        return;
      }
      ws.send(JSON.stringify(payload));
    },
    [connect]
  );

  const startSimulation = useCallback(
    (params: {
      maze: MazeData;
      projectId: string;
      mazeSizeProfile: number;
      explorationRounds: number;
      speed: number;
      stepMode?: boolean;
      strictUsiParity?: boolean;
    }) => {
      setMoveHistory([]);
      setNavMode('EXPLORE_CENTRE');
      sendAction({
        action: 'start',
        maze: params.maze,
        project_id: params.projectId,
        maze_size_profile: params.mazeSizeProfile,
        exploration_rounds: params.explorationRounds,
        speed: params.speed,
        step_mode: Boolean(params.stepMode),
        strict_usi_parity: Boolean(params.strictUsiParity),
      });
    },
    [sendAction]
  );

  const pauseSimulation = useCallback(() => sendAction({ action: 'pause' }), [sendAction]);
  const resumeSimulation = useCallback(() => sendAction({ action: 'resume' }), [sendAction]);
  const stepForward = useCallback(() => sendAction({ action: 'step' }), [sendAction]);
  const stopSimulation = useCallback(() => sendAction({ action: 'stop' }), [sendAction]);
  const setSpeed = useCallback((speed: number) => sendAction({ action: 'speed', speed }), [sendAction]);
  const triggerResetSignal = useCallback(() => sendAction({ action: 'reset_signal' }), [sendAction]);

  const clearHistory = useCallback(() => {
    setSnapshot(null);
    setMoveHistory([]);
    setStatus('IDLE');
    setNavMode('IDLE');
    setLogs([]);
  }, []);

  return {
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
    setSpeed,
    triggerResetSignal,
    clearHistory,
  };
}
