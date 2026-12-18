import React, { useEffect, useState } from 'react';
import Editor from '@monaco-editor/react';
import {
  CheckCircle2,
  FileCode2,
  FolderArchive,
  GitBranch,
  Hammer,
  RotateCcw,
  Save,
  Upload,
  XCircle,
} from 'lucide-react';
import { api } from '../services/api';
import type { CompileResult, FirmwareProject } from '../types';

interface FirmwareEditorPanelProps {
  projects: FirmwareProject[];
  activeProject: FirmwareProject | null;
  mazeSizeProfile: number;
  onSelectProject: (id: string) => void;
  onProjectsUpdated: (projects: FirmwareProject[], selectId?: string) => void;
  onCompileResult: (res: CompileResult) => void;
}

export const FirmwareEditorPanel: React.FC<FirmwareEditorPanelProps> = ({
  projects,
  activeProject,
  mazeSizeProfile,
  onSelectProject,
  onProjectsUpdated,
  onCompileResult,
}) => {
  const [selectedFile, setSelectedFile] = useState<string>('');
  const [draftContent, setDraftContent] = useState<string>('');
  const [dirty, setDirty] = useState(false);
  const [building, setBuilding] = useState(false);
  const [githubUrl, setGithubUrl] = useState('https://github.com/USI-27/microMouse');
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const [lastCompile, setLastCompile] = useState<CompileResult | null>(null);

  useEffect(() => {
    if (!activeProject || activeProject.files.length === 0) return;
    const exists = activeProject.files.find((f) => f.path === selectedFile);
    const target =
      exists ||
      activeProject.files.find((f) => f.path === 'Maze_Algorithm.cpp') ||
      activeProject.files[0];
    setSelectedFile(target.path);
    setDraftContent(target.content);
    setDirty(false);
  }, [activeProject?.id]);

  const currentFileObj = activeProject?.files.find((f) => f.path === selectedFile);

  const handleSelectFile = (path: string) => {
    if (!activeProject) return;
    const f = activeProject.files.find((item) => item.path === path);
    if (f) {
      setSelectedFile(f.path);
      setDraftContent(f.content);
      setDirty(false);
    }
  };

  const handleSaveFile = async () => {
    if (!activeProject || !selectedFile) return;
    const updated = await api.updateFirmwareFile(activeProject.id, selectedFile, draftContent);
    const nextList = projects.map((p) => (p.id === updated.id ? updated : p));
    onProjectsUpdated(nextList, updated.id);
    setDirty(false);
  };

  const handleBuild = async () => {
    if (!activeProject) return;
    setBuilding(true);
    setImportError(null);
    try {
      if (dirty && selectedFile) {
        await handleSaveFile();
      }
      const res = await api.compileFirmware(activeProject.id, mazeSizeProfile);
      setLastCompile(res);
      onCompileResult(res);
      const refreshed = await api.listFirmwareProjects();
      onProjectsUpdated(refreshed, activeProject.id);
    } catch (err) {
      setImportError(err instanceof Error ? err.message : 'Build failed');
    } finally {
      setBuilding(false);
    }
  };

  const handleGithubImport = async () => {
    if (!githubUrl.trim()) return;
    setImporting(true);
    setImportError(null);
    try {
      const created = await api.importGithubFirmware(githubUrl.trim());
      const refreshed = await api.listFirmwareProjects();
      onProjectsUpdated(refreshed, created.id);
    } catch (err) {
      setImportError(err instanceof Error ? err.message : 'GitHub import failed');
    } finally {
      setImporting(false);
    }
  };

  const handleZipUpload = async (file: File) => {
    setImporting(true);
    setImportError(null);
    try {
      const created = await api.uploadFirmwareZip(file.name.replace(/\.zip$/i, ''), file);
      const refreshed = await api.listFirmwareProjects();
      onProjectsUpdated(refreshed, created.id);
    } catch (err) {
      setImportError(err instanceof Error ? err.message : 'ZIP upload failed');
    } finally {
      setImporting(false);
    }
  };

  const handleSourceFilesUpload = async (files: FileList) => {
    setImporting(true);
    setImportError(null);
    try {
      const created = await api.uploadFirmwareFiles('Uploaded C++ Firmware', Array.from(files));
      const refreshed = await api.listFirmwareProjects();
      onProjectsUpdated(refreshed, created.id);
    } catch (err) {
      setImportError(err instanceof Error ? err.message : 'File upload failed');
    } finally {
      setImporting(false);
    }
  };

  const handleResetDefault = async () => {
    setImporting(true);
    try {
      const resetProj = await api.resetDefaultFirmware();
      const refreshed = await api.listFirmwareProjects();
      onProjectsUpdated(refreshed, resetProj.id);
      const f = resetProj.files.find((item) => item.path === selectedFile) || resetProj.files[0];
      if (f) {
        setSelectedFile(f.path);
        setDraftContent(f.content);
        setDirty(false);
      }
    } finally {
      setImporting(false);
    }
  };

  return (
    <div className="flex flex-col h-full bg-[#1E293B] rounded-xl border border-[#CBD5E1] shadow-sm overflow-hidden">
      {/* Top Bar: Import & Build */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 bg-[#FFFFFF] border-b border-[#E2D9CE]">
        <div className="flex items-center gap-2 flex-wrap">
          <select
            value={activeProject?.id || ''}
            onChange={(e) => onSelectProject(e.target.value)}
            className="bg-[#FAF6F0] border border-[#D6CCC2] rounded-lg px-2.5 py-1 text-xs font-semibold text-[#1E293B] max-w-56"
          >
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} ({p.project_kind})
              </option>
            ))}
          </select>

          <div className="flex items-center gap-1 bg-[#FAF6F0] border border-[#D6CCC2] rounded-lg px-2 py-0.5">
            <GitBranch className="w-3.5 h-3.5 text-[#EA6C1A]" />
            <input
              type="text"
              value={githubUrl}
              onChange={(e) => setGithubUrl(e.target.value)}
              placeholder="https://github.com/owner/repo"
              className="bg-transparent text-xs font-mono text-[#1E293B] focus:outline-none w-48"
            />
            <button
              type="button"
              disabled={importing}
              onClick={handleGithubImport}
              className="px-2 py-0.5 rounded-md bg-[#334155] hover:bg-[#1E293B] text-[11px] font-semibold text-white"
            >
              {importing ? 'Cloning...' : 'Import'}
            </button>
          </div>

          <label className="tv-btn cursor-pointer inline-flex items-center gap-1 px-2.5 py-1 bg-[#FFFFFF] hover:bg-[#FAF6F0] text-xs font-medium text-[#1E293B]">
            <FolderArchive className="w-3.5 h-3.5 text-[#EA6C1A]" />
            ZIP
            <input
              type="file"
              accept=".zip"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) handleZipUpload(f);
                e.currentTarget.value = '';
              }}
            />
          </label>

          <label className="tv-btn cursor-pointer inline-flex items-center gap-1 px-2.5 py-1 bg-[#FFFFFF] hover:bg-[#FAF6F0] text-xs font-medium text-[#1E293B]">
            <Upload className="w-3.5 h-3.5 text-[#EA6C1A]" />
            .cpp/.h/.ino
            <input
              type="file"
              multiple
              accept=".cpp,.c,.h,.hpp,.ino"
              className="hidden"
              onChange={(e) => {
                if (e.target.files?.length) handleSourceFilesUpload(e.target.files);
                e.currentTarget.value = '';
              }}
            />
          </label>

          {activeProject?.id === 'usi-27-default' && (
            <button
              type="button"
              onClick={handleResetDefault}
              className="tv-btn inline-flex items-center gap-1 px-2 py-1 bg-[#FFF3E6] hover:bg-[#F5E6D3] border-[#FDBA74] text-xs font-semibold text-[#C2530E]"
              title="Restore default USI-27 firmware files"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              Restore
            </button>
          )}
        </div>

        <div className="flex items-center gap-2">
          {dirty && (
            <button
              type="button"
              onClick={handleSaveFile}
              className="tv-btn inline-flex items-center gap-1 px-2.5 py-1 bg-[#16A34A] hover:bg-[#15803D] border-[#15803D] text-xs font-semibold text-white"
            >
              <Save className="w-3.5 h-3.5" />
              Save
            </button>
          )}
          <button
            type="button"
            disabled={building || !activeProject}
            onClick={handleBuild}
            className="tv-btn inline-flex items-center gap-1.5 px-3 py-1 bg-[#EA6C1A] hover:bg-[#D95F12] border-[#C2530E] disabled:opacity-50 text-xs font-semibold text-white"
          >
            <Hammer className="w-3.5 h-3.5" />
            {building ? 'Compiling...' : `Build (${mazeSizeProfile}×${mazeSizeProfile})`}
          </button>
        </div>
      </div>

      {importError && (
        <div className="px-3 py-1.5 bg-rose-50 border-b border-rose-200 text-xs font-semibold text-rose-800">
          {importError}
        </div>
      )}

      {/* Main Split: File Explorer + Monaco Editor */}
      <div className="flex-1 flex min-h-0">
        {/* Source Explorer */}
        <div className="w-56 shrink-0 bg-[#FAF6F0] border-r border-[#E2D9CE] overflow-y-auto p-2 space-y-1">
          <div className="text-[10px] font-bold uppercase tracking-wider text-[#64748B] px-2 py-1">
            Firmware Source Files
          </div>
          {activeProject?.files.map((f) => (
            <button
              key={f.path}
              type="button"
              onClick={() => handleSelectFile(f.path)}
              className={`w-full flex items-center gap-1.5 px-2 py-1.5 rounded-lg text-left text-xs font-mono truncate transition ${
                selectedFile === f.path
                  ? 'bg-[#FFF3E6] text-[#C2530E] border border-[#FDBA74] font-semibold'
                  : 'text-[#475569] hover:text-[#1E293B] hover:bg-[#F3ECE2] border border-transparent'
              }`}
            >
              <FileCode2 className="w-3.5 h-3.5 shrink-0" />
              <span className="truncate">{f.path}</span>
            </button>
          ))}
        </div>

        {/* Monaco C++ Editor */}
        <div className="flex-1 flex flex-col min-w-0 bg-[#1E293B]">
          <div className="flex items-center justify-between px-3 py-1 bg-[#283548] border-b border-[#334155] text-[11px] text-[#CBD5E1]">
            <span className="font-mono text-slate-100">
              {selectedFile} {currentFileObj?.readonly ? '(Hardware Reference Only)' : ''}
              {dirty ? ' • modified' : ''}
            </span>
            {lastCompile && (
              <span
                className={`inline-flex items-center gap-1 font-semibold ${
                  lastCompile.success ? 'text-emerald-300' : 'text-rose-300'
                }`}
              >
                {lastCompile.success ? (
                  <CheckCircle2 className="w-3.5 h-3.5" />
                ) : (
                  <XCircle className="w-3.5 h-3.5" />
                )}
                {lastCompile.success
                  ? `Built ${lastCompile.maze_size}×${lastCompile.maze_size} in ${lastCompile.duration_ms}ms`
                  : 'Build failed'}
              </span>
            )}
          </div>
          <div className="flex-1 min-h-[420px]">
            <Editor
              height="100%"
              language="cpp"
              theme="vs-dark"
              value={draftContent}
              onChange={(v) => {
                if (currentFileObj?.readonly) return;
                setDraftContent(v ?? '');
                setDirty(true);
              }}
              options={{
                readOnly: Boolean(currentFileObj?.readonly),
                fontSize: 13,
                fontFamily: 'JetBrains Mono, monospace',
                minimap: { enabled: false },
                scrollBeyondLastLine: false,
                automaticLayout: true,
              }}
            />
          </div>
        </div>
      </div>
    </div>
  );
};
