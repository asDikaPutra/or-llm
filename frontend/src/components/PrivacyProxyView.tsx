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
            <h1>Perlindungan Data Rahasia</h1>
            <p className="page-subtitle">
              Lihat bagaimana nama produk, angka bisnis, dan catatan pribadi Anda disamarkan otomatis sebelum
              diproses oleh layanan AI.
            </p>
          </div>
        </div>
        <div className="empty-state-box">
          <Lock size={28} color="var(--md-primary)" aria-hidden="true" />
          <h2 className="section-title">Belum Ada Data untuk Diperiksa</h2>
          <p>
            Mulai cerita di tab <strong>Chat Optimasi</strong> terlebih dahulu agar Anda bisa membandingkan data
            asli dengan versi yang sudah disamarkan di sini.
          </p>
          <button type="button" className="btn btn-primary btn-sm" onClick={onOpenWorkbench}>
            Buka Chat Optimasi
          </button>
        </div>
      </section>
    );
  }

  return (
    <section id="panel-privacy" className="stack-md">
      <div className="page-header" style={{ marginBlockEnd: '0.5rem' }}>
        <div>
          <h1>Perlindungan Data Rahasia</h1>
          <p className="page-subtitle">
            Nama produk, angka bisnis, serta identitas penyetuju disamarkan secara otomatis sebelum dikirim ke AI.
            Teks asli dan catatan persetujuan Anda tetap aman di server lokal.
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
          <span>{loading ? 'Memproses…' : 'Segarkan Tampilan'}</span>
        </button>
      </div>

      <div className="kpi-strip">
        <div className="kpi-tile">
          <div className="kpi-label">Nama / Produk Disamarkan</div>
          <div className="kpi-val tnum">{privacyPreview?.summary.entities_pseudonymized ?? 0}</div>
        </div>
        <div className="kpi-tile">
          <div className="kpi-label">Angka Bisnis Disembunyikan</div>
          <div className="kpi-val tnum">{privacyPreview?.summary.numeric_parameters_substituted ?? 0}</div>
        </div>
        <div className="kpi-tile">
          <div className="kpi-label">Catatan &amp; Teks Asli</div>
          <div className="kpi-val" style={{ fontSize: '0.95rem', color: 'var(--md-success)' }}>
            Disembunyikan · Tetap Lokal
          </div>
        </div>
        <div className="kpi-tile">
          <div className="kpi-label">Keamanan Nama Penyetuju</div>
          <div
            className="kpi-val"
            style={{ fontSize: '0.95rem', color: approverLeaked ? 'var(--md-error)' : 'var(--md-success)' }}
          >
            {approverLeaked ? 'Perlu Dicek' : 'Aman (Tidak Terkirim)'}
          </div>
        </div>
      </div>

      {/* Interactive Privacy Check */}
      <div className="surface-card">
        <h2 className="section-title" style={{ marginBlockEnd: '0.25rem' }}>
          Cek Keamanan Data Keluar
        </h2>
        <p className="section-desc" style={{ marginBlockEnd: '0.75rem' }}>
          Ketik angka, nama produk, atau nama Anda untuk memastikan informasi tersebut ada di data lokal tetapi
          tidak ikut terkirim ke layanan AI.
        </p>

        <div className="row-gap" style={{ alignItems: 'flex-end' }}>
          <div style={{ flex: '1 1 16rem' }}>
            <label htmlFor="wire-probe-input" className="field-label">
              Kata atau Angka yang Ingin Dicek
            </label>
            <input
              id="wire-probe-input"
              type="text"
              className="input mono"
              value={probeTerm}
              onChange={(e) => setProbeTerm(e.target.value)}
              placeholder="Contoh: 40000 atau nama produk Anda…"
            />
          </div>
          {probeTrimmed.length > 0 && (
            <div className="row-gap" role="status" aria-live="polite">
              <span className={`chip ${probeHitRaw ? 'chip-primary' : 'chip-neutral'}`}>
                <Search size={12} aria-hidden="true" /> Di Data Lokal: {probeHitRaw ? 'Ada' : 'Tidak ada'}
              </span>
              <span className={`chip ${probeHitAnon ? 'chip-error' : 'chip-success'}`}>
                {probeHitAnon ? <ShieldAlert size={12} aria-hidden="true" /> : <CheckCircle2 size={12} aria-hidden="true" />}
                Terkirim ke AI: {probeHitAnon ? 'Terdeteksi!' : 'Tidak Terkirim (Aman)'}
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
                Data Asli (Disimpan Lokal)
              </h3>
              <p className="section-desc" style={{ marginBlockEnd: 0 }}>
                Hanya digunakan oleh mesin hitung lokal untuk mendapatkan hasil optimal yang akurat.
              </p>
            </div>
            <span className="chip chip-warning">
              <Lock size={12} aria-hidden="true" /> Khusus Lokal
            </span>
          </div>
          <pre className="code-pane scroller">{rawJson}</pre>
        </div>

        <div className="surface-card">
          <div className="row-between" style={{ marginBlockEnd: '0.75rem' }}>
            <div>
              <h3 className="section-title" style={{ fontSize: '0.95rem' }}>
                Data Tersamar (Yang Dilihat AI)
              </h3>
              <p className="section-desc" style={{ marginBlockEnd: 0 }}>
                Semua nama asli diganti kode samaran, angka diganti kode sementara, dan kalimat rahasia dihapus.
              </p>
            </div>
            <span className="chip chip-success">
              <CheckCircle2 size={12} aria-hidden="true" /> Data Terlindungi
            </span>
          </div>
          <pre className="code-pane scroller">
            {anonJson || 'Klik "Segarkan Tampilan" untuk melihat data yang sudah disamarkan.'}
          </pre>
        </div>
      </div>
    </section>
  );
}
