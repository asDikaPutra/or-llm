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
            <h1>PSVE Traceability &amp; Clarification Studio</h1>
            <p className="page-subtitle">
              Inspeksi bi-directional grounding antara teks sumber terkunci, 6 status disposisi data, 10 modul{' '}
              <span className="mono">PSV-01..PSV-10</span>, diagnostik MUS Z3, dan back-translation deterministik{' '}
              <span className="mono">PSV-09</span>.
            </p>
          </div>
        </div>
        <div className="empty-state-box">
          <FileSearch size={28} color="var(--md-primary)" aria-hidden="true" />
          <h2 className="section-title">Belum Ada Laporan PSVE Aktif</h2>
          <p>
            Jalankan ekstraksi kebutuhan pada <strong>Prompt Studio</strong> di tab Workbench terlebih dahulu untuk
            menginspeksi keterlacakan span, disposisi angka, bukti derivasi, MUS Z3, dan kartu penjelasan PSV-09.
          </p>
          <button type="button" className="btn btn-primary btn-sm" onClick={onOpenWorkbench}>
            Buka Prompt Studio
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
          <h1>PSVE Traceability &amp; Clarification Studio</h1>
          <p className="page-subtitle">
            Inspeksi bi-directional grounding antara teks sumber terkunci, 6 status disposisi data, 10 modul{' '}
            <span className="mono">PSV-01..PSV-10</span>, diagnostik MUS Z3, dan back-translation deterministik{' '}
            <span className="mono">PSV-09</span>.
          </p>
        </div>
        <span className={`chip ${statusChipClass(report.gate.specification_validation)}`}>
          Spec: {report.gate.specification_validation} · Gate: {report.gate.gate_action}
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
              Requirement &amp; Objective Trace Links
            </h3>
            <div
              className="table-wrap scroller"
              tabIndex={0}
              role="region"
              aria-label="Tabel keterlacakan aturan dan objektif"
            >
              <table className="data-table">
                <thead>
                  <tr>
                    <th>ID Aturan</th>
                    <th>Epistemic Origin</th>
                    <th>Spans</th>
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
                        <td className="mono">
                          <strong>{lk.requirement_id}</strong>{' '}
                          {isMus && <span className="chip chip-error">MUS</span>}
                        </td>
                        <td>
                          <span className="chip chip-neutral">{lk.epistemic_origin}</span>
                        </td>
                        <td className="mono" style={{ fontSize: '0.76rem' }}>
                          {lk.source_span_ids.join(', ')}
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
                    <td className="mono">
                      <strong>{traceBundle.objective_link.objective_id}</strong>
                    </td>
                    <td>
                      <span className="chip chip-primary">{traceBundle.objective_link.epistemic_origin}</span>
                    </td>
                    <td className="mono" style={{ fontSize: '0.76rem' }}>
                      {traceBundle.objective_link.source_span_ids.join(', ')}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>

        {/* Right: Tabbed Inspector */}
        <div className="surface-card">
          <div className="subtabs" role="tablist" aria-label="Inspector PSVE">
            <button
              type="button"
              role="tab"
              aria-selected={subTab === 'dispositions'}
              className={`subtab ${subTab === 'dispositions' ? 'active' : ''}`}
              onClick={() => setSubTab('dispositions')}
            >
              Disposisi &amp; Derivasi ({traceBundle.dispositions.length})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={subTab === 'rules'}
              className={`subtab ${subTab === 'rules' ? 'active' : ''}`}
              onClick={() => setSubTab('rules')}
            >
              PSV-01..10
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={subTab === 'mus'}
              className={`subtab ${subTab === 'mus' ? 'active' : ''}`}
              onClick={() => setSubTab('mus')}
            >
              Diagnostik &amp; MUS
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={subTab === 'explanation'}
              className={`subtab ${subTab === 'explanation' ? 'active' : ''}`}
              onClick={() => setSubTab('explanation')}
            >
              Kartu PSV-09
            </button>
          </div>

          {subTab === 'dispositions' && (
            <div className="stack-md">
              <div
                className="table-wrap scroller"
                tabIndex={0}
                role="region"
                aria-label="Tabel disposisi data dan entitas"
              >
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Teks Mentah</th>
                      <th>Status</th>
                      <th>Target Pointer / Catatan</th>
                    </tr>
                  </thead>
                  <tbody>
                    {traceBundle.dispositions.map((d) => (
                      <tr
                        key={d.item_id}
                        className={`clickable ${selectedSpanId === d.span_id ? 'selected' : ''}`}
                        onClick={() => setSelectedSpanId(d.span_id)}
                      >
                        <td className="mono">
                          <strong>{d.raw_text}</strong>
                          <div style={{ fontSize: '0.7rem', color: 'var(--md-on-surface-muted)' }}>{d.span_id}</div>
                        </td>
                        <td>
                          <span className={`chip ${statusChipClass(d.status)}`}>{d.status}</span>
                        </td>
                        <td style={{ fontSize: '0.8rem' }}>
                          {d.target_pointers && d.target_pointers.length > 0 ? (
                            <div className="mono">{d.target_pointers.join(', ')}</div>
                          ) : null}
                          {d.justification && (
                            <div style={{ color: 'var(--md-on-surface-variant)' }}>{d.justification}</div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {traceBundle.derivations.length > 0 && (
                <div className="tonal-panel stack-sm">
                  <strong style={{ fontSize: '0.825rem' }}>DerivationProof Eksak (PSV-03 / PSV-05)</strong>
                  {traceBundle.derivations.map((drv) => (
                    <div key={drv.derivation_id} className="row-between" style={{ fontSize: '0.8rem' }}>
                      <span className="mono">
                        <strong>{drv.derivation_id}</strong>: {drv.raw_values.join(', ')} {drv.raw_unit ?? ''} ×{' '}
                        {drv.exact_factor ?? '1'} = <strong>{drv.target_value} {drv.target_unit ?? ''}</strong>
                      </span>
                      <span className="chip chip-success mono">{drv.target_pointer}</span>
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
              aria-label="Tabel hasil 10 modul PSV-01 sampai PSV-10"
            >
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Rule</th>
                    <th>Modul</th>
                    <th>Severity</th>
                    <th>Status</th>
                    <th>Waktu</th>
                  </tr>
                </thead>
                <tbody>
                  {report.rules.map((r) => (
                    <tr key={r.rule_id}>
                      <td className="mono">
                        <strong>{r.rule_id}</strong>
                      </td>
                      <td>{r.module}</td>
                      <td>
                        <span className="chip chip-neutral">{r.severity}</span>
                      </td>
                      <td>
                        <span className={`chip ${statusChipClass(r.status)}`}>{r.status}</span>
                      </td>
                      <td className="mono tnum">{r.elapsed_ms.toFixed(1)} ms</td>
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
                  <span className="gate-dim-label">Feasibility</span>
                  <span className={`chip ${statusChipClass(report.diagnostics.feasibility)}`}>
                    {report.diagnostics.feasibility}
                  </span>
                </div>
                <div className="gate-dim">
                  <span className="gate-dim-label">Boundedness</span>
                  <span className={`chip ${statusChipClass(report.diagnostics.boundedness)}`}>
                    {report.diagnostics.boundedness}
                  </span>
                </div>
                <div className="gate-dim">
                  <span className="gate-dim-label">Cardinality</span>
                  <span className="chip chip-neutral">{report.diagnostics.cardinality_hint}</span>
                </div>
              </div>

              {report.diagnostics.conflict_mus.length > 0 ? (
                <div className="alert-banner error" style={{ marginBlockEnd: 0 }}>
                  <ShieldAlert size={18} aria-hidden="true" style={{ flexShrink: 0, marginBlockStart: 2 }} />
                  <div>
                    <strong>Minimal Unsatisfiable Subset (MUS) Terverifikasi:</strong>{' '}
                    <span className="mono">{report.diagnostics.conflict_mus.join(' ∩ ')}</span>
                    <div style={{ marginBlockStart: '0.25rem', fontSize: '0.8rem' }}>
                      Minimality verified:{' '}
                      <strong className="mono">{String(report.diagnostics.mus_minimality_verified)}</strong>.
                      Sesuai desain PSVE, kontradiksi bisnis asli tidak menolak validitas spesifikasi —
                      pengguna cukup meninjau &amp; mengakui MUS ini sebelum meneruskan ke MMVE.
                    </div>
                  </div>
                </div>
              ) : (
                <div className="alert-banner success" style={{ marginBlockEnd: 0 }}>
                  <CheckCircle2 size={18} aria-hidden="true" style={{ flexShrink: 0, marginBlockStart: 2 }} />
                  <div>
                    Tidak ada konflik kendala (Z3 membuktikan himpunan solusi layak tidak kosong).
                  </div>
                </div>
              )}

              {report.unresolved_questions.length > 0 && (
                <div className="alert-banner warning" style={{ marginBlockEnd: 0 }}>
                  <AlertTriangle size={18} aria-hidden="true" style={{ flexShrink: 0, marginBlockStart: 2 }} />
                  <div>
                    <strong>Pertanyaan Klarifikasi Aktif (PSV-08):</strong>
                    <ul style={{ marginBlock: '0.375rem 0', marginInline: '1rem 0', padding: 0 }}>
                      {report.unresolved_questions.map((q, i) => (
                        <li key={i}>
                          <span className="mono">{String(q.id ?? `Q-${i + 1}`)}</span>: {String(q.question ?? '')}
                        </li>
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
                    Back-Translation Deterministik (0 LLM)
                  </span>
                  <span className="chip chip-neutral mono">
                    <FileCode2 size={12} aria-hidden="true" /> AST → Prose
                  </span>
                </div>
                <pre className="code-pane scroller">
                  {report.explanation?.rendered_spec_markdown || 'Ringkasan back-translation PSV-09 belum tersedia.'}
                </pre>
              </div>

              {(report.explanation?.concrete_examples?.length ?? 0) > 0 && (
                <div className="stack-sm">
                  <span className="field-label" style={{ marginBlockEnd: 0 }}>
                    Contoh Keputusan Konkret Sintesis Z3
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
                          {String(ex.kind ?? 'EXAMPLE')}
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
                    Lihat JSON PSIR 0.1.0 Mentah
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
