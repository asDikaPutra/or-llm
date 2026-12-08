import { useState } from 'react';
import {
  Activity,
  FileSearch,
  Lock,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
} from 'lucide-react';
import type { ConnectionMode, HealthResponse, WorkspaceTab } from '../types/mmve';

interface TopBarProps {
  activeTab: WorkspaceTab;
  onSelectTab: (tab: WorkspaceTab) => void;
  mode: ConnectionMode;
  onChangeMode: (mode: ConnectionMode) => void;
  apiBaseUrl: string;
  onChangeApiBaseUrl: (val: string) => void;
  apiKey: string;
  onChangeApiKey: (val: string) => void;
  health: HealthResponse | null;
  healthError: string | null;
  onCheckHealth: () => void;
}

const TABS: Array<{ id: WorkspaceTab; label: string; Icon: typeof ShieldCheck }> = [
  { id: 'workbench', label: 'Workbench', Icon: SlidersHorizontal },
  { id: 'psve', label: 'PSVE Studio', Icon: FileSearch },
  { id: 'privacy', label: 'Privacy Proxy', Icon: Lock },
  { id: 'governance', label: 'Governance', Icon: Activity },
];

export function TopBar({
  activeTab,
  onSelectTab,
  mode,
  onChangeMode,
  apiBaseUrl,
  onChangeApiBaseUrl,
  apiKey,
  onChangeApiKey,
  health,
  healthError,
  onCheckHealth,
}: TopBarProps) {
  const [showSettings, setShowSettings] = useState(false);

  const dotClass =
    mode === 'demo' ? 'ok' : health ? 'ok' : healthError ? 'err' : 'warn';
  const statusLabel =
    mode === 'demo'
      ? 'Sandbox Offline'
      : health
        ? `API v${health.api_version}`
        : healthError
          ? 'API Offline'
          : 'Menghubungkan…';

  return (
    <header className="topbar" role="banner">
      <div className="brand">
        <div className="brand-mark" aria-hidden="true">
          OR
        </div>
        <div className="brand-text">
          <span className="brand-title">OR-LLM Verification Workbench</span>
          <span className="brand-sub">PSVE · MMVE (Z3) · Privacy Proxy · HiGHS</span>
        </div>
      </div>

      <nav className="nav-tabs" role="tablist" aria-label="Navigasi ruang kerja">
        {TABS.map(({ id, label, Icon }) => (
          <button
            key={id}
            id={`nav-tab-${id}`}
            role="tab"
            type="button"
            aria-selected={activeTab === id}
            aria-controls={`panel-${id}`}
            className="nav-tab"
            onClick={() => onSelectTab(id)}
          >
            <Icon size={15} strokeWidth={2} aria-hidden="true" />
            <span>{label}</span>
          </button>
        ))}
      </nav>

      <div className="topbar-actions">
        <div className="mode-segmented" role="group" aria-label="Mode koneksi backend">
          <button
            id="mode-btn-demo"
            type="button"
            className={`mode-btn ${mode === 'demo' ? 'active' : ''}`}
            onClick={() => onChangeMode('demo')}
          >
            Demo
          </button>
          <button
            id="mode-btn-live"
            type="button"
            className={`mode-btn ${mode === 'live' ? 'active' : ''}`}
            onClick={() => onChangeMode('live')}
          >
            API Live
          </button>
        </div>

        <button
          id="api-settings-trigger"
          type="button"
          className="health-chip"
          onClick={() => setShowSettings((prev) => !prev)}
          aria-expanded={showSettings}
          aria-label="Status dan konfigurasi koneksi API"
        >
          <span className={`status-dot ${dotClass}`} aria-hidden="true" />
          <span>{statusLabel}</span>
          <Settings size={13} aria-hidden="true" />
        </button>

        {showSettings && (
          <div className="settings-popover" role="dialog" aria-label="Konfigurasi koneksi FastAPI">
            <div className="row-between" style={{ marginBottom: 12 }}>
              <strong style={{ fontSize: 13.5 }}>Koneksi FastAPI /api/v1</strong>
              <span className={`chip ${health ? 'chip-success' : 'chip-neutral'}`}>
                {health ? `${health.solver_backend} · ${health.database_dialect}` : 'Belum terhubung'}
              </span>
            </div>

            <div className="stack-sm">
              <div>
                <label className="field-label" htmlFor="api-base-url-input">
                  Base URL (kosongkan untuk proxy Vite)
                </label>
                <input
                  id="api-base-url-input"
                  className="input mono"
                  value={apiBaseUrl}
                  onChange={(e) => onChangeApiBaseUrl(e.target.value)}
                  placeholder="http://127.0.0.1:8000"
                />
              </div>

              <div>
                <label className="field-label" htmlFor="api-key-input">
                  X-API-Key (opsional, bila auth aktif)
                </label>
                <input
                  id="api-key-input"
                  type="password"
                  className="input mono"
                  value={apiKey}
                  onChange={(e) => onChangeApiKey(e.target.value)}
                  placeholder="mmve_live_..."
                />
              </div>

              {healthError && (
                <div className="alert-banner error" style={{ marginBottom: 0, padding: '8px 10px', fontSize: 12 }}>
                  <span>{healthError}</span>
                </div>
              )}

              <div className="row-between" style={{ marginTop: 6 }}>
                <button
                  id="check-health-btn"
                  type="button"
                  className="btn btn-tonal btn-sm"
                  onClick={onCheckHealth}
                >
                  Uji /health
                </button>
                <button
                  type="button"
                  className="btn btn-outlined btn-sm"
                  onClick={() => setShowSettings(false)}
                >
                  Tutup
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </header>
  );
}
