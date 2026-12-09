import { useState } from 'react';
import {
  CheckCircle2,
  Download,
  Gauge,
  RotateCcw,
  ShieldCheck,
  Sliders,
  Zap,
} from 'lucide-react';
import type { ChatMessage, WhatIfResponse } from '../types/mmve';
import { apiWhatIf, type ApiClientConfig } from '../services/apiClient';

type SolveResultPayload = NonNullable<ChatMessage['solveResult']>;

interface SolutionProofCardProps {
  solveResult: SolveResultPayload;
  apiConfig: ApiClientConfig;
  onDownloadCertificate: () => void;
}

function fmtNum(val: number): string {
  if (Math.abs(val - Math.round(val)) < 1e-6) {
    return Math.round(val).toLocaleString('id-ID');
  }
  return val.toLocaleString('id-ID', { maximumFractionDigits: 2 });
}

export function SolutionProofCard({
  solveResult,
  apiConfig,
  onDownloadCertificate,
}: SolutionProofCardProps) {
  const proof = solveResult.proofSummary;
  const editableParams = proof?.formulation.editable_parameters ?? [];

  const [overrideInputs, setOverrideInputs] = useState<Record<string, string>>(() => {
    const init: Record<string, string> = {};
    for (const p of editableParams) {
      init[p.pointer] = String(p.value);
    }
    return init;
  });
  const [whatIfResult, setWhatIfResult] = useState<WhatIfResponse | null>(null);
  const [whatIfLoading, setWhatIfLoading] = useState(false);
  const [whatIfError, setWhatIfError] = useState<string | null>(null);

  const activeProof = whatIfResult?.proof_summary ?? proof;
  const activeObjective = whatIfResult ? whatIfResult.objective_value : solveResult.objectiveValue;
  const activePrimal = whatIfResult ? whatIfResult.primal_values : solveResult.primalValues;
  const activeStatus = whatIfResult ? whatIfResult.solver_status : solveResult.solverStatus;

  const objectiveDelta =
    whatIfResult &&
    whatIfResult.objective_value !== null &&
    solveResult.objectiveValue !== null
      ? whatIfResult.objective_value - solveResult.objectiveValue
      : null;

  const objectiveDeltaPct =
    objectiveDelta !== null && solveResult.objectiveValue && Math.abs(solveResult.objectiveValue) > 1e-9
      ? (objectiveDelta / Math.abs(solveResult.objectiveValue)) * 100
      : null;

  const hasChanges = editableParams.some((p) => {
    const raw = (overrideInputs[p.pointer] ?? '').trim();
    if (!raw) return false;
    const parsed = Number(raw.replace(',', '.'));
    return !Number.isNaN(parsed) && Math.abs(parsed - p.value) > 1e-9;
  });

  const handleRunWhatIf = async () => {
    if (!solveResult.basePsir) return;
    setWhatIfError(null);
    const overrides: Record<string, number> = {};
    for (const p of editableParams) {
      const raw = (overrideInputs[p.pointer] ?? '').trim().replace(',', '.');
      const parsed = Number(raw);
      if (Number.isNaN(parsed)) {
        setWhatIfError(`Nilai tidak valid untuk ${p.label}.`);
        return;
      }
      if (Math.abs(parsed - p.value) > 1e-9) {
        overrides[p.pointer] = parsed;
      }
    }
    if (Object.keys(overrides).length === 0) {
      setWhatIfResult(null);
      return;
    }

    setWhatIfLoading(true);
    try {
      const res = await apiWhatIf(apiConfig, {
        base_psir: solveResult.basePsir,
        data_overrides: overrides,
      });
      setWhatIfResult(res);
    } catch (err) {
      setWhatIfError(err instanceof Error ? err.message : String(err));
    } finally {
      setWhatIfLoading(false);
    }
  };

  const handleResetWhatIf = () => {
    const reset: Record<string, string> = {};
    for (const p of editableParams) reset[p.pointer] = String(p.value);
    setOverrideInputs(reset);
    setWhatIfResult(null);
    setWhatIfError(null);
  };

  const isDirectCompile = proof?.compile_mode === 'direct_deterministic';

  return (
    <div className="chat-artifact-box stack-md" style={{ gap: '0.85rem' }}>
      {/* Top Status & Performance Strip */}
      <div className="row-between">
        <div className="row-gap" style={{ gap: '0.4rem' }}>
          <span className={`chip ${activeStatus === 'OPTIMAL' ? 'chip-success' : 'chip-warning'}`}>
            HiGHS: {activeStatus}
          </span>
          <span className="chip chip-success">
            <ShieldCheck size={12} aria-hidden="true" /> Z3 Formal: {solveResult.generationStatus}
          </span>
          {isDirectCompile && (
            <span className="chip chip-primary">
              <Zap size={12} aria-hidden="true" /> Direct Compiler · 0 token LLM
            </span>
          )}
          <span className="chip chip-neutral mono">
            {(whatIfResult ? whatIfResult.elapsed_ms : proof?.total_ms ?? solveResult.solveTimeMs).toFixed(1)} ms
          </span>
        </div>

        <button type="button" className="btn btn-tonal btn-sm" onClick={onDownloadCertificate}>
          <Download size={13} aria-hidden="true" />
          <span>Sertifikat JSON</span>
        </button>
      </div>

      {/* Hero Objective Value + Optimal Decision Pills */}
      <div className="proof-hero-row">
        <div>
          <div style={{ fontSize: '0.75rem', color: 'var(--md-on-surface-muted)' }}>
            {whatIfResult ? 'Nilai Objektif Simulasi What-If' : 'Nilai Objektif Optimal Terbukti'}
          </div>
          <div className="row-gap" style={{ gap: '0.5rem', alignItems: 'baseline' }}>
            <span
              className="mono tnum"
              style={{ fontSize: '1.45rem', fontWeight: 700, fontFamily: 'var(--font-display)' }}
            >
              {activeObjective !== null ? fmtNum(activeObjective) : '— (Infeasible)'}
            </span>
            {objectiveDelta !== null && (
              <span
                className={`chip mono ${
                  objectiveDelta > 0
                    ? 'chip-success'
                    : objectiveDelta < 0
                      ? 'chip-error'
                      : 'chip-neutral'
                }`}
              >
                {objectiveDelta > 0 ? '+' : ''}
                {fmtNum(objectiveDelta)}
                {objectiveDeltaPct !== null
                  ? ` (${objectiveDeltaPct > 0 ? '+' : ''}${objectiveDeltaPct.toFixed(1)}%)`
                  : ''}
              </span>
            )}
          </div>
        </div>

        <div className="decision-pill-grid">
          {Object.entries(activePrimal).map(([k, v]) => {
            const baseVal = solveResult.primalValues[k];
            const delta = whatIfResult && baseVal !== undefined ? v - baseVal : null;
            return (
              <div key={k} className="decision-pill">
                <span className="mono" style={{ fontSize: '0.74rem', color: 'var(--md-on-surface-muted)' }}>
                  {k}
                </span>
                <strong className="mono tnum" style={{ fontSize: '0.95rem' }}>
                  {fmtNum(Number(v))}
                </strong>
                {delta !== null && Math.abs(delta) > 1e-6 && (
                  <span
                    className="mono"
                    style={{
                      fontSize: '0.7rem',
                      color: delta > 0 ? 'var(--md-success-ink)' : 'var(--md-error-ink)',
                    }}
                  >
                    ({delta > 0 ? '+' : ''}
                    {fmtNum(delta)})
                  </span>
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* 3-Layer Human-Readable Proof Strip */}
      {activeProof && activeProof.proof_layers.length > 0 && (
        <div className="proof-layers-grid" aria-label="Ringkasan bukti verifikasi 3 lapis">
          {activeProof.proof_layers.map((layer) => (
            <div key={layer.layer} className="proof-layer-tile">
              <div className="row-between" style={{ gap: '0.35rem' }}>
                <strong style={{ fontSize: '0.78rem' }}>{layer.title}</strong>
                <span className="chip chip-success" style={{ fontSize: '0.68rem', paddingBlock: 1, paddingInline: 6 }}>
                  <CheckCircle2 size={11} aria-hidden="true" /> {layer.layer}
                </span>
              </div>
              <p style={{ margin: 0, fontSize: '0.74rem', color: 'var(--md-on-surface-variant)', lineHeight: 1.45 }}>
                {layer.detail}
              </p>
            </div>
          ))}
        </div>
      )}

      {/* Constraint Utilization, Substitution & Slack Audit Table */}
      {activeProof && activeProof.constraint_audit.length > 0 && (
        <div className="stack-sm" style={{ gap: '0.45rem' }}>
          <div className="row-between">
            <strong style={{ fontSize: '0.82rem', display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              <Gauge size={14} aria-hidden="true" />
              Audit Substitusi Kendala &amp; Bottleneck (Pelanggaran Maks:{' '}
              <span className="mono">{activeProof.max_violation.toFixed(6)}</span>)
            </strong>
          </div>
          <div
            className="table-wrap scroller"
            tabIndex={0}
            role="region"
            aria-label="Tabel audit substitusi kendala dan slack"
          >
            <table className="data-table">
              <thead>
                <tr>
                  <th>Kendala</th>
                  <th>Uji Substitusi Solusi</th>
                  <th>Pemakaian / Sisa</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {activeProof.constraint_audit.map((row) => (
                  <tr key={row.id}>
                    <td>
                      <div style={{ fontWeight: 600, fontSize: '0.8rem' }}>{row.statement}</div>
                      <div className="mono" style={{ fontSize: '0.72rem', color: 'var(--md-on-surface-muted)' }}>
                        {row.equation}
                      </div>
                    </td>
                    <td className="mono" style={{ fontSize: '0.75rem' }}>
                      {row.substituted} {row.relation_symbol} {fmtNum(row.rhs_value)}
                    </td>
                    <td style={{ minInlineSize: '8.5rem' }}>
                      {row.utilization_pct !== null ? (
                        <div className="stack-sm" style={{ gap: 3 }}>
                          <progress
                            className={`util-progress ${row.is_binding ? 'binding' : ''}`}
                            max={100}
                            value={row.utilization_pct}
                            aria-label={`Pemakaian ${row.id} ${row.utilization_pct}%`}
                          />
                          <span className="mono" style={{ fontSize: '0.72rem', color: 'var(--md-on-surface-muted)' }}>
                            {row.utilization_pct}% · sisa {fmtNum(row.slack)}
                          </span>
                        </div>
                      ) : (
                        <span className="mono" style={{ fontSize: '0.74rem', color: 'var(--md-on-surface-muted)' }}>
                          sisa {fmtNum(row.slack)}
                        </span>
                      )}
                    </td>
                    <td>
                      <div className="row-gap" style={{ gap: 4 }}>
                        {row.is_binding ? (
                          <span className="chip chip-warning">Penuh (Binding)</span>
                        ) : (
                          <span className="chip chip-neutral">Longgar</span>
                        )}
                        <span className={`chip ${row.passed ? 'chip-success' : 'chip-error'}`}>
                          {row.passed ? '✓ Valid' : `Selisih ${row.violation}`}
                        </span>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Instant What-If Sensitivity Simulator (< 50 ms, 0 LLM Tokens!) */}
      {solveResult.basePsir && editableParams.length > 0 && (
        <details className="mwg-details whatif-panel" open>
          <summary>
            <Sliders size={13} aria-hidden="true" style={{ marginInlineEnd: 4 }} />
            Simulasi What-If Instan (Ubah Angka → Hitung Ulang HiGHS + Z3 dalam &lt; 100 ms, 0 Token LLM)
          </summary>
          <div className="mwg-details-body stack-sm" style={{ marginBlockStart: '0.5rem' }}>
            <div className="whatif-grid">
              {editableParams.map((p) => (
                <div key={p.pointer} className="whatif-field">
                  <label htmlFor={`whatif-${p.pointer}`} className="field-label" style={{ marginBlockEnd: 3, fontSize: '0.74rem' }}>
                    {p.label}
                  </label>
                  <input
                    id={`whatif-${p.pointer}`}
                    type="number"
                    step="any"
                    className="input mono"
                    style={{ paddingBlock: '0.35rem', paddingInline: '0.55rem', fontSize: '0.8rem' }}
                    value={overrideInputs[p.pointer] ?? String(p.value)}
                    onChange={(e) =>
                      setOverrideInputs((prev) => ({ ...prev, [p.pointer]: e.target.value }))
                    }
                    disabled={whatIfLoading}
                  />
                </div>
              ))}
            </div>

            {whatIfError && (
              <div className="alert-banner error" role="alert" style={{ marginBlockEnd: 0, paddingBlock: '0.45rem', fontSize: '0.78rem' }}>
                <span>{whatIfError}</span>
              </div>
            )}

            <div className="row-between">
              <span style={{ fontSize: '0.74rem', color: 'var(--md-on-surface-muted)' }}>
                {whatIfResult
                  ? `Simulasi selesai dalam ${whatIfResult.elapsed_ms.toFixed(1)} ms (0 token LLM · Z3 + HiGHS terverifikasi).`
                  : 'Ubah angka kapasitas, profit, atau biaya di atas untuk menguji sensitivitas secara instan.'}
              </span>
              <div className="row-gap" style={{ gap: '0.45rem' }}>
                {whatIfResult && (
                  <button
                    type="button"
                    className="btn btn-outlined btn-sm"
                    onClick={handleResetWhatIf}
                    disabled={whatIfLoading}
                  >
                    <RotateCcw size={12} aria-hidden="true" />
                    <span>Reset Baseline</span>
                  </button>
                )}
                <button
                  id="run-whatif-btn"
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => void handleRunWhatIf()}
                  disabled={whatIfLoading || !hasChanges}
                >
                  <Zap size={13} aria-hidden="true" />
                  <span>{whatIfLoading ? 'Menghitung…' : 'Simulasi Instan (0 Token)'}</span>
                </button>
              </div>
            </div>
          </div>
        </details>
      )}
    </div>
  );
}
