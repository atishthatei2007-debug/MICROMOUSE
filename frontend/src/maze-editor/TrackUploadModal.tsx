import React, { useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  FileCode2,
  FileText,
  Image as ImageIcon,
  RotateCw,
  SlidersHorizontal,
  Upload,
  X,
} from 'lucide-react';
import { api } from '../services/api';
import type { ImageDetectionResponse, MazeData, MazeValidationResult, PdfUploadResponse } from '../types';

interface TrackUploadModalProps {
  open: boolean;
  firmwareMazeSize: number;
  onClose: () => void;
  onConfirmMaze: (maze: MazeData) => void;
}

export const TrackUploadModal: React.FC<TrackUploadModalProps> = ({
  open,
  firmwareMazeSize,
  onClose,
  onConfirmMaze,
}) => {
  const [tab, setTab] = useState<'native' | 'pdf' | 'image'>('native');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // PDF state
  const [pdfData, setPdfData] = useState<PdfUploadResponse | null>(null);
  const [selectedPage, setSelectedPage] = useState<number>(0);

  // Image / detection confirmation state
  const [detection, setDetection] = useState<ImageDetectionResponse | null>(null);
  const [editableMaze, setEditableMaze] = useState<MazeData | null>(null);
  const [validation, setValidation] = useState<MazeValidationResult | null>(null);

  // Calibration controls
  const [gridSizeOverride, setGridSizeOverride] = useState<string>('auto');
  const [rotationDeg, setRotationDeg] = useState<number>(0);
  const [thresholdBias, setThresholdBias] = useState<number>(0);
  const [cropBox, setCropBox] = useState({ x: 0, y: 0, w: 1, h: 1 });

  if (!open) return null;

  const resetAll = () => {
    setError(null);
    setPdfData(null);
    setDetection(null);
    setEditableMaze(null);
    setValidation(null);
    setRotationDeg(0);
    setThresholdBias(0);
    setGridSizeOverride('auto');
    setCropBox({ x: 0, y: 0, w: 1, h: 1 });
  };

  const handleNativeUpload = async (file: File) => {
    setBusy(true);
    setError(null);
    try {
      const res = await api.uploadNativeMaze(file);
      const val = await api.validateMaze(res.maze, firmwareMazeSize);
      setEditableMaze(res.maze);
      setValidation(val);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to parse maze file');
    } finally {
      setBusy(false);
    }
  };

  const handlePdfUpload = async (file: File) => {
    setBusy(true);
    setError(null);
    setDetection(null);
    setEditableMaze(null);
    try {
      const res = await api.uploadPdf(file);
      setPdfData(res);
      setSelectedPage(0);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load PDF');
    } finally {
      setBusy(false);
    }
  };

  const handleExtractPdfPage = async (pageIdx: number) => {
    if (!pdfData) return;
    setBusy(true);
    setError(null);
    try {
      const dim = gridSizeOverride === 'auto' ? undefined : Number(gridSizeOverride);
      const res = await api.extractPdfPage({
        pdf_token: pdfData.pdf_token,
        page_index: pageIdx,
        width: dim,
        height: dim,
        rotation_deg: rotationDeg,
        threshold_bias: thresholdBias,
      });
      setDetection(res);
      setEditableMaze(res.maze);
      setValidation(await api.validateMaze(res.maze, firmwareMazeSize));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to detect maze on PDF page');
    } finally {
      setBusy(false);
    }
  };

  const handleImageUpload = async (file: File) => {
    setBusy(true);
    setError(null);
    try {
      const dim = gridSizeOverride === 'auto' ? undefined : Number(gridSizeOverride);
      const res = await api.uploadImage(file, {
        width: dim,
        height: dim,
        rotation_deg: rotationDeg,
        threshold_bias: thresholdBias,
      });
      setDetection(res);
      setEditableMaze(res.maze);
      setValidation(await api.validateMaze(res.maze, firmwareMazeSize));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to detect maze from image');
    } finally {
      setBusy(false);
    }
  };

  const handleReprocess = async () => {
    if (!detection) return;
    setBusy(true);
    setError(null);
    try {
      const dim = gridSizeOverride === 'auto' ? undefined : Number(gridSizeOverride);
      const res = await api.reprocessImage({
        image_token: detection.image_token,
        width: dim,
        height: dim,
        crop_x: cropBox.x,
        crop_y: cropBox.y,
        crop_w: cropBox.w,
        crop_h: cropBox.h,
        rotation_deg: rotationDeg,
        threshold_bias: thresholdBias,
        auto_deskew: rotationDeg === 0,
      });
      setDetection(res);
      setEditableMaze(res.maze);
      setValidation(await api.validateMaze(res.maze, firmwareMazeSize));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Reprocess failed');
    } finally {
      setBusy(false);
    }
  };

  const toggleDetectedWall = async (x: number, y: number, dir: 'n' | 'e' | 's' | 'w') => {
    if (!editableMaze) return;
    const w = editableMaze.width;
    const h = editableMaze.height;
    const nextWalls = editableMaze.walls.map((col) => col.map((c) => ({ ...c })));
    const newVal = !nextWalls[x][y][dir];
    nextWalls[x][y][dir] = newVal;
    if (dir === 'n' && y + 1 < h) nextWalls[x][y + 1].s = newVal;
    if (dir === 's' && y - 1 >= 0) nextWalls[x][y - 1].n = newVal;
    if (dir === 'e' && x + 1 < w) nextWalls[x + 1][y].w = newVal;
    if (dir === 'w' && x - 1 >= 0) nextWalls[x - 1][y].e = newVal;

    const updated: MazeData = { ...editableMaze, walls: nextWalls };
    setEditableMaze(updated);
    setValidation(await api.validateMaze(updated, firmwareMazeSize));
  };

  const cellPx = editableMaze ? (editableMaze.width <= 8 ? 36 : 21) : 24;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-xs p-4">
      <div className="tv-panel w-full max-w-5xl max-h-[90vh] flex flex-col bg-[#FAF6F0] overflow-hidden shadow-xl">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-3.5 bg-[#FFFFFF] border-b border-[#E2D9CE]">
          <div className="flex items-center gap-2.5">
            <Upload className="w-5 h-5 text-[#EA6C1A]" />
            <div>
              <h2 className="font-digital text-base font-bold text-[#1E293B]">Track &amp; Maze Upload Pipeline</h2>
              <p className="text-xs text-[#64748B]">
                Import native MMS tracks (.map, .num, .txt, .svg) or extract &amp; verify walls from PDF/PNG/JPG
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-[#64748B] hover:text-[#1E293B] hover:bg-[#F3ECE2]"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Mode Tabs */}
        <div className="flex items-center gap-2 px-5 py-2.5 bg-[#FAF6F0] border-b border-[#E2D9CE]">
          {[
            { id: 'native', label: 'Native (.map / .num / .txt / .svg)', icon: FileCode2 },
            { id: 'pdf', label: 'PDF Track Extraction', icon: FileText },
            { id: 'image', label: 'Image Upload (PNG / JPG)', icon: ImageIcon },
          ].map((t) => {
            const Icon = t.icon;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => {
                  setTab(t.id as 'native' | 'pdf' | 'image');
                  resetAll();
                }}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border text-xs font-semibold transition ${
                  tab === t.id
                    ? 'bg-[#EA6C1A] text-white border-[#EA6C1A]'
                    : 'text-[#475569] hover:text-[#1E293B] hover:bg-[#F3ECE2] border-transparent'
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                {t.label}
              </button>
            );
          })}
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {error && (
            <div className="flex items-center gap-2 px-3 py-2.5 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 text-xs font-medium">
              <AlertTriangle className="w-4 h-4 shrink-0 text-rose-600" />
              <span>{error}</span>
            </div>
          )}

          {/* Upload Dropzone */}
          <div className="flex flex-wrap items-center justify-between gap-4 p-4 rounded-xl bg-[#FFFFFF] border-2 border-dashed border-[#CBD5E1]">
            <div>
              <div className="text-sm font-semibold text-[#1E293B]">
                {tab === 'native' && 'Select a .map, .num, .txt, or .svg maze file'}
                {tab === 'pdf' && 'Upload a PDF document containing a Micromouse track'}
                {tab === 'image' && 'Upload a PNG or JPEG image of a Micromouse maze'}
              </div>
              <div className="text-xs text-[#64748B] mt-0.5">
                {tab === 'native'
                  ? 'Parsed directly in MMS coordinate space (0,0 = bottom-left).'
                  : 'Always review and manually correct detected walls before loading into the simulator.'}
              </div>
            </div>
            <label className="tv-btn cursor-pointer inline-flex items-center gap-2 px-4 py-2 bg-[#EA6C1A] hover:bg-[#D95F12] border-[#C2530E] text-white text-xs font-semibold">
              <Upload className="w-4 h-4" />
              {busy ? 'Processing...' : 'Choose File'}
              <input
                type="file"
                className="hidden"
                accept={
                  tab === 'native'
                    ? '.map,.num,.txt,.svg'
                    : tab === 'pdf'
                    ? '.pdf'
                    : '.png,.jpg,.jpeg'
                }
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (!f) return;
                  if (tab === 'native') handleNativeUpload(f);
                  else if (tab === 'pdf') handlePdfUpload(f);
                  else handleImageUpload(f);
                  e.currentTarget.value = '';
                }}
              />
            </label>
          </div>

          {/* PDF Page Selector */}
          {tab === 'pdf' && pdfData && (
            <div className="space-y-2.5">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-bold uppercase tracking-wider text-[#475569]">
                  Select Page from {pdfData.filename} ({pdfData.page_count} pages)
                </h3>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => handleExtractPdfPage(selectedPage)}
                  className="tv-btn px-3 py-1.5 bg-[#EA6C1A] hover:bg-[#D95F12] border-[#C2530E] text-white text-xs font-semibold disabled:opacity-50"
                >
                  {busy ? 'Detecting...' : `Detect Maze on Page ${selectedPage + 1}`}
                </button>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                {pdfData.pages.map((p) => (
                  <button
                    key={p.page_index}
                    type="button"
                    onClick={() => {
                      setSelectedPage(p.page_index);
                      handleExtractPdfPage(p.page_index);
                    }}
                    className={`p-2 rounded-lg border text-left transition ${
                      selectedPage === p.page_index
                        ? 'border-[#EA6C1A] bg-[#FFF3E6]'
                        : 'border-[#E2D9CE] bg-[#FFFFFF] hover:bg-[#FAF6F0]'
                    }`}
                  >
                    <img
                      src={p.preview_base64}
                      alt={`Page ${p.page_index + 1}`}
                      className="w-full h-28 object-contain bg-white rounded border border-[#E2D9CE]"
                    />
                    <div className="mt-1.5 text-[11px] font-semibold text-[#1E293B]">
                      Page {p.page_index + 1} ({p.width}×{p.height})
                    </div>
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Detection & Calibration + Manual Correction */}
          {editableMaze && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              {/* Left: Source + OpenCV Overlay & Calibration */}
              {detection ? (
                <div className="tv-panel p-3.5 space-y-3">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-[#1E293B] flex items-center gap-1.5">
                      <SlidersHorizontal className="w-3.5 h-3.5 text-[#EA6C1A]" />
                      Vision Calibration ({Math.round(detection.confidence * 100)}% confidence)
                    </span>
                    <span className="text-[11px] text-[#64748B] font-mono font-semibold">
                      Deskew: {detection.applied_deskew_deg}°
                    </span>
                  </div>

                  {detection.uncertain && (
                    <div className="flex items-center gap-2 px-2.5 py-1.5 rounded-lg bg-[#FFF3E6] border border-[#FDBA74] text-[#9A3412] text-[11px] font-medium">
                      <AlertTriangle className="w-3.5 h-3.5 shrink-0 text-[#EA6C1A]" />
                      <span>
                        Low extraction confidence. Adjust calibration sliders or manually correct walls on the right before confirming.
                      </span>
                    </div>
                  )}

                  <img
                    src={detection.overlay_base64}
                    alt="Detected Grid Overlay"
                    className="w-full max-h-72 object-contain rounded-lg border border-[#CBD5E1] bg-slate-900"
                  />

                  <div className="grid grid-cols-3 gap-2 text-xs">
                    <label className="space-y-1">
                      <span className="text-[#64748B] font-medium block">Grid Size</span>
                      <select
                        value={gridSizeOverride}
                        onChange={(e) => setGridSizeOverride(e.target.value)}
                        className="w-full bg-[#FAF6F0] border border-[#D6CCC2] rounded-md px-2 py-1 text-[#1E293B] font-medium"
                      >
                        <option value="auto">Auto ({detection.detected_width}×{detection.detected_height})</option>
                        <option value="8">8 × 8</option>
                        <option value="16">16 × 16</option>
                        <option value="6">6 × 6</option>
                        <option value="10">10 × 10</option>
                        <option value="12">12 × 12</option>
                      </select>
                    </label>
                    <label className="space-y-1">
                      <span className="text-[#64748B] font-medium block">Rotate ({rotationDeg}°)</span>
                      <input
                        type="range"
                        min={-15}
                        max={15}
                        step={0.5}
                        value={rotationDeg}
                        onChange={(e) => setRotationDeg(Number(e.target.value))}
                        className="w-full accent-[#EA6C1A]"
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="text-[#64748B] font-medium block">Sensitivity ({thresholdBias.toFixed(2)})</span>
                      <input
                        type="range"
                        min={-0.25}
                        max={0.25}
                        step={0.05}
                        value={thresholdBias}
                        onChange={(e) => setThresholdBias(Number(e.target.value))}
                        className="w-full accent-[#EA6C1A]"
                      />
                    </label>
                  </div>

                  {/* Crop sliders */}
                  <div className="grid grid-cols-4 gap-2 text-[11px] text-[#64748B] font-medium">
                    <label>
                      Left {Math.round(cropBox.x * 100)}%
                      <input
                        type="range"
                        min={0}
                        max={0.4}
                        step={0.02}
                        value={cropBox.x}
                        onChange={(e) => setCropBox((c) => ({ ...c, x: Number(e.target.value) }))}
                        className="w-full accent-[#EA6C1A]"
                      />
                    </label>
                    <label>
                      Top {Math.round(cropBox.y * 100)}%
                      <input
                        type="range"
                        min={0}
                        max={0.4}
                        step={0.02}
                        value={cropBox.y}
                        onChange={(e) => setCropBox((c) => ({ ...c, y: Number(e.target.value) }))}
                        className="w-full accent-[#EA6C1A]"
                      />
                    </label>
                    <label>
                      Width {Math.round(cropBox.w * 100)}%
                      <input
                        type="range"
                        min={0.4}
                        max={1}
                        step={0.02}
                        value={cropBox.w}
                        onChange={(e) => setCropBox((c) => ({ ...c, w: Number(e.target.value) }))}
                        className="w-full accent-[#EA6C1A]"
                      />
                    </label>
                    <label>
                      Height {Math.round(cropBox.h * 100)}%
                      <input
                        type="range"
                        min={0.4}
                        max={1}
                        step={0.02}
                        value={cropBox.h}
                        onChange={(e) => setCropBox((c) => ({ ...c, h: Number(e.target.value) }))}
                        className="w-full accent-[#EA6C1A]"
                      />
                    </label>
                  </div>

                  <button
                    type="button"
                    disabled={busy}
                    onClick={handleReprocess}
                    className="tv-btn w-full inline-flex items-center justify-center gap-1.5 py-1.5 bg-[#334155] hover:bg-[#1E293B] border-[#334155] text-xs font-semibold text-white"
                  >
                    <RotateCw className="w-3.5 h-3.5" />
                    Re-run Wall Detection with Calibration
                  </button>
                </div>
              ) : (
                <div className="tv-panel p-4 space-y-2 text-xs text-[#1E293B]">
                  <div className="font-semibold text-[#1E293B]">Parsed Native Track Summary</div>
                  <div>Name: {editableMaze.name}</div>
                  <div>
                    Dimensions: <span className="font-mono font-bold text-[#EA6C1A]">{editableMaze.width} × {editableMaze.height}</span>
                  </div>
                  <div>Source Format: <span className="font-mono">{editableMaze.source_format}</span></div>
                  <p className="text-[#64748B] pt-2">
                    Click any cell wall on the interactive preview to the right to make manual adjustments before loading.
                  </p>
                </div>
              )}

              {/* Right: Interactive Wall Correction Preview */}
              <div className="tv-panel p-3.5 flex flex-col items-center space-y-3">
                <div className="w-full flex items-center justify-between text-xs">
                  <span className="font-semibold text-[#1E293B]">
                    Confirm &amp; Correct Detected Walls ({editableMaze.width}×{editableMaze.height})
                  </span>
                  <span className="text-[#64748B]">Click any edge to toggle wall</span>
                </div>

                <div className="overflow-auto max-h-80 p-2 bg-[#1E293B] rounded-lg border border-[#334155]">
                  <svg
                    width={editableMaze.width * cellPx + 20}
                    height={editableMaze.height * cellPx + 20}
                  >
                    {Array.from({ length: editableMaze.width }).map((_, x) =>
                      Array.from({ length: editableMaze.height }).map((__, y) => {
                        const px = 10 + x * cellPx;
                        const py = 10 + (editableMaze.height - 1 - y) * cellPx;
                        const w = editableMaze.walls[x][y];
                        return (
                          <g key={`ed-${x}-${y}`}>
                            <rect
                              x={px}
                              y={py}
                              width={cellPx}
                              height={cellPx}
                              fill="#0b1120"
                              stroke="#1e293b"
                              strokeWidth={0.5}
                            />
                            <line
                              x1={px}
                              y1={py}
                              x2={px + cellPx}
                              y2={py}
                              stroke={w.n ? '#22d3ee' : 'transparent'}
                              strokeWidth={3}
                            />
                            <line
                              x1={px}
                              y1={py}
                              x2={px + cellPx}
                              y2={py}
                              stroke="transparent"
                              strokeWidth={10}
                              className="cursor-pointer hover:stroke-amber-400/50"
                              onClick={() => toggleDetectedWall(x, y, 'n')}
                            />
                            <line
                              x1={px}
                              y1={py}
                              x2={px}
                              y2={py + cellPx}
                              stroke={w.w ? '#22d3ee' : 'transparent'}
                              strokeWidth={3}
                            />
                            <line
                              x1={px}
                              y1={py}
                              x2={px}
                              y2={py + cellPx}
                              stroke="transparent"
                              strokeWidth={10}
                              className="cursor-pointer hover:stroke-amber-400/50"
                              onClick={() => toggleDetectedWall(x, y, 'w')}
                            />
                            {y === 0 && (
                              <>
                                <line
                                  x1={px}
                                  y1={py + cellPx}
                                  x2={px + cellPx}
                                  y2={py + cellPx}
                                  stroke={w.s ? '#22d3ee' : 'transparent'}
                                  strokeWidth={3}
                                />
                                <line
                                  x1={px}
                                  y1={py + cellPx}
                                  x2={px + cellPx}
                                  y2={py + cellPx}
                                  stroke="transparent"
                                  strokeWidth={10}
                                  className="cursor-pointer hover:stroke-amber-400/50"
                                  onClick={() => toggleDetectedWall(x, y, 's')}
                                />
                              </>
                            )}
                            {x === editableMaze.width - 1 && (
                              <>
                                <line
                                  x1={px + cellPx}
                                  y1={py}
                                  x2={px + cellPx}
                                  y2={py + cellPx}
                                  stroke={w.e ? '#22d3ee' : 'transparent'}
                                  strokeWidth={3}
                                />
                                <line
                                  x1={px + cellPx}
                                  y1={py}
                                  x2={px + cellPx}
                                  y2={py + cellPx}
                                  stroke="transparent"
                                  strokeWidth={10}
                                  className="cursor-pointer hover:stroke-amber-400/50"
                                  onClick={() => toggleDetectedWall(x, y, 'e')}
                                />
                              </>
                            )}
                          </g>
                        );
                      })
                    )}
                  </svg>
                </div>

                {/* Validation feedback */}
                {validation && (
                  <div className="w-full space-y-1 text-xs">
                    {validation.valid ? (
                      <div className="flex items-center gap-1.5 font-semibold text-emerald-700">
                        <CheckCircle2 className="w-4 h-4" />
                        Valid track! Shortest path: {validation.shortest_path_steps} steps.
                      </div>
                    ) : (
                      validation.errors.map((errMsg, i) => (
                        <div key={i} className="flex items-center gap-1.5 font-medium text-rose-700">
                          <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                          {errMsg}
                        </div>
                      ))
                    )}
                    {validation.warnings.map((wMsg, i) => (
                      <div key={`w-${i}`} className="flex items-center gap-1.5 font-medium text-[#EA6C1A]">
                        <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                        {wMsg}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-end gap-2.5 px-5 py-3 border-t border-[#E2D9CE] bg-[#FFFFFF]">
          <button
            type="button"
            onClick={onClose}
            className="tv-btn px-3.5 py-1.5 bg-[#FFFFFF] hover:bg-[#FAF6F0] text-xs font-medium text-[#475569]"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={!editableMaze}
            onClick={() => {
              if (!editableMaze) return;
              onConfirmMaze(editableMaze);
              onClose();
            }}
            className="tv-btn px-4 py-1.5 bg-[#EA6C1A] hover:bg-[#D95F12] border-[#C2530E] disabled:opacity-40 text-xs font-semibold text-white"
          >
            Confirm &amp; Load Track into Simulator
          </button>
        </div>
      </div>
    </div>
  );
};
