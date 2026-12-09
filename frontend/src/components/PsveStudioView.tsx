import { useMemo, useState } from 'react';
import { AlertTriangle, CheckCircle2, FileCode2, FileSearch, ShieldAlert } from 'lucide-react';
import type { PSVEReport, TraceBundle } from '../types/mmve';
import { SpanHighlighter } from './SpanHighlighter';

interface PsveStudioViewProps {
  psir: Record<string, unknown> | null;
  traceBundle: TraceBundle | null;
  report: PSVEReport | null;
  onOpenWorkbench: () => void;
}

type StudioSubTab = 'dispositions' | 'rules' | 'mus' | 'explanation';

function statusChipClass(status: string): string {
  if (
    status === 'PASSED' ||
    status === 'MAPPED' ||
    status === 'CONFIRMED' ||
    status === 'FEASIBLE' ||
    status === 'BOUNDED'
  ) {
    return 'chip-success';
  }
  if (status === 'DERIVED') return 'chip-primary';
  if (status === 'FAILED' || status === 'INFEASIBLE' || status === 'UNSUPPORTED' || status === 'INVALIDATED') {
    return 'chip-error';
  }
  if (status === 'AMBIGUOUS' || status === 'INCONCLUSIVE' || status === 'PENDING' || status === 'UNBOUNDED') {
    return 'chip-warning';
  }
  return 'chip-neutral';
}

function humanStatusLabel(status: string): string {
  const map: Record<string, string> = {
    PASSED: 'Sesuai',
    MAPPED: 'Dipakai Hitung',
    DERIVED: 'Hasil Konversi',
    IRRELEVANT: 'Tidak Dipakai',
    AMBIGUOUS: 'Perlu Kejelasan',
    UNMAPPED: 'Belum Masuk',
    UNSUPPORTED: 'Di Luar Cakupan',
    CONFIRMED: 'Disetujui',
    FEASIBLE: 'Layak Dihitung',
    INFEASIBLE: 'Ada Bentrok Aturan',
    BOUNDED: 'Memiliki Batas',
    UNBOUNDED: 'Tak Terbatas',
    FAILED: 'Perlu Perbaikan',
    INCONCLUSIVE: 'Perlu Tinjauan',
    PENDING: 'Menunggu',
    INVALIDATED: 'Perlu Setuju Ulang',
    NOT_APPLICABLE: 'Tidak Berlaku',
  };
  return map[status] ?? status;
}

