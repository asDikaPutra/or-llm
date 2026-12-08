import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Download,
  FileSearch,
  Lock,
  Play,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Unlock,
} from 'lucide-react';
import type {
  ConnectionMode,
  GenerateAndSolveResponse,
  PSVEConfirmedHandoff,
  PSVEDraftExtractionResult,
  PSVEReport,
  TraceBundle,
} from '../types/mmve';
import { DEMO_SCENARIOS, type DemoScenarioPreset } from '../data/demoScenarios';
import { SpanHighlighter } from './SpanHighlighter';

interface WorkbenchViewProps {
  mode: ConnectionMode;
  activeStep: 1 | 2 | 3 | 4;
  onSelectStep: (step: 1 | 2 | 3 | 4) => void;
  selectedPresetId: DemoScenarioPreset['id'];
  onSelectPreset: (id: DemoScenarioPreset['id']) => void;
  requirementsText: string;
  onChangeRequirementsText: (txt: string) => void;
  provider: 'gemini' | 'openai' | 'anthropic' | 'ollama' | 'mock';
  onChangeProvider: (p: 'gemini' | 'openai' | 'anthropic' | 'ollama' | 'mock') => void;
  modelName: string;
  onChangeModelName: (m: string) => void;
  privacyEnabled: boolean;
  onTogglePrivacy: (v: boolean) => void;
  extraction: PSVEDraftExtractionResult | null;
  psir: Record<string, unknown> | null;
  traceBundle: TraceBundle | null;
  psveReport: PSVEReport | null;
  handoff: PSVEConfirmedHandoff | null;
  solveResponse: GenerateAndSolveResponse | null;
  busyStage: string | null;
  errorBanner: string | null;
  onRunExtraction: () => void;
  onConfirmSpecification: (payload: {
    confirmedBy: string;
    confirmedAssumptions: string[];
    resolvedQuestions: Array<{ id: string; answer: string }>;
    acknowledgedDiagnostics: Array<{ diagnostic_code: string; acknowledged_note: string }>;
  }) => void;
  onSimulateTamper: () => void;
  onRunGenerateAndSolve: () => void;
  onOpenPsveStudio: () => void;
  onOpenPrivacyTab: () => void;
}

function gateChipClass(val: string): string {
  if (val === 'PASSED' || val === 'CONFIRMED' || val === 'FEASIBLE' || val === 'BOUNDED' || val === 'ALLOW_TO_MMVE' || val === 'VERIFIED' || val === 'PASSED_FORMALLY_VERIFIED') {
    return 'chip-success';
  }
  if (val === 'FAILED' || val === 'INVALIDATED' || val === 'INFEASIBLE' || val === 'UNSUPPORTED' || val === 'BLOCK_UNSUPPORTED') {
    return 'chip-error';
  }
  if (val === 'PENDING' || val === 'INCONCLUSIVE' || val === 'UNBOUNDED' || val === 'CLARIFY_OR_CONFIRM' || val === 'ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM' || val === 'RECONFIRM_REQUIRED') {
    return 'chip-warning';
  }
  return 'chip-neutral';
}

