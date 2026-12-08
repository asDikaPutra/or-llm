import { useId, useRef, useState } from 'react';
import {
  Activity,
  FileSearch,
  Lock,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
} from 'lucide-react';
import type { HealthResponse, WorkspaceTab } from '../types/mmve';

interface TopBarProps {
  activeTab: WorkspaceTab;
  onSelectTab: (tab: WorkspaceTab) => void;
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

const SUPPORTS_POPOVER =
  typeof HTMLElement !== 'undefined' && Object.hasOwn(HTMLElement.prototype, 'popover');

export function TopBar({
  activeTab,
  onSelectTab,
  apiBaseUrl,
  onChangeApiBaseUrl,
  apiKey,
  onChangeApiKey,
  health,
  healthError,
  onCheckHealth,
}: TopBarProps) {
  const popoverId = useId();
  const popoverRef = useRef<HTMLDivElement | null>(null);
  const [fallbackOpen, setFallbackOpen] = useState(false);

  const dotClass = health ? 'ok' : healthError ? 'err' : 'warn';
  const statusLabel = health
    ? `API v${health.api_version}`
    : healthError
      ? 'API Offline'
      : 'Menghubungkan…';

  const closeSettings = () => {
    if (SUPPORTS_POPOVER) {
      popoverRef.current?.hidePopover?.();
    } else {
      setFallbackOpen(false);
    }
  };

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
        <button
          id="api-settings-trigger"
          type="button"
          className="health-chip"
          {...(SUPPORTS_POPOVER
            ? { popoverTarget: popoverId }
            : {
                onClick: () => setFallbackOpen((prev) => !prev),
                'aria-expanded': fallbackOpen,
              })}
          aria-label="Status dan konfigurasi koneksi FastAPI"
        >
          <span className={`status-dot ${dotClass}`} aria-hidden="true" />
          <span>{statusLabel}</span>
          <Settings size={13} aria-hidden="true" />
        </button>

        <div
          ref={popoverRef}
          id={popoverId}
          {...(SUPPORTS_POPOVER
            ? { popover: 'auto' as const }
            : { hidden: !fallbackOpen })}
          className={`settings-popover ${SUPPORTS_POPOVER ? '' : 'settings-popover-fallback'}`}
          aria-label="Konfigurasi koneksi FastAPI"
        >
          <div className="row-between" style={{ marginBlockEnd: '0.75rem' }}>
            <strong style={{ fontSize: '0.875rem' }}>Koneksi FastAPI /api/v1</strong>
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
                type="url"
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
                autoComplete="off"
                className="input mono"
                value={apiKey}
                onChange={(e) => onChangeApiKey(e.target.value)}
                placeholder="mmve_live_..."
              />
            </div>

            {healthError && (
              <div
                className="alert-banner error"
                role="alert"
                style={{ marginBlockEnd: 0, paddingBlock: '0.5rem', paddingInline: '0.625rem', fontSize: '0.78rem' }}
              >
                <span>{healthError}</span>
              </div>
            )}

            <div className="row-between" style={{ marginBlockStart: '0.25rem' }}>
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
                onClick={closeSettings}
              >
                Tutup
              </button>
            </div>
          </div>
        </div>
      </div>
    </header>
  );
}
