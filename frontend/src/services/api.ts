import type {
  CompileResult,
  CompetitionProfile,
  CompetitionSnapshot,
  FirmwareProject,
  ImageDetectionResponse,
  MazeData,
  MazeValidationResult,
  PdfUploadResponse,
} from '../types';

async function handleJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(body.detail || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  async getPresets(): Promise<MazeData[]> {
    return handleJson(await fetch('/api/mazes/presets'));
  },

  async createEmptyMaze(width: number, height: number, name = 'Custom Maze'): Promise<MazeData> {
    const params = new URLSearchParams({ width: String(width), height: String(height), name });
    return handleJson(await fetch(`/api/mazes/empty?${params}`, { method: 'POST' }));
  },

  async validateMaze(maze: MazeData, firmwareMazeSize?: number): Promise<MazeValidationResult> {
    return handleJson(
      await fetch('/api/mazes/validate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ maze, firmware_maze_size: firmwareMazeSize ?? null }),
      })
    );
  },

  async normalizeMaze(maze: MazeData): Promise<MazeData> {
    return handleJson(
      await fetch('/api/mazes/normalize', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(maze),
      })
    );
  },

  async uploadNativeMaze(file: File): Promise<{ maze: MazeData; validation: MazeValidationResult }> {
    const fd = new FormData();
    fd.append('file', file);
    return handleJson(await fetch('/api/mazes/upload-native', { method: 'POST', body: fd }));
  },

  async exportMaze(maze: MazeData, fmt: 'map' | 'num'): Promise<{ filename: string; format: string; content: string }> {
    return handleJson(
      await fetch(`/api/mazes/export?fmt=${fmt}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(maze),
      })
    );
  },

  async uploadPdf(file: File): Promise<PdfUploadResponse> {
    const fd = new FormData();
    fd.append('file', file);
    return handleJson(await fetch('/api/mazes/upload-pdf', { method: 'POST', body: fd }));
  },

  async extractPdfPage(params: {
    pdf_token: string;
    page_index: number;
    width?: number;
    height?: number;
    rotation_deg?: number;
    threshold_bias?: number;
    auto_deskew?: boolean;
  }): Promise<ImageDetectionResponse> {
    return handleJson(
      await fetch('/api/mazes/extract-pdf-page', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(params),
      })
    );
  },

  async uploadImage(
    file: File,
    opts?: { width?: number; height?: number; rotation_deg?: number; threshold_bias?: number; auto_deskew?: boolean }
  ): Promise<ImageDetectionResponse> {
    const fd = new FormData();
    fd.append('file', file);
    if (opts?.width) fd.append('width', String(opts.width));
    if (opts?.height) fd.append('height', String(opts.height));
    if (opts?.rotation_deg !== undefined) fd.append('rotation_deg', String(opts.rotation_deg));
    if (opts?.threshold_bias !== undefined) fd.append('threshold_bias', String(opts.threshold_bias));
    if (opts?.auto_deskew !== undefined) fd.append('auto_deskew', String(opts.auto_deskew));
    return handleJson(await fetch('/api/mazes/upload-image', { method: 'POST', body: fd }));
  },

  async reprocessImage(cfg: {
    image_token: string;
    width?: number;
    height?: number;
    crop_x?: number;
    crop_y?: number;
    crop_w?: number;
    crop_h?: number;
    rotation_deg?: number;
    threshold_bias?: number;
    auto_deskew?: boolean;
  }): Promise<ImageDetectionResponse> {
    return handleJson(
      await fetch('/api/mazes/reprocess-image', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(cfg),
      })
    );
  },

  async listFirmwareProjects(): Promise<FirmwareProject[]> {
    return handleJson(await fetch('/api/firmware/projects'));
  },

  async resetDefaultFirmware(): Promise<FirmwareProject> {
    return handleJson(await fetch('/api/firmware/projects/usi-27-default/reset', { method: 'POST' }));
  },

  async updateFirmwareFile(projectId: string, path: string, content: string): Promise<FirmwareProject> {
    return handleJson(
      await fetch(`/api/firmware/projects/${encodeURIComponent(projectId)}/file`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path, content }),
      })
    );
  },

  async uploadFirmwareFiles(name: string, files: File[]): Promise<FirmwareProject> {
    const fd = new FormData();
    fd.append('name', name);
    files.forEach((f) => fd.append('files', f));
    return handleJson(await fetch('/api/firmware/upload-files', { method: 'POST', body: fd }));
  },

  async uploadFirmwareZip(name: string, file: File): Promise<FirmwareProject> {
    const fd = new FormData();
    fd.append('name', name);
    fd.append('file', file);
    return handleJson(await fetch('/api/firmware/upload-zip', { method: 'POST', body: fd }));
  },

  async importGithubFirmware(repoUrl: string, name?: string): Promise<FirmwareProject> {
    return handleJson(
      await fetch('/api/firmware/import-github', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ repo_url: repoUrl, name }),
      })
    );
  },

  async compileFirmware(projectId: string, mazeSize?: number): Promise<CompileResult> {
    return handleJson(
      await fetch('/api/firmware/compile', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project_id: projectId, maze_size: mazeSize ?? null }),
      })
    );
  },

  // ---------------- COMPETITION API ----------------

  async listCompetitionProfiles(): Promise<CompetitionProfile[]> {
    return handleJson(await fetch('/api/competition/profiles'));
  },

  async createCompetitionSession(params: {
    profile_id: string;
    profile_overrides?: CompetitionProfile;
    maze: MazeData;
    firmware_project_id: string;
    speed: number;
  }): Promise<CompetitionSnapshot> {
    return handleJson(
      await fetch('/api/competition/sessions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(params),
      })
    );
  },

  async getCompetitionSession(compId: string): Promise<CompetitionSnapshot> {
    return handleJson(await fetch(`/api/competition/sessions/${encodeURIComponent(compId)}`));
  },

  async revealCompetitionMaze(compId: string): Promise<CompetitionSnapshot> {
    return handleJson(
      await fetch(`/api/competition/sessions/${encodeURIComponent(compId)}/reveal`, { method: 'POST' })
    );
  },

  async startCalibration(compId: string): Promise<CompetitionSnapshot> {
    return handleJson(
      await fetch(`/api/competition/sessions/${encodeURIComponent(compId)}/start-calibration`, { method: 'POST' })
    );
  },

  async endCalibration(compId: string): Promise<CompetitionSnapshot> {
    return handleJson(
      await fetch(`/api/competition/sessions/${encodeURIComponent(compId)}/end-calibration`, { method: 'POST' })
    );
  },

  async startAttempt(compId: string): Promise<CompetitionSnapshot> {
    return handleJson(
      await fetch(`/api/competition/sessions/${encodeURIComponent(compId)}/start-attempt`, { method: 'POST' })
    );
  },

  async stopAttempt(compId: string): Promise<CompetitionSnapshot> {
    return handleJson(
      await fetch(`/api/competition/sessions/${encodeURIComponent(compId)}/stop-attempt`, { method: 'POST' })
    );
  },

  async resetCompetitionRobot(compId: string): Promise<CompetitionSnapshot> {
    return handleJson(
      await fetch(`/api/competition/sessions/${encodeURIComponent(compId)}/reset-robot`, { method: 'POST' })
    );
  },

  async addTouchPenalty(compId: string): Promise<CompetitionSnapshot> {
    return handleJson(
      await fetch(`/api/competition/sessions/${encodeURIComponent(compId)}/touch-penalty`, { method: 'POST' })
    );
  },

  async finishCompetition(compId: string): Promise<CompetitionSnapshot> {
    return handleJson(
      await fetch(`/api/competition/sessions/${encodeURIComponent(compId)}/finish`, { method: 'POST' })
    );
  },

  async cancelCompetition(compId: string): Promise<CompetitionSnapshot> {
    return handleJson(
      await fetch(`/api/competition/sessions/${encodeURIComponent(compId)}/cancel`, { method: 'POST' })
    );
  },

  async setCompetitionSpeed(compId: string, speed: number): Promise<{ speed: number }> {
    return handleJson(
      await fetch(`/api/competition/sessions/${encodeURIComponent(compId)}/speed`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ speed }),
      })
    );
  },
};
