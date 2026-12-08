import { useMemo, useState } from 'react';
import { CheckCircle2, Lock, RefreshCw, Search, ShieldAlert } from 'lucide-react';
import type { PSVEConfirmedHandoff, PrivacyPreviewResponse } from '../types/mmve';

interface PrivacyProxyViewProps {
  psir: Record<string, unknown> | null;
  handoff: PSVEConfirmedHandoff | null;
  privacyPreview: PrivacyPreviewResponse | null;
  loading: boolean;
  onRefreshPreview: () => void;
  onOpenWorkbench: () => void;
}

export function PrivacyProxyView({
  psir,
  handoff,
  privacyPreview,
  loading,
  onRefreshPreview,
  onOpenWorkbench,
}: PrivacyProxyViewProps) {
  const [probeTerm, setProbeTerm] = useState('');

  const rawJson = useMemo(() => (psir ? JSON.stringify(psir, null, 2) : ''), [psir]);
  const anonJson = useMemo(
    () => (privacyPreview ? JSON.stringify(privacyPreview.anonymized_psir, null, 2) : ''),
    [privacyPreview],
  );

  const probeTrimmed = probeTerm.trim();
  const probeHitRaw = probeTrimmed.length > 0 && rawJson.includes(probeTrimmed);
  const probeHitAnon = probeTrimmed.length > 0 && anonJson.includes(probeTrimmed);

  const approverName =
    handoff?.confirmed_by ||
    String((psir?.baseline as Record<string, unknown> | undefined)?.authority ?? '');
  const approverLeaked = Boolean(approverName && anonJson.includes(approverName));

  if (!psir) {
    return (
      <section id="panel-privacy" className="stack-md">
        <div className="page-header" style={{ marginBlockEnd: '0.5rem' }}>
          <div>
            <h1>Zero-Data-Exposure Privacy Proxy</h1>
            <p className="page-subtitle">
              Audit anonimisasi entitas, substitusi parameter numerik, dan redaksi prosa bebas sebelum panggilan
              LLM generator MIR (<span className="mono">/api/v1/privacy/preview</span>).
            </p>
          </div>
        </div>
        <div className="empty-state-box">
          <Lock size={28} color="var(--md-primary)" aria-hidden="true" />
          <h2 className="section-title">Belum Ada PSIR Aktif</h2>
          <p>
            Jalankan ekstraksi spesifikasi pada <strong>Prompt Studio</strong> di tab Workbench terlebih dahulu
            untuk membandingkan PSIR asli lokal melawan payload anonim outbound.
          </p>
          <button type="button" className="btn btn-primary btn-sm" onClick={onOpenWorkbench}>
            Buka Prompt Studio
          </button>
        </div>
      </section>
    );
  }

  return (
    <section id="panel-privacy" className="stack-md">
      <div className="page-header" style={{ marginBlockEnd: '0.5rem' }}>
        <div>
          <h1>Zero-Data-Exposure Privacy Proxy</h1>
          <p className="page-subtitle">
            Pseudonimisasi entitas bisnis, substitusi parameter numerik, dan redaksi penuh narasi bebas sebelum
            panggilan LLM generator MIR. <span className="mono">trace_bundle</span>, teks mentah pengguna, dan{' '}
            <span className="mono">confirmation_record</span> tidak pernah meninggalkan host lokal.
          </p>
        </div>
        <button
          id="privacy-refresh-btn"
          type="button"
          className="btn btn-outlined"
          onClick={onRefreshPreview}
          disabled={loading}
        >
          <RefreshCw size={15} aria-hidden="true" />
          <span>{loading ? 'Memproses…' : 'Muat Ulang Preview'}</span>
        </button>
      </div>

      <div className="kpi-strip">
        <div className="kpi-tile">
          <div className="kpi-label">Entitas Dipseudonimkan</div>
          <div className="kpi-val tnum">{privacyPreview?.summary.entities_pseudonymized ?? 0}</div>
        </div>
        <div className="kpi-tile">
          <div className="kpi-label">Parameter Numerik Disubstitusi</div>
          <div className="kpi-val tnum">{privacyPreview?.summary.numeric_parameters_substituted ?? 0}</div>
        </div>
        <div className="kpi-tile">
          <div className="kpi-label">Prosa Deklaratif &amp; Trace Bundle</div>
          <div className="kpi-val" style={{ fontSize: '0.95rem', color: 'var(--md-success)' }}>
            [REDACTED_PROSE] · Lokal
          </div>
        </div>
        <div className="kpi-tile">
          <div className="kpi-label">Kebocoran Identitas Approver</div>
          <div
            className="kpi-val"
            style={{ fontSize: '0.95rem', color: approverLeaked ? 'var(--md-error)' : 'var(--md-success)' }}
          >
            {approverLeaked ? 'TERDETEKSI' : '0 Kebocoran di Wire'}
          </div>
        </div>
      </div>

      {/* Interactive Wire Leak Scanner */}
      <div className="surface-card">
        <h2 className="section-title" style={{ marginBlockEnd: '0.25rem' }}>
          Audit Wire-Tap Interaktif (Egress Leak Scanner)
        </h2>
        <p className="section-desc" style={{ marginBlockEnd: '0.75rem' }}>
          Masukkan angka parameter, nama entitas, atau identitas approver untuk memverifikasi keberadaannya di
          PSIR lokal melawan ketiadaannya pada payload outbound LLM.
        </p>

        <div className="row-gap" style={{ alignItems: 'flex-end' }}>
          <div style={{ flex: '1 1 16rem' }}>
            <label htmlFor="wire-probe-input" className="field-label">
              Kata / Angka Rahasia yang Diaudit
            </label>
            <input
              id="wire-probe-input"
              type="text"
              className="input mono"
              value={probeTerm}
              onChange={(e) => setProbeTerm(e.target.value)}
              placeholder="Ketik angka atau nama entitas dari PSIR Anda…"
            />
          </div>
          {probeTrimmed.length > 0 && (
            <div className="row-gap" role="status" aria-live="polite">
              <span className={`chip ${probeHitRaw ? 'chip-primary' : 'chip-neutral'}`}>
                <Search size={12} aria-hidden="true" /> Lokal PSIR: {probeHitRaw ? 'ADA' : 'Tidak ada'}
              </span>
              <span className={`chip ${probeHitAnon ? 'chip-error' : 'chip-success'}`}>
                {probeHitAnon ? <ShieldAlert size={12} aria-hidden="true" /> : <CheckCircle2 size={12} aria-hidden="true" />}
                Outbound Wire: {probeHitAnon ? 'BOCOR!' : '0 Temuan (Aman)'}
              </span>
            </div>
          )}
        </div>
      </div>

      {/* Side-by-side comparison */}
      <div className="grid-2-eq">
        <div className="surface-card">
          <div className="row-between" style={{ marginBlockEnd: '0.75rem' }}>
            <div>
              <h3 className="section-title" style={{ fontSize: '0.95rem' }}>
                PSIR Lokal (Data Asli Perusahaan)
              </h3>
              <p className="section-desc" style={{ marginBlockEnd: 0 }}>
                Dipakai oleh Z3 Formal Verifier, HiGHS Solver, dan Solution Verifier di host lokal.
              </p>
            </div>
            <span className="chip chip-warning">
              <Lock size={12} aria-hidden="true" /> Rahasia Lokal
            </span>
          </div>
          <pre className="code-pane scroller">{rawJson}</pre>
        </div>

        <div className="surface-card">
          <div className="row-between" style={{ marginBlockEnd: '0.75rem' }}>
            <div>
              <h3 className="section-title" style={{ fontSize: '0.95rem' }}>
                Payload Outbound ke Cloud LLM
              </h3>
              <p className="section-desc" style={{ marginBlockEnd: 0 }}>
                Seluruh entitas diganti <span className="mono">ENT_###</span>, angka diganti placeholder unik,
                dan narasi bebas diredaksi penuh.
              </p>
            </div>
            <span className="chip chip-success">
              <CheckCircle2 size={12} aria-hidden="true" /> Zero-Data-Exposure
            </span>
          </div>
          <pre className="code-pane scroller">
            {anonJson || 'Klik "Muat Ulang Preview" untuk mengambil payload anonim dari /api/v1/privacy/preview.'}
          </pre>
        </div>
      </div>
    </section>
  );
}
