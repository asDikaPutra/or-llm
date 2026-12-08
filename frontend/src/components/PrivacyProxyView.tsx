import { useMemo, useState } from 'react';
import { CheckCircle2, Lock, RefreshCw, Search, ShieldAlert } from 'lucide-react';
import type { PSVEConfirmedHandoff, PrivacyPreviewResponse } from '../types/mmve';

interface PrivacyProxyViewProps {
  psir: Record<string, unknown> | null;
  handoff: PSVEConfirmedHandoff | null;
  privacyPreview: PrivacyPreviewResponse | null;
  loading: boolean;
  onRefreshPreview: () => void;
}

export function PrivacyProxyView({
  psir,
  handoff,
  privacyPreview,
  loading,
  onRefreshPreview,
}: PrivacyProxyViewProps) {
  const [probeTerm, setProbeTerm] = useState('40000');

  const rawJson = useMemo(() => (psir ? JSON.stringify(psir, null, 2) : ''), [psir]);
  const anonJson = useMemo(
    () => (privacyPreview ? JSON.stringify(privacyPreview.anonymized_psir, null, 2) : ''),
    [privacyPreview],
  );

  const probeHitRaw = probeTerm.trim().length > 0 && rawJson.includes(probeTerm.trim());
  const probeHitAnon = probeTerm.trim().length > 0 && anonJson.includes(probeTerm.trim());

  const approverName = handoff?.confirmed_by || String((psir?.baseline as Record<string, unknown> | undefined)?.authority ?? '');
  const approverLeaked = Boolean(approverName && anonJson.includes(approverName));

  if (!psir) {
    return (
      <section id="panel-privacy" className="surface-card">
        <h2 className="section-title">Zero-Data-Exposure Privacy Proxy Preview</h2>
        <p className="section-desc">
          Pilih skenario atau jalankan ekstraksi di tab <strong>Workbench</strong> untuk melihat perbandingan
          sisi-demi-sisi PSIR asli lokal melawan payload anonim yang dikirim ke LLM eksternal.
        </p>
      </section>
    );
  }

  return (
    <section id="panel-privacy" className="stack-md">
      <div className="page-header" style={{ marginBottom: 8 }}>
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
          <RefreshCw size={15} />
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
          <div className="kpi-label">Prosa Deklaratif & Trace Bundle</div>
          <div className="kpi-val" style={{ fontSize: 15, color: 'var(--md-success)' }}>
            [REDACTED_PROSE] · Lokal
          </div>
        </div>
        <div className="kpi-tile">
          <div className="kpi-label">Kebocoran Identitas Approver</div>
          <div
            className="kpi-val"
            style={{ fontSize: 15, color: approverLeaked ? 'var(--md-error)' : 'var(--md-success)' }}
          >
            {approverLeaked ? 'TERDETEKSI' : '0 Kebocoran di Wire'}
          </div>
        </div>
      </div>

      {/* Interactive Wire Leak Scanner */}
      <div className="surface-card">
        <div className="row-between" style={{ marginBottom: 10 }}>
          <div>
            <h2 className="section-title" style={{ marginBottom: 2 }}>
              Audit Wire-Tap Interaktif (Egress Leak Scanner)
            </h2>
            <p className="section-desc" style={{ marginBottom: 0 }}>
              Uji kata rahasia apa pun (angka profit, nama SKU, nama approver, atau kutipan dokumen) untuk
              memverifikasi keberadaannya di PSIR lokal vs ketiadaannya di payload outbound LLM.
            </p>
          </div>
        </div>

        <div className="row-gap" style={{ marginTop: 12 }}>
          <div style={{ flex: '1 1 260px', position: 'relative' }}>
            <label htmlFor="wire-probe-input" className="field-label">
              Kata / Angka Rahasia yang Diaudit
            </label>
            <input
              id="wire-probe-input"
              className="input mono"
              value={probeTerm}
              onChange={(e) => setProbeTerm(e.target.value)}
              placeholder="Contoh: 40000, Produk_A, Rencana_Produksi, Ibu_Sari"
            />
          </div>
          <div className="row-gap" style={{ paddingTop: 22 }}>
            <span className={`chip ${probeHitRaw ? 'chip-primary' : 'chip-neutral'}`}>
              <Search size={12} /> Lokal PSIR: {probeHitRaw ? 'ADA' : 'Tidak ada'}
            </span>
            <span className={`chip ${probeHitAnon ? 'chip-error' : 'chip-success'}`}>
              {probeHitAnon ? <ShieldAlert size={12} /> : <CheckCircle2 size={12} />}
              Outbound Wire: {probeHitAnon ? 'BOCOR!' : '0 Temuan (Aman)'}
            </span>
          </div>
        </div>
      </div>

      {/* Side-by-side comparison */}
      <div className="grid-2-eq">
        <div className="surface-card">
          <div className="row-between" style={{ marginBottom: 12 }}>
            <div>
              <h3 className="section-title" style={{ fontSize: 15 }}>
                PSIR Lokal (Data Asli Perusahaan)
              </h3>
              <p className="section-desc" style={{ marginBottom: 0 }}>
                Dipakai oleh Z3 Formal Verifier, HiGHS Solver, dan Solution Verifier di host lokal.
              </p>
            </div>
            <span className="chip chip-warning">
              <Lock size={12} /> Rahasia Lokal
            </span>
          </div>
          <pre className="code-pane">{rawJson}</pre>
        </div>

        <div className="surface-card">
          <div className="row-between" style={{ marginBottom: 12 }}>
            <div>
              <h3 className="section-title" style={{ fontSize: 15 }}>
                Payload Outbound ke Cloud LLM
              </h3>
              <p className="section-desc" style={{ marginBottom: 0 }}>
                Seluruh entitas diganti <span className="mono">ENT_###</span>, angka diganti placeholder unik,
                dan narasi bebas diredaksi penuh.
              </p>
            </div>
            <span className="chip chip-success">
              <CheckCircle2 size={12} /> Zero-Data-Exposure
            </span>
          </div>
          <pre className="code-pane">{anonJson || 'Klik "Muat Ulang Preview" untuk menghasilkan payload anonim.'}</pre>
        </div>
      </div>
    </section>
  );
}