export function WorkbenchView({
  mode,
  activeStep,
  onSelectStep,
  selectedPresetId,
  onSelectPreset,
  requirementsText,
  onChangeRequirementsText,
  provider,
  onChangeProvider,
  modelName,
  onChangeModelName,
  privacyEnabled,
  onTogglePrivacy,
  extraction,
  psir,
  traceBundle,
  psveReport,
  handoff,
  solveResponse,
  busyStage,
  errorBanner,
  onRunExtraction,
  onConfirmSpecification,
  onSimulateTamper,
  onRunGenerateAndSolve,
  onOpenPsveStudio,
  onOpenPrivacyTab,
}: WorkbenchViewProps) {
  const [selectedSpanId, setSelectedSpanId] = useState<string | null>(null);
  const [confirmedBy, setConfirmedBy] = useState('Ibu_Sari_VP_Operasi');
  const [checkedAssumptions, setCheckedAssumptions] = useState<Record<string, boolean>>({});
  const [questionAnswers, setQuestionAnswers] = useState<Record<string, string>>({});
  const [ackInfeasible, setAckInfeasible] = useState(false);
  const [ackNote, setAckNote] = useState('Konflik kendala (MUS) telah ditinjau dan diakui sebagai fakta permasalahan bisnis.');

  const handlePresetClick = (id: DemoScenarioPreset['id']) => {
    setSelectedSpanId(null);
    setCheckedAssumptions({});
    setQuestionAnswers({});
    setAckInfeasible(false);
    onSelectPreset(id);
  };

  const conflictSpanIds = useMemo(() => {
    if (!traceBundle || !psveReport || !psveReport.diagnostics.conflict_mus.length) return [];
    const musSet = new Set(psveReport.diagnostics.conflict_mus);
    return traceBundle.requirement_links
      .filter((lk) => musSet.has(lk.requirement_id))
      .flatMap((lk) => lk.source_span_ids);
  }, [traceBundle, psveReport]);

  const stepStates = useMemo(() => {
    const s1 = extraction ? 'done' : 'idle';
    let s2 = 'idle';
    if (psveReport) {
      if (psveReport.gate.user_confirmation === 'INVALIDATED' || psveReport.gate.specification_validation === 'FAILED' || psveReport.gate.specification_validation === 'UNSUPPORTED') {
        s2 = 'blocked';
      } else if (psveReport.gate.can_proceed_to_mmve) {
        s2 = 'done';
      } else {
        s2 = 'pending';
      }
    }
    const s3 = solveResponse?.generation.status === 'VERIFIED' ? 'done' : solveResponse ? 'blocked' : 'idle';
    const s4 = solveResponse?.solve && !solveResponse.solve.blocked_by_gate ? 'done' : 'idle';
    return { s1, s2, s3, s4 };
  }, [extraction, psveReport, solveResponse]);

  const handleConfirmSubmit = () => {
    if (!psveReport) return;
    const confirmedAssumptions = Object.entries(checkedAssumptions)
      .filter(([, checked]) => checked)
      .map(([id]) => id);
    const resolvedQuestions = psveReport.unresolved_questions.map((q) => {
      const id = String(q.id ?? '');
      return { id, answer: (questionAnswers[id] ?? '').trim() };
    });
    const acknowledgedDiagnostics: Array<{ diagnostic_code: string; acknowledged_note: string }> = [];
    if (psveReport.diagnostics.feasibility === 'INFEASIBLE' && ackInfeasible) {
      acknowledgedDiagnostics.push({
        diagnostic_code: 'INFEASIBLE',
        acknowledged_note: ackNote.trim() || 'Infeasibility MUS acknowledged.',
      });
    }
    if (traceBundle?.dispositions.some((d) => d.status === 'IRRELEVANT')) {
      acknowledgedDiagnostics.push({
        diagnostic_code: 'IRRELEVANT_ITEMS_REVIEWED',
        acknowledged_note: 'Angka kontekstual IRRELEVANT telah ditinjau.',
      });
    }
    onConfirmSpecification({
      confirmedBy: confirmedBy.trim() || 'operator',
      confirmedAssumptions,
      resolvedQuestions,
      acknowledgedDiagnostics,
    });
  };

  const handleDownloadCertificate = () => {
    const cert = {
      certificate_version: '1.0.0',
      generated_at: new Date().toISOString(),
      psve_handoff: handoff,
      mmve_generation: solveResponse?.generation,
      solver_and_verification: solveResponse?.solve,
    };
    const blob = new Blob([JSON.stringify(cert, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${String(psir?.problem_id ?? 'mmve')}_verification_certificate.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const primarySource = traceBundle?.sources[0] ?? null;
  const isLocked = Boolean(handoff && psveReport?.gate.can_proceed_to_mmve);

  return (
    <section id="panel-workbench" className="stack-md">
      <div className="page-header" style={{ marginBottom: 4 }}>
        <div>
          <h1>Guided Verification Workbench</h1>
          <p className="page-subtitle">
            Alur 4 tahap <em>fail-closed</em>: Bahasa Alami → Verifikasi Spesifikasi <strong>PSVE</strong> &amp;
            Kunci 3-Hash → Formulasi <strong>MIR</strong> + Bukti Formal <strong>MMVE (Z3)</strong> → Solusi{' '}
            <strong>HiGHS</strong> Terverifikasi Independen.
          </p>
        </div>
        <span className="chip chip-neutral">
          Mode: {mode === 'demo' ? 'Sandbox Offline (Real Fixtures)' : 'FastAPI Live /api/v1'}
        </span>
      </div>

      {/* 4-Step Horizontal Stepper */}
      <nav className="stepper" aria-label="Tahapan verifikasi 4 langkah">
        <button
          id="step-btn-1"
          type="button"
          className={`step-pill ${stepStates.s1}`}
          aria-current={activeStep === 1 ? 'step' : undefined}
          onClick={() => onSelectStep(1)}
        >
          <span className="step-num">1</span>
          <span className="step-meta">
            <span className="step-label">Kebutuhan &amp; Guardrail</span>
            <span className="step-status-text">
              {extraction ? `${extraction.attempts_used} percobaan PSVE` : 'Input bahasa alami'}
            </span>
          </span>
        </button>

        <button
          id="step-btn-2"
          type="button"
          className={`step-pill ${stepStates.s2}`}
          aria-current={activeStep === 2 ? 'step' : undefined}
          onClick={() => onSelectStep(2)}
        >
          <span className="step-num">2</span>
          <span className="step-meta">
            <span className="step-label">PSVE &amp; Kunci 3-Hash</span>
            <span className="step-status-text">
              {psveReport ? `${psveReport.gate.user_confirmation} · ${psveReport.gate.gate_action}` : 'Menunggu draft PSIR'}
            </span>
          </span>
        </button>

        <button
          id="step-btn-3"
          type="button"
          className={`step-pill ${stepStates.s3}`}
          aria-current={activeStep === 3 ? 'step' : undefined}
          onClick={() => onSelectStep(3)}
        >
          <span className="step-num">3</span>
          <span className="step-meta">
            <span className="step-label">Model &amp; MMVE (Z3)</span>
            <span className="step-status-text">
              {solveResponse ? solveResponse.generation.status : isLocked ? 'Siap generate MIR' : 'Terkunci oleh PSVE Gate'}
            </span>
          </span>
        </button>

        <button
          id="step-btn-4"
          type="button"
          className={`step-pill ${stepStates.s4}`}
          aria-current={activeStep === 4 ? 'step' : undefined}
          onClick={() => onSelectStep(4)}
        >
          <span className="step-num">4</span>
          <span className="step-meta">
            <span className="step-label">Solusi HiGHS</span>
            <span className="step-status-text">
              {solveResponse?.solve?.solver_result
                ? `${solveResponse.solve.solver_result.status}`
                : 'Menunggu MMVE Gate'}
            </span>
          </span>
        </button>
      </nav>

      {errorBanner && (
        <div className="alert-banner error" role="alert">
          <ShieldAlert size={18} style={{ flexShrink: 0, marginTop: 2 }} />
          <div>{errorBanner}</div>
        </div>
      )}

      {/* ================================================================= */}
      {/* STEP 1: Natural Language Requirements & Pre-LLM Guardrails         */}
      {/* ================================================================= */}
      {activeStep === 1 && (
        <div className="surface-card stack-md">
          <div>
            <h2 className="section-title">1. Kebutuhan Optimasi &amp; Skenario Uji</h2>
            <p className="section-desc" style={{ marginBottom: 12 }}>
              Pilih salah satu skenario uji empiris PSVE/MMVE atau tulis kebutuhan operasional Anda dalam Bahasa
              Indonesia / Inggris. Input melewati <em>Pre-LLM Guardrails</em> sebelum ekstraksi.
            </p>
            <div className="preset-row" role="group" aria-label="Skenario bawaan">
              {DEMO_SCENARIOS.map((sc) => (
                <button
                  key={sc.id}
                  id={`preset-btn-${sc.id}`}
                  type="button"
                  className={`preset-btn ${selectedPresetId === sc.id ? 'active' : ''}`}
                  onClick={() => handlePresetClick(sc.id)}
                >
                  <span>{sc.label}</span>
                  <span className="chip chip-neutral" style={{ fontSize: 10.5, padding: '1px 7px' }}>
                    {sc.badge}
                  </span>
                </button>
              ))}
            </div>
          </div>

          <div>
            <label htmlFor="requirements-textarea" className="field-label">
              Teks Kebutuhan Sumber (akan dikunci dengan SourceCorpus SHA-256)
            </label>
            <textarea
              id="requirements-textarea"
              className="textarea"
              value={requirementsText}
              onChange={(e) => onChangeRequirementsText(e.target.value)}
              placeholder="Deskripsikan produk/keputusan, kendala kapasitas, domain bilangan, dan tujuan optimasi..."
            />
          </div>

          {mode === 'live' && (
            <div className="tonal-panel row-gap">
              <div style={{ minWidth: 160 }}>
                <label htmlFor="provider-select" className="field-label">
                  Provider LLM
                </label>
                <select
                  id="provider-select"
                  className="select"
                  value={provider}
                  onChange={(e) => onChangeProvider(e.target.value as typeof provider)}
                >
                  <option value="gemini">Google AI Studio (Gemini)</option>
                  <option value="openai">OpenAI</option>
                  <option value="anthropic">Anthropic</option>
                  <option value="ollama">Ollama (Lokal)</option>
                  <option value="mock">Mock Server</option>
                </select>
              </div>
              <div style={{ flex: '1 1 220px' }}>
                <label htmlFor="model-name-input" className="field-label">
                  Nama Model
                </label>
                <input
                  id="model-name-input"
                  className="input mono"
                  value={modelName}
                  onChange={(e) => onChangeModelName(e.target.value)}
                  placeholder="gemini-3.5-flash-lite"
                />
              </div>
            </div>
          )}

          <div className="row-between">
            <span style={{ fontSize: 12.5, color: 'var(--md-on-surface-muted)' }}>
              Anti-self-confirmation aktif: ekstraktor selalu memaksa <span className="mono">baseline.status = "draft"</span>.
            </span>
            <button
              id="run-psve-extract-btn"
              type="button"
              className="btn btn-primary"
              disabled={Boolean(busyStage) || !requirementsText.trim()}
              onClick={onRunExtraction}
            >
              <Sparkles size={15} />
              <span>{busyStage === 'extract' ? 'Menjalankan PSVE…' : 'Ekstrak & Verifikasi PSVE'}</span>
              <ArrowRight size={15} />
            </button>
          </div>
        </div>
      )}

      {/* ================================================================= */}
      {/* STEP 2: 3D PSVE Gate, Traceability & 3-Hash Human Confirmation     */}
      {/* ================================================================= */}
      {activeStep === 2 && psveReport && traceBundle && (
        <div className="stack-md">
          {/* 3-Dimensional PSVE Gate Banner */}
          <div className="surface-card">
            <div className="row-between" style={{ marginBottom: 14 }}>
              <div>
                <h2 className="section-title">2. Gerbang PSVE 3-Dimensi &amp; Konfirmasi 3-Hash</h2>
                <p className="section-desc" style={{ marginBottom: 0 }}>
                  Kebenaran spesifikasi dipisahkan tegas dari kelayakan matematis (Z3) dan persetujuan manusia.
                </p>
              </div>
              <div className="row-gap">
                <button
                  type="button"
                  className="btn btn-outlined btn-sm"
                  onClick={onOpenPsveStudio}
                >
                  <FileSearch size={14} /> Buka PSVE Studio
                </button>
                <span className={`chip ${gateChipClass(psveReport.gate.gate_action)}`}>
                  Action: {psveReport.gate.gate_action}
                </span>
              </div>
            </div>

            <div className="gate-3d-grid">
              <div className="gate-dim">
                <span className="gate-dim-label">Dimensi 1 · Spec Validation</span>
                <div className="gate-dim-value">
                  <span className={`chip ${gateChipClass(psveReport.gate.specification_validation)}`}>
                    {psveReport.gate.specification_validation}
                  </span>
                  <span style={{ fontSize: 12, color: 'var(--md-on-surface-muted)' }}>PSV-01..PSV-06</span>
                </div>
              </div>

              <div className="gate-dim">
                <span className="gate-dim-label">Dimensi 2 · Math Diagnostics (Z3)</span>
                <div className="gate-dim-value">
                  <span className={`chip ${gateChipClass(psveReport.diagnostics.feasibility)}`}>
                    {psveReport.diagnostics.feasibility}
                  </span>
                  <span className={`chip ${gateChipClass(psveReport.diagnostics.boundedness)}`}>
                    {psveReport.diagnostics.boundedness}
                  </span>
                  {psveReport.diagnostics.conflict_mus.length > 0 && (
                    <span className="chip chip-error mono">
                      MUS: {psveReport.diagnostics.conflict_mus.join(', ')}
                    </span>
                  )}
                </div>
              </div>

              <div className="gate-dim">
                <span className="gate-dim-label">Dimensi 3 · User Confirmation</span>
                <div className="gate-dim-value">
                  <span className={`chip ${gateChipClass(psveReport.gate.user_confirmation)}`}>
                    {psveReport.gate.user_confirmation}
                  </span>
                  <span style={{ fontSize: 12, color: 'var(--md-on-surface-muted)' }}>
                    {psveReport.gate.can_proceed_to_mmve ? 'Diizinkan ke MMVE' : 'Fail-Closed (Diblokir)'}
                  </span>
                </div>
              </div>
            </div>

            {psveReport.gate.user_confirmation === 'INVALIDATED' && (
              <div className="alert-banner error" role="alert">
                <ShieldAlert size={18} style={{ flexShrink: 0, marginTop: 2 }} />
                <div>
                  <strong>P18 — Konfirmasi Tidak Berlaku (INVALIDATED):</strong> PSIR dimodifikasi setelah
                  konfirmasi sehingga 3-hash <span className="mono">ConfirmationRecord</span> tidak lagi cocok.
                  Silakan tinjau ulang dan konfirmasi ulang sebelum masuk ke MMVE.
                </div>
              </div>
            )}

            <div className="grid-2">
              <div className="stack-md">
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

                <div>
                  <span className="field-label">Back-Translation Deterministik (PSV-09 · 0 LLM)</span>
                  <pre className="code-pane" style={{ maxHeight: 180 }}>
                    {psveReport.explanation.rendered_spec_markdown}
                  </pre>
                </div>
              </div>

              {/* Right: Confirmation & 3-Hash Lock Panel */}
              <div className="tonal-panel stack-md">
                <div className="row-between">
                  <strong style={{ fontSize: 14, display: 'flex', alignItems: 'center', gap: 7 }}>
                    {isLocked ? <Lock size={15} /> : <Unlock size={15} />}
                    Persetujuan &amp; Penguncian 3-Hash
                  </strong>
                  <span className={`chip ${isLocked ? 'chip-success' : 'chip-warning'}`}>
                    {isLocked ? 'TERKUNCI' : 'MENUNGGU KONFIRMASI'}
                  </span>
                </div>

                <div>
                  <label htmlFor="confirmed-by-input" className="field-label">
                    Identitas Approver (akan diredaksi oleh Privacy Proxy)
                  </label>
                  <input
                    id="confirmed-by-input"
                    className="input"
                    value={confirmedBy}
                    onChange={(e) => setConfirmedBy(e.target.value)}
                    disabled={isLocked}
                  />
                </div>

                {/* Pending Assumptions (PSV-08) */}
                {psveReport.pending_assumptions.length > 0 && (
                  <div className="stack-sm">
                    <span className="field-label" style={{ marginBottom: 0 }}>
                      Asumsi Usulan Wajib Disetujui ({psveReport.pending_assumptions.length})
                    </span>
                    {psveReport.pending_assumptions.map((a) => {
                      const id = String(a.id ?? '');
                      return (
                        <label
                          key={id}
                          style={{
                            display: 'flex',
                            alignItems: 'flex-start',
                            gap: 8,
                            fontSize: 12.5,
                            background: 'var(--md-surface)',
                            padding: '9px 11px',
                            borderRadius: 10,
                            border: '1px solid var(--md-outline-variant)',
                            cursor: 'pointer',
                          }}
                        >
                          <input
                            type="checkbox"
                            checked={Boolean(checkedAssumptions[id])}
                            onChange={(e) =>
                              setCheckedAssumptions((prev) => ({ ...prev, [id]: e.target.checked }))
                            }
                            style={{ marginTop: 3 }}
                          />
                          <span>
                            <strong className="mono">{id}</strong>: {String(a.statement ?? '')}
                          </span>
                        </label>
                      );
                    })}
                  </div>
                )}

                {/* Open Questions (PSV-08) */}
                {psveReport.unresolved_questions.length > 0 && (
                  <div className="stack-sm">
                    <span className="field-label" style={{ marginBottom: 0 }}>
                      Klarifikasi Ambiguitas Wajib Dijawab ({psveReport.unresolved_questions.length})
                    </span>
                    {psveReport.unresolved_questions.map((q) => {
                      const id = String(q.id ?? '');
                      return (
                        <div key={id} className="stack-sm" style={{ gap: 6 }}>
                          <label htmlFor={`q-answer-${id}`} style={{ fontSize: 12.5 }}>
                            <strong className="mono">{id}</strong>: {String(q.question ?? '')}
                          </label>
                          <input
                            id={`q-answer-${id}`}
                            className="input"
                            value={questionAnswers[id] ?? ''}
                            onChange={(e) =>
                              setQuestionAnswers((prev) => ({ ...prev, [id]: e.target.value }))
                            }
                            placeholder="Contoh: Boleh pecahan (kontinu / real)."
                          />
                        </div>
                      );
                    })}
                  </div>
                )}

                {/* Mandatory MUS Acknowledgment for INFEASIBLE specs (P14 / PE03) */}
                {psveReport.diagnostics.feasibility === 'INFEASIBLE' && !isLocked && (
                  <div className="alert-banner warning" style={{ marginBottom: 0, flexDirection: 'column', gap: 8 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <AlertTriangle size={16} />
                      <strong>Pengakuan Diagnostik INFEASIBLE (MUS: {psveReport.diagnostics.conflict_mus.join(', ')})</strong>
                    </div>
                    <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12.5, cursor: 'pointer' }}>
                      <input
                        id="ack-infeasible-checkbox"
                        type="checkbox"
                        checked={ackInfeasible}
                        onChange={(e) => setAckInfeasible(e.target.checked)}
                      />
                      <span>Saya memahami bahwa spesifikasi ini sah secara semantik namun tidak memiliki solusi layak.</span>
                    </label>
                    <input
                      className="input"
                      value={ackNote}
                      onChange={(e) => setAckNote(e.target.value)}
                      placeholder="Catatan pengakuan diagnostik..."
                    />
                  </div>
                )}

                {/* 3-Hash Digest Display */}
                <div className="stack-sm" style={{ gap: 6 }}>
                  <div className="hash-row">
                    <span>source_sha256</span>
                    <span className="hash-value">{psveReport.corpus_sha256.slice(0, 24)}…</span>
                  </div>
                  <div className="hash-row">
                    <span>psir_sha256</span>
                    <span className="hash-value">{psveReport.psir_sha256.slice(0, 24)}…</span>
                  </div>
                  <div className="hash-row">
                    <span>report_sha256</span>
                    <span className="hash-value">{psveReport.report_sha256.slice(0, 24)}…</span>
                  </div>
                  {handoff && (
                    <div className="hash-row">
                      <span>confirmation_sha256</span>
                      <span className="hash-value">{handoff.confirmation_record_sha256.slice(0, 24)}…</span>
                    </div>
                  )}
                </div>

                <div className="row-between" style={{ marginTop: 4 }}>
                  {!isLocked ? (
                    <button
                      id="confirm-lock-psve-btn"
                      type="button"
                      className="btn btn-primary"
                      disabled={Boolean(busyStage)}
                      onClick={handleConfirmSubmit}
                    >
                      <ShieldCheck size={15} />
                      <span>{busyStage === 'confirm' ? 'Mengunci…' : 'Konfirmasi & Kunci 3-Hash'}</span>
                    </button>
                  ) : (
                    <>
                      <button
                        id="simulate-tamper-btn"
                        type="button"
                        className="btn btn-danger-tonal btn-sm"
                        onClick={onSimulateTamper}
                      >
                        Simulasi Tamper (P18)
                      </button>
                      <button
                        id="proceed-step3-btn"
                        type="button"
                        className="btn btn-primary"
                        onClick={() => onSelectStep(3)}
                      >
                        <span>Lanjut ke MMVE Gate</span>
                        <ArrowRight size={15} />
                      </button>
                    </>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ================================================================= */}
      {/* STEP 3: MIR Generation, Privacy Proxy & MMVE Strict Formal Gate    */}
      {/* ================================================================= */}
      {activeStep === 3 && (
        <div className="surface-card stack-md">
          <div className="row-between">
            <div>
              <h2 className="section-title">3. Generasi Model MIR, Privacy Proxy &amp; MMVE Gate (Z3)</h2>
              <p className="section-desc" style={{ marginBottom: 0 }}>
                Memverifikasi ulang 3-hash <span className="mono">PSVEConfirmedHandoff</span> secara lokal,
                menganonimkan data sensitif sebelum panggilan LLM, lalu membuktikan ekuivalensi formal dengan Z3.
              </p>
            </div>
            <button
              type="button"
              className="btn btn-outlined btn-sm"
              onClick={onOpenPrivacyTab}
            >
              <Lock size={14} /> Inspeksi Privacy Proxy
            </button>
          </div>

          {!isLocked ? (
            <div className="alert-banner error" role="alert">
              <ShieldAlert size={18} style={{ flexShrink: 0, marginTop: 2 }} />
              <div>
                <strong>Diblokir Fail-Closed oleh PSVE Gate:</strong> Anda harus menyelesaikan konfirmasi 3-hash
                pada Langkah 2 terlebih dahulu sebelum diizinkan menjalankan generator MIR dan MMVE.
              </div>
            </div>
          ) : (
            <div className="alert-banner success" style={{ marginBottom: 0 }}>
              <CheckCircle2 size={18} style={{ flexShrink: 0, marginTop: 2 }} />
              <div>
                <strong>PSVE Handoff Terkunci Valid:</strong> disetujui oleh{' '}
                <strong className="mono">{handoff?.confirmed_by}</strong> (
                <span className="mono">{handoff?.evidence_level}</span>).
              </div>
            </div>
          )}

          <div className="tonal-panel row-between">
            <label style={{ display: 'flex', alignItems: 'center', gap: 10, cursor: 'pointer', fontSize: 13.5 }}>
              <input
                id="privacy-mode-toggle"
                type="checkbox"
                checked={privacyEnabled}
                onChange={(e) => onTogglePrivacy(e.target.checked)}
              />
              <span>
                <strong>Zero-Data-Exposure Privacy Proxy</strong> — pseudonimisasi entitas, substitusi parameter
                numerik, dan redaksi prosa bebas sebelum dikirim ke LLM.
              </span>
            </label>

            <button
              id="run-mmve-solve-btn"
              type="button"
              className="btn btn-primary"
              disabled={!isLocked || Boolean(busyStage)}
              onClick={onRunGenerateAndSolve}
            >
              <Play size={15} />
              <span>{busyStage === 'solve' ? 'Memverifikasi Z3 & HiGHS…' : 'Generate MIR → MMVE Z3 → Solve'}</span>
            </button>
          </div>

          {solveResponse?.generation.winning_result && (
            <div className="grid-2">
              <div className="stack-sm">
                <h3 className="section-title" style={{ fontSize: 14.5 }}>
                  Trajektori Bounded Repair Loop
                </h3>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Attempt</th>
                      <th>Gate Decision</th>
                      <th>Rule Gagal</th>
                      <th>Token</th>
                    </tr>
                  </thead>
                  <tbody>
                    {solveResponse.generation.winning_result.history.map((h) => (
                      <tr key={h.attempt}>
                        <td className="mono">#{h.attempt}</td>
                        <td>
                          <span className={`chip ${gateChipClass(h.gate_decision)}`}>{h.gate_decision}</span>
                        </td>
                        <td className="mono" style={{ fontSize: 12 }}>
                          {h.failed_rules.length ? h.failed_rules.join(', ') : '—'}
                        </td>
                        <td className="mono tnum">{h.tokens_used.toLocaleString('id-ID')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="stack-sm">
                <h3 className="section-title" style={{ fontSize: 14.5 }}>
                  Ringkasan Bukti Formal MMVE (8 Tahap)
                </h3>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Rule</th>
                      <th>Modul</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(solveResponse.generation.winning_result.final_report?.rules ?? []).map((r) => (
                      <tr key={r.rule_id}>
                        <td className="mono">{r.rule_id}</td>
                        <td>{r.module}</td>
                        <td>
                          <span className={`chip ${gateChipClass(r.status)}`}>{r.status}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {solveResponse?.solve && !solveResponse.solve.blocked_by_gate && (
            <div className="row-between">
              <span className="chip chip-success">
                MMVE Strict Formal Gate Lulus · Handoff Terverifikasi
              </span>
              <button
                id="proceed-step4-btn"
                type="button"
                className="btn btn-primary"
                onClick={() => onSelectStep(4)}
              >
                <span>Lihat Solusi Optimal HiGHS</span>
                <ArrowRight size={15} />
              </button>
            </div>
          )}
        </div>
      )}

      {/* ================================================================= */}
      {/* STEP 4: HiGHS Optimal Solution & Independent Solution Verifier     */}
      {/* ================================================================= */}
      {activeStep === 4 && (
        <div className="stack-md">
          {!solveResponse?.solve ? (
            <div className="surface-card">
              <h2 className="section-title">4. Solusi HiGHS &amp; Independent Solution Verifier</h2>
              <p className="section-desc" style={{ marginBottom: 0 }}>
                Belum ada hasil solver. Selesaikan Langkah 2 (PSVE Lock) dan Langkah 3 (MMVE Gate) terlebih dahulu.
              </p>
            </div>
          ) : (
            <>
              <div className="surface-card stack-md">
                <div className="row-between">
                  <div>
                    <h2 className="section-title">4. Hasil Solver HiGHS &amp; Sertifikat Verifikasi Independen</h2>
                    <p className="section-desc" style={{ marginBottom: 0 }}>
                      {solveResponse.solve.solution_verification?.summary || solveResponse.solve.message}
                    </p>
                  </div>
                  <button
                    id="download-certificate-btn"
                    type="button"
                    className="btn btn-tonal"
                    onClick={handleDownloadCertificate}
                  >
                    <Download size={15} />
                    <span>Unduh Sertifikat JSON</span>
                  </button>
                </div>

                <div className="kpi-strip" style={{ marginBottom: 0 }}>
                  <div className="kpi-tile">
                    <div className="kpi-label">Status Solver (HiGHS)</div>
                    <div className="kpi-val">
                      <span
                        className={`chip ${
                          solveResponse.solve.solver_result?.status === 'OPTIMAL'
                            ? 'chip-success'
                            : 'chip-warning'
                        }`}
                        style={{ fontSize: 13 }}
                      >
                        {solveResponse.solve.solver_result?.status ?? 'BLOCKED'}
                      </span>
                    </div>
                  </div>
                  <div className="kpi-tile">
                    <div className="kpi-label">Nilai Objektif Eksak</div>
                    <div className="kpi-val mono tnum">
                      {solveResponse.solve.solver_result?.objective_value !== null &&
                      solveResponse.solve.solver_result?.objective_value !== undefined
                        ? solveResponse.solve.solver_result.objective_value.toLocaleString('id-ID')
                        : '— (Infeasible)'}
                    </div>
                  </div>
                  <div className="kpi-tile">
                    <div className="kpi-label">Independent Solution Verifier</div>
                    <div className="kpi-val" style={{ fontSize: 13 }}>
                      <span className="chip chip-success">
                        {solveResponse.solve.solution_verification?.status ?? '—'}
                      </span>
                    </div>
                  </div>
                  <div className="kpi-tile">
                    <div className="kpi-label">Waktu Kompilasi + Solve</div>
                    <div className="kpi-val mono tnum">
                      {(solveResponse.solve.solver_result?.solve_time_ms ?? 0).toFixed(2)} ms
                    </div>
                  </div>
                </div>

                {solveResponse.solve.solver_result &&
                  Object.keys(solveResponse.solve.solver_result.primal_values).length > 0 && (
                    <div>
                      <h3 className="section-title" style={{ fontSize: 14.5, marginBottom: 8 }}>
                        Nilai Keputusan Optimal
                      </h3>
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>Variabel Keputusan</th>
                            <th>Nilai Optimal</th>
                          </tr>
                        </thead>
                        <tbody>
                          {Object.entries(solveResponse.solve.solver_result.primal_values).map(([k, v]) => (
                            <tr key={k}>
                              <td className="mono">
                                <strong>{k}</strong>
                              </td>
                              <td className="mono tnum">{Number(v).toLocaleString('id-ID')}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
              </div>
            </>
          )}
        </div>
      )}
    </section>
  );
}