export function PsveStudioView({ psir, traceBundle, report, onOpenWorkbench }: PsveStudioViewProps) {
  const [subTab, setSubTab] = useState<StudioSubTab>('dispositions');
  const [selectedSpanId, setSelectedSpanId] = useState<string | null>(null);

  const conflictSpanIds = useMemo(() => {
    if (!traceBundle || !report || !report.diagnostics.conflict_mus.length) return [];
    const musSet = new Set(report.diagnostics.conflict_mus);
    const out: string[] = [];
    for (const lk of traceBundle.requirement_links) {
      if (musSet.has(lk.requirement_id)) {
        out.push(...lk.source_span_ids);
      }
    }
    return out;
  }, [traceBundle, report]);

  if (!traceBundle || !report) {
    return (
      <section id="panel-psve" className="stack-md">
        <div className="page-header" style={{ marginBlockEnd: '0.5rem' }}>
          <div>
            <h1>Cek Sumber Data &amp; Aturan</h1>
            <p className="page-subtitle">
              Cocokkan setiap angka, satuan, dan batasan yang dipakai dalam perhitungan dengan kalimat asli dari
              cerita Anda.
            </p>
          </div>
        </div>
        <div className="empty-state-box">
          <FileSearch size={28} color="var(--md-primary)" aria-hidden="true" />
          <h2 className="section-title">Belum Ada Data untuk Diperiksa</h2>
          <p>
            Mulai cerita di tab <strong>Chat Optimasi</strong> terlebih dahulu agar Anda bisa memeriksa asal setiap
            angka dan aturan di halaman ini.
          </p>
          <button type="button" className="btn btn-primary btn-sm" onClick={onOpenWorkbench}>
            Buka Chat Optimasi
          </button>
        </div>
      </section>
    );
  }

  const primarySource = traceBundle.sources[0];

  return (
    <section id="panel-psve" className="stack-md">
      <div className="page-header" style={{ marginBlockEnd: '0.5rem' }}>
        <div>
          <h1>Cek Sumber Data &amp; Aturan</h1>
          <p className="page-subtitle">
            Pastikan setiap angka, konversi satuan, dan aturan yang dihitung benar-benar berasal dari teks Anda.
          </p>
        </div>
        <span className={`chip ${statusChipClass(report.gate.specification_validation)}`}>
          Status: {humanStatusLabel(report.gate.specification_validation)}
        </span>
      </div>

      <div className="grid-2">
        {/* Left: Locked Source Corpus & Interactive Span Highlighter */}
        <div className="surface-card stack-md">
          {primarySource && (
            <SpanHighlighter
              text={primarySource.text}
              sourceSha256={primarySource.source_sha256}
              spans={traceBundle.spans}
              dispositions={traceBundle.dispositions}
              conflictSpanIds={conflictSpanIds}
              selectedSpanId={selectedSpanId}
              onSelectSpan={setSelectedSpanId}
            />
          )}

          <div className="divider" style={{ marginBlock: '0.375rem' }} />

          <div>
            <h3 className="section-title" style={{ fontSize: '0.9rem' }}>
              Daftar Aturan &amp; Target dari Teks Anda
            </h3>
            <div
              className="table-wrap scroller"
              tabIndex={0}
              role="region"
              aria-label="Tabel daftar aturan dan target"
            >
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Aturan / Target</th>
                    <th>Asal Informasi</th>
                    <th>Kutipan</th>
                  </tr>
                </thead>
                <tbody>
                  {traceBundle.requirement_links.map((lk) => {
                    const isMus = report.diagnostics.conflict_mus.includes(lk.requirement_id);
                    return (
                      <tr
                        key={lk.requirement_id}
                        className={`clickable ${lk.source_span_ids.includes(selectedSpanId ?? '') ? 'selected' : ''}`}
                        onClick={() => lk.source_span_ids[0] && setSelectedSpanId(lk.source_span_ids[0])}
                      >
                        <td>
                          <strong>{lk.requirement_id}</strong>{' '}
                          {isMus && <span className="chip chip-error">Bertabrakan</span>}
                        </td>
                        <td>
                          <span className="chip chip-neutral">{lk.epistemic_origin.replaceAll('_', ' ')}</span>
                        </td>
                        <td className="mono" style={{ fontSize: '0.76rem' }}>
                          {lk.source_span_ids.length} bagian teks
                        </td>
                      </tr>
                    );
                  })}
                  <tr
                    className={`clickable ${traceBundle.objective_link.source_span_ids.includes(selectedSpanId ?? '') ? 'selected' : ''}`}
                    onClick={() =>
                      traceBundle.objective_link.source_span_ids[0] &&
                      setSelectedSpanId(traceBundle.objective_link.source_span_ids[0])
                    }
                  >
                    <td>
                      <strong>Target Utama</strong>
                    </td>
                    <td>
                      <span className="chip chip-primary">
                        {traceBundle.objective_link.epistemic_origin.replaceAll('_', ' ')}
                      </span>
                    </td>
                    <td className="mono" style={{ fontSize: '0.76rem' }}>
                      {traceBundle.objective_link.source_span_ids.length} bagian teks
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>

        {/* Right: Tabbed Inspector */}
        <div className="surface-card">
          <div className="subtabs" role="tablist" aria-label="Pilihan detail pemeriksaan">
            <button
              type="button"
              role="tab"
              aria-selected={subTab === 'dispositions'}
              className={`subtab ${subTab === 'dispositions' ? 'active' : ''}`}
              onClick={() => setSubTab('dispositions')}
            >
              Daftar Angka ({traceBundle.dispositions.length})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={subTab === 'rules'}
              className={`subtab ${subTab === 'rules' ? 'active' : ''}`}
              onClick={() => setSubTab('rules')}
            >
              Hasil Cek ({report.rules.length})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={subTab === 'mus'}
              className={`subtab ${subTab === 'mus' ? 'active' : ''}`}
              onClick={() => setSubTab('mus')}
            >
              Cek Kelayakan
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={subTab === 'explanation'}
              className={`subtab ${subTab === 'explanation' ? 'active' : ''}`}
              onClick={() => setSubTab('explanation')}
            >
              Ringkasan Lengkap
            </button>
          </div>

          {subTab === 'dispositions' && (
            <div className="stack-md">
              <div
                className="table-wrap scroller"
                tabIndex={0}
                role="region"
                aria-label="Tabel daftar angka dari teks"
              >
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Teks / Angka Asli</th>
                      <th>Status</th>
                      <th>Keterangan Pemakaian</th>
                    </tr>
                  </thead>
                  <tbody>
                    {traceBundle.dispositions.map((d) => (
                      <tr
                        key={d.item_id}
                        className={`clickable ${selectedSpanId === d.span_id ? 'selected' : ''}`}
                        onClick={() => setSelectedSpanId(d.span_id)}
                      >
                        <td>
                          <strong>{d.raw_text}</strong>
                        </td>
                        <td>
                          <span className={`chip ${statusChipClass(d.status)}`}>{humanStatusLabel(d.status)}</span>
                        </td>
                        <td style={{ fontSize: '0.8rem' }}>
                          {d.justification ? (
                            <div style={{ color: 'var(--md-on-surface-variant)' }}>{d.justification}</div>
                          ) : d.target_pointers && d.target_pointers.length > 0 ? (
                            <div style={{ color: 'var(--md-on-surface-variant)' }}>
                              Dipakai pada data: {d.target_pointers.map((p) => p.replace('/data/', '').replaceAll('_', ' ')).join(', ')}
                            </div>
                          ) : null}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {traceBundle.derivations.length > 0 && (
                <div className="tonal-panel stack-sm">
                  <strong style={{ fontSize: '0.825rem' }}>Konversi Satuan Otomatis</strong>
                  {traceBundle.derivations.map((drv) => (
                    <div key={drv.derivation_id} className="row-between" style={{ fontSize: '0.8rem' }}>
                      <span className="mono">
                        {drv.raw_values.join(', ')} {drv.raw_unit ?? ''} × {drv.exact_factor ?? '1'} ={' '}
                        <strong>
                          {drv.target_value} {drv.target_unit ?? ''}
                        </strong>
                      </span>
                      <span className="chip chip-success">Terverifikasi</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {subTab === 'rules' && (
            <div
              className="table-wrap scroller"
              tabIndex={0}
              role="region"
              aria-label="Tabel hasil pemeriksaan otomatis"
            >
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Pemeriksaan</th>
                    <th>Status</th>
                    <th>Kecepatan</th>
                  </tr>
                </thead>
                <tbody>
                  {report.rules.map((r) => (
                    <tr key={r.rule_id}>
                      <td>{r.module}</td>
                      <td>
                        <span className={`chip ${statusChipClass(r.status)}`}>{humanStatusLabel(r.status)}</span>
                      </td>
                      <td className="mono tnum">{r.elapsed_ms.toFixed(0)} md</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {subTab === 'mus' && (
            <div className="stack-md">
              <div className="gate-3d-grid" style={{ marginBlockEnd: 0 }}>
                <div className="gate-dim">
                  <span className="gate-dim-label">Kelayakan Solusi</span>
                  <span className={`chip ${statusChipClass(report.diagnostics.feasibility)}`}>
                    {humanStatusLabel(report.diagnostics.feasibility)}
                  </span>
                </div>
                <div className="gate-dim">
                  <span className="gate-dim-label">Batas Target</span>
                  <span className={`chip ${statusChipClass(report.diagnostics.boundedness)}`}>
                    {humanStatusLabel(report.diagnostics.boundedness)}
                  </span>
                </div>
                <div className="gate-dim">
                  <span className="gate-dim-label">Jumlah Pilihan</span>
                  <span className="chip chip-neutral">
                    {report.diagnostics.cardinality_hint === 'MULTIPLE'
                      ? 'Banyak pilihan'
                      : report.diagnostics.cardinality_hint === 'SINGLETON'
                        ? 'Hanya 1 pilihan'
                        : report.diagnostics.cardinality_hint === 'EMPTY'
                          ? 'Tidak ada pilihan'
                          : report.diagnostics.cardinality_hint}
                  </span>
                </div>
              </div>

              {report.diagnostics.conflict_mus.length > 0 ? (
                <div className="alert-banner error" style={{ marginBlockEnd: 0 }}>
                  <ShieldAlert size={18} aria-hidden="true" style={{ flexShrink: 0, marginBlockStart: 2 }} />
                  <div>
                    <strong>Aturan yang Saling Bertabrakan:</strong>{' '}
                    <span>{report.diagnostics.conflict_mus.join(', ')}</span>
                    <div style={{ marginBlockStart: '0.25rem', fontSize: '0.8rem' }}>
                      Aturan-aturan di atas tidak bisa dipenuhi bersamaan. Anda dapat melonggarkan salah satunya di
                      halaman chat atau menyetujui kondisi ini jika memang sesuai keadaan di lapangan.
                    </div>
                  </div>
                </div>
              ) : (
                <div className="alert-banner success" style={{ marginBlockEnd: 0 }}>
                  <CheckCircle2 size={18} aria-hidden="true" style={{ flexShrink: 0, marginBlockStart: 2 }} />
                  <div>
                    Tidak ada bentrok aturan — tersedia solusi yang memenuhi seluruh batasan Anda.
                  </div>
                </div>
              )}

              {report.unresolved_questions.length > 0 && (
                <div className="alert-banner warning" style={{ marginBlockEnd: 0 }}>
                  <AlertTriangle size={18} aria-hidden="true" style={{ flexShrink: 0, marginBlockStart: 2 }} />
                  <div>
                    <strong>Pertanyaan yang Perlu Dijawab:</strong>
                    <ul style={{ marginBlock: '0.375rem 0', marginInline: '1rem 0', padding: 0 }}>
                      {report.unresolved_questions.map((q, i) => (
                        <li key={i}>{String(q.question ?? '')}</li>
                      ))}
                    </ul>
                  </div>
                </div>
              )}
            </div>
          )}

          {subTab === 'explanation' && (
            <div className="stack-md">
              <div>
                <div className="row-between" style={{ marginBlockEnd: '0.5rem' }}>
                  <span className="field-label" style={{ marginBlockEnd: 0 }}>
                    Ringkasan Aturan Otomatis
                  </span>
                  <span className="chip chip-neutral">
                    <FileCode2 size={12} aria-hidden="true" /> Dibuat Langsung dari Data
                  </span>
                </div>
                <pre className="code-pane scroller">
                  {report.explanation?.rendered_spec_markdown || 'Ringkasan belum tersedia.'}
                </pre>
              </div>

              {(report.explanation?.concrete_examples?.length ?? 0) > 0 && (
                <div className="stack-sm">
                  <span className="field-label" style={{ marginBlockEnd: 0 }}>
                    Contoh Keputusan yang Memenuhi Syarat
                  </span>
                  {(report.explanation?.concrete_examples ?? []).map((ex, i) => (
                    <div
                      key={i}
                      className="tonal-panel"
                      style={{ paddingBlock: '0.625rem', paddingInline: '0.875rem', fontSize: '0.8rem' }}
                    >
                      <div className="row-between" style={{ marginBlockEnd: '0.25rem' }}>
                        <span
                          className={`chip ${
                            String(ex.kind).includes('INFEASIBLE') || String(ex.kind).includes('CONFLICT')
                              ? 'chip-error'
                              : 'chip-success'
                          }`}
                        >
                          {String(ex.kind).includes('INFEASIBLE') || String(ex.kind).includes('CONFLICT')
                            ? 'Bentrok Aturan'
                            : 'Contoh Layak'}
                        </span>
                        {ex.objective ? <strong className="mono">{String(ex.objective)}</strong> : null}
                      </div>
                      <div className="mono" style={{ fontSize: '0.76rem' }}>
                        {JSON.stringify(ex.decision)}
                      </div>
                      {ex.note ? (
                        <div style={{ color: 'var(--md-on-surface-variant)', marginBlockStart: '0.25rem' }}>
                          {String(ex.note)}
                        </div>
                      ) : null}
                    </div>
                  ))}
                </div>
              )}

              {psir && (
                <details>
                  <summary style={{ cursor: 'pointer', fontSize: '0.8rem', fontWeight: 600, color: 'var(--md-primary)' }}>
                    Lihat Data Mentah (Untuk Keperluan Teknis)
                  </summary>
                  <pre className="code-pane scroller" style={{ marginBlockStart: '0.5rem' }}>
                    {JSON.stringify(psir, null, 2)}
                  </pre>
                </details>
              )}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
