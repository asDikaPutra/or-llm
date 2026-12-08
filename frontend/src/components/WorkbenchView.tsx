import { useMemo, useRef, useState, type FormEvent } from 'react';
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
  Unlock,
} from 'lucide-react';
import type {
  ChatMessage,
  GenerateAndSolveResponse,
  LLMProvider,
  PSVEConfirmedHandoff,
  PSVEDraftExtractionResult,
  PSVEReport,
  PromptMode,
  TraceBundle,
} from '../types/mmve';
import { PromptComposerPanel } from './PromptComposerPanel';
import { SpanHighlighter } from './SpanHighlighter';

interface WorkbenchViewProps {
  activeStep: 1 | 2 | 3 | 4;
  onSelectStep: (step: 1 | 2 | 3 | 4) => void;
  promptMode: PromptMode;
  onChangePromptMode: (m: PromptMode) => void;
  messages: ChatMessage[];
  requirementsText: string;
  onChangeRequirementsText: (txt: string) => void;
  provider: LLMProvider;
  onChangeProvider: (p: LLMProvider) => void;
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
  onSubmitPrompt: (text: string, overrideMode?: PromptMode, targetReqId?: string) => void;
  onResetSession: () => void;
  onConfirmSpecification: (payload: {
    confirmedBy: string;
    confirmedAssumptions: string[];
    resolvedQuestions: Array<{ id: string; answer: string }>;
    acknowledgedDiagnostics: Array<{ diagnostic_code: string; acknowledged_note: string }>;
  }) => void;
  onRunGenerateAndSolve: () => void;
  onOpenPsveStudio: () => void;
  onOpenPrivacyTab: () => void;
}

function gateChipClass(val: string): string {
  if (
    val === 'PASSED' ||
    val === 'CONFIRMED' ||
    val === 'FEASIBLE' ||
    val === 'BOUNDED' ||
    val === 'ALLOW_TO_MMVE' ||
    val === 'VERIFIED' ||
    val === 'PASSED_FORMALLY_VERIFIED'
  ) {
    return 'chip-success';
  }
  if (
    val === 'FAILED' ||
    val === 'INVALIDATED' ||
    val === 'INFEASIBLE' ||
    val === 'UNSUPPORTED' ||
    val === 'BLOCK_UNSUPPORTED'
  ) {
    return 'chip-error';
  }
  if (
    val === 'PENDING' ||
    val === 'INCONCLUSIVE' ||
    val === 'UNBOUNDED' ||
    val === 'CLARIFY_OR_CONFIRM' ||
    val === 'ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM' ||
    val === 'RECONFIRM_REQUIRED'
  ) {
    return 'chip-warning';
  }
  return 'chip-neutral';
}

export function WorkbenchView({
  activeStep,
  onSelectStep,
  promptMode,
  onChangePromptMode,
  messages,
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
  onSubmitPrompt,
  onResetSession,
  onConfirmSpecification,
  onRunGenerateAndSolve,
  onOpenPsveStudio,
  onOpenPrivacyTab,
}: WorkbenchViewProps) {
  const [selectedSpanId, setSelectedSpanId] = useState<string | null>(null);
  const [confirmedBy, setConfirmedBy] = useState('');
  const [confirmedByTouched, setConfirmedByTouched] = useState(false);
  const [checkedAssumptions, setCheckedAssumptions] = useState<Record<string, boolean>>({});
  const [questionAnswers, setQuestionAnswers] = useState<Record<string, string>>({});
  const [touchedQuestions, setTouchedQuestions] = useState<Record<string, boolean>>({});
  const [ackInfeasible, setAckInfeasible] = useState(false);
  const [ackNote, setAckNote] = useState('');
  const [liveAnnouncement, setLiveAnnouncement] = useState('');
  const confirmFormRef = useRef<HTMLFormElement | null>(null);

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
      if (
        psveReport.gate.user_confirmation === 'INVALIDATED' ||
        psveReport.gate.specification_validation === 'FAILED' ||
        psveReport.gate.specification_validation === 'UNSUPPORTED'
      ) {
        s2 = 'blocked';
      } else if (psveReport.gate.can_proceed_to_mmve) {
        s2 = 'done';
      } else {
        s2 = 'pending';
      }
    }
    const s3 =
      solveResponse?.generation.status === 'VERIFIED'
        ? 'done'
        : solveResponse
          ? 'blocked'
          : 'idle';
    const s4 = solveResponse?.solve && !solveResponse.solve.blocked_by_gate ? 'done' : 'idle';
    return { s1, s2, s3, s4 };
  }, [extraction, psveReport, solveResponse]);

  const confirmedByInvalid = confirmedByTouched && confirmedBy.trim().length === 0;

  const handleConfirmFormSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!psveReport) return;

    setConfirmedByTouched(true);
    const nextTouched: Record<string, boolean> = { ...touchedQuestions };
    let firstInvalidId: string | null = null;

    if (!confirmedBy.trim()) {
      firstInvalidId = 'confirmed-by-input';
    }

    for (const q of psveReport.unresolved_questions) {
      const id = String(q.id ?? '');
      nextTouched[id] = true;
      if (!firstInvalidId && !(questionAnswers[id] ?? '').trim()) {
        firstInvalidId = `q-answer-${id}`;
      }
    }
    setTouchedQuestions(nextTouched);

    if (firstInvalidId) {
      const target = document.getElementById(firstInvalidId);
      target?.focus();
      setLiveAnnouncement('Lengkapi kolom wajib sebelum mengunci spesifikasi 3-hash.');
      return;
    }

    setLiveAnnouncement('');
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
        acknowledged_note:
          ackNote.trim() || 'Konflik kendala (MUS) telah ditinjau dan diakui oleh approver.',
      });
    }
    if (traceBundle?.dispositions.some((d) => d.status === 'IRRELEVANT')) {
      acknowledgedDiagnostics.push({
        diagnostic_code: 'IRRELEVANT_ITEMS_REVIEWED',
        acknowledged_note: 'Item kontekstual IRRELEVANT telah ditinjau.',
      });
    }

    onConfirmSpecification({
      confirmedBy: confirmedBy.trim(),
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
      <div className="visually-hidden" aria-live="polite">
        {liveAnnouncement}
      </div>

      <div className="page-header" style={{ marginBlockEnd: '0.25rem' }}>
        <div>
          <h1>Guided Verification Workbench</h1>
          <p className="page-subtitle">
            Alur 4 tahap <em>fail-closed</em>: Bahasa Alami → Verifikasi Spesifikasi <strong>PSVE</strong> &amp;
            Kunci 3-Hash → Formulasi <strong>MIR</strong> + Bukti Formal <strong>MMVE (Z3)</strong> → Solusi{' '}
            <strong>HiGHS</strong> Terverifikasi Independen.
          </p>
        </div>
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
            <span className="step-label">Prompt &amp; Guardrail</span>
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
              {psveReport
                ? `${psveReport.gate.user_confirmation} · ${psveReport.gate.gate_action}`
                : 'Menunggu draft PSIR'}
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
              {solveResponse
                ? solveResponse.generation.status
                : isLocked
                  ? 'Siap generate MIR'
                  : 'Terkunci oleh PSVE Gate'}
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
          <ShieldAlert size={18} aria-hidden="true" style={{ flexShrink: 0, marginBlockStart: 2 }} />
          <div>{errorBanner}</div>
        </div>
      )}

      {/* ================================================================= */}
      {/* STEP 1: Conversational Prompt Studio & Pre-LLM Guardrails          */}
      {/* ================================================================= */}
      {activeStep === 1 && (
        <PromptComposerPanel
          promptMode={promptMode}
          onChangePromptMode={onChangePromptMode}
          messages={messages}
          draftText={requirementsText}
          onChangeDraftText={onChangeRequirementsText}
          provider={provider}
          onChangeProvider={onChangeProvider}
          modelName={modelName}
          onChangeModelName={onChangeModelName}
          psir={psir}
          psveReport={psveReport}
          handoff={handoff}
          solveResponse={solveResponse}
          busyStage={busyStage}
          onSubmitPrompt={onSubmitPrompt}
          onResetSession={() => {
            setSelectedSpanId(null);
            setCheckedAssumptions({});
            setQuestionAnswers({});
            setTouchedQuestions({});
            setConfirmedByTouched(false);
            setAckInfeasible(false);
            setAckNote('');
            onResetSession();
          }}
          onGoToStep={onSelectStep}
          onOpenPsveStudio={onOpenPsveStudio}
          onOpenPrivacyTab={onOpenPrivacyTab}
        />
      )}

      {/* ================================================================= */}
      {/* STEP 2: 3D PSVE Gate, Traceability & 3-Hash Human Confirmation     */}
      {/* ================================================================= */}
      {activeStep === 2 &&
        (!psveReport || !traceBundle ? (
          <div className="empty-state-box">
            <ShieldCheck size={28} color="var(--md-primary)" aria-hidden="true" />
            <h2 className="section-title">Belum Ada Draft PSIR untuk Diverifikasi</h2>
            <p>
              Kirim kebutuhan optimasi pada <strong>Langkah 1 (Prompt Studio)</strong> dengan mode{' '}
              <strong>Ekstrak &amp; PSVE</strong> agar sistem menghasilkan draft PSIR, span sumber, dan laporan
              PSV-01..PSV-10.
            </p>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => onSelectStep(1)}>
              Kembali ke Prompt Studio
            </button>
          </div>
        ) : (
          <div className="stack-md">
            <div className="surface-card">
              <div className="row-between" style={{ marginBlockEnd: '0.875rem' }}>
                <div>
                  <h2 className="section-title">2. Gerbang PSVE 3-Dimensi &amp; Konfirmasi 3-Hash</h2>
                  <p className="section-desc" style={{ marginBlockEnd: 0 }}>
                    Kebenaran spesifikasi dipisahkan tegas dari kelayakan matematis (Z3) dan persetujuan manusia.
                  </p>
                </div>
                <div className="row-gap">
                  <button
                    type="button"
                    className="btn btn-outlined btn-sm"
                    onClick={onOpenPsveStudio}
                  >
                    <FileSearch size={14} aria-hidden="true" /> Buka PSVE Studio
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
                    <span style={{ fontSize: '0.76rem', color: 'var(--md-on-surface-muted)' }}>
                      PSV-01..PSV-06
                    </span>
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
                    <span style={{ fontSize: '0.76rem', color: 'var(--md-on-surface-muted)' }}>
                      {psveReport.gate.can_proceed_to_mmve ? 'Diizinkan ke MMVE' : 'Fail-Closed (Diblokir)'}
                    </span>
                  </div>
                </div>
              </div>

              {psveReport.gate.user_confirmation === 'INVALIDATED' && (
                <div className="alert-banner error" role="alert">
                  <ShieldAlert size={18} aria-hidden="true" style={{ flexShrink: 0, marginBlockStart: 2 }} />
                  <div>
                    <strong>Konfirmasi Tidak Berlaku (INVALIDATED):</strong> PSIR dimodifikasi setelah konfirmasi
                    sehingga 3-hash <span className="mono">ConfirmationRecord</span> tidak lagi cocok. Tinjau dan
                    konfirmasi ulang sebelum masuk ke MMVE.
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
                    <pre className="code-pane scroller" style={{ maxBlockSize: '12rem' }}>
                      {psveReport.explanation.rendered_spec_markdown}
                    </pre>
                  </div>
                </div>

                {/* Right: Accessible 3-Hash Confirmation Form */}
                <form
                  ref={confirmFormRef}
                  className="tonal-panel stack-md"
                  noValidate
                  onSubmit={handleConfirmFormSubmit}
                >
                  <div className="row-between">
                    <strong style={{ fontSize: '0.9rem', display: 'flex', alignItems: 'center', gap: 7 }}>
                      {isLocked ? <Lock size={15} aria-hidden="true" /> : <Unlock size={15} aria-hidden="true" />}
                      Persetujuan &amp; Penguncian 3-Hash
                    </strong>
                    <span className={`chip ${isLocked ? 'chip-success' : 'chip-warning'}`}>
                      {isLocked ? 'TERKUNCI' : 'MENUNGGU KONFIRMASI'}
                    </span>
                  </div>

                  <div>
                    <label htmlFor="confirmed-by-input" className="field-label">
                      Identitas Approver (wajib, akan diredaksi oleh Privacy Proxy)
                    </label>
                    <input
                      id="confirmed-by-input"
                      type="text"
                      required
                      className="input"
                      value={confirmedBy}
                      onChange={(e) => setConfirmedBy(e.target.value)}
                      onBlur={() => setConfirmedByTouched(true)}
                      aria-invalid={confirmedByInvalid ? 'true' : 'false'}
                      aria-describedby={confirmedByInvalid ? 'confirmed-by-error' : undefined}
                      placeholder="Masukkan nama atau ID approver…"
                      disabled={isLocked}
                    />
                    <span id="confirmed-by-error" className="field-error-msg">
                      Identitas approver wajib diisi untuk menandatangani ConfirmationRecord.
                    </span>
                  </div>

                  {/* Pending Assumptions (PSV-08) */}
                  {psveReport.pending_assumptions.length > 0 && (
                    <div className="stack-sm">
                      <span className="field-label" style={{ marginBlockEnd: 0 }}>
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
                              gap: '0.5rem',
                              fontSize: '0.8rem',
                              background: 'var(--md-surface)',
                              paddingBlock: '0.55rem',
                              paddingInline: '0.7rem',
                              borderRadius: '0.625rem',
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
                              style={{ marginBlockStart: 3 }}
                              disabled={isLocked}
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
                      <span className="field-label" style={{ marginBlockEnd: 0 }}>
                        Klarifikasi Ambiguitas Wajib Dijawab ({psveReport.unresolved_questions.length})
                      </span>
                      {psveReport.unresolved_questions.map((q) => {
                        const id = String(q.id ?? '');
                        const val = questionAnswers[id] ?? '';
                        const isQInvalid = Boolean(touchedQuestions[id]) && val.trim().length === 0;
                        const errId = `q-error-${id}`;
                        return (
                          <div key={id} className="stack-sm" style={{ gap: '0.35rem' }}>
                            <label htmlFor={`q-answer-${id}`} style={{ fontSize: '0.8rem' }}>
                              <strong className="mono">{id}</strong>: {String(q.question ?? '')}
                            </label>
                            <input
                              id={`q-answer-${id}`}
                              type="text"
                              required
                              className="input"
                              value={val}
                              onChange={(e) =>
                                setQuestionAnswers((prev) => ({ ...prev, [id]: e.target.value }))
                              }
                              onBlur={() => setTouchedQuestions((prev) => ({ ...prev, [id]: true }))}
                              aria-invalid={isQInvalid ? 'true' : 'false'}
                              aria-describedby={isQInvalid ? errId : undefined}
                              placeholder="Tulis jawaban klarifikasi Anda…"
                              disabled={isLocked}
                            />
                            <span id={errId} className="field-error-msg">
                              Jawaban untuk {id} wajib diisi sebelum penguncian.
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {/* Mandatory MUS Acknowledgment for INFEASIBLE specs */}
                  {psveReport.diagnostics.feasibility === 'INFEASIBLE' && !isLocked && (
                    <div
                      className="alert-banner warning"
                      style={{ marginBlockEnd: 0, flexDirection: 'column', gap: '0.5rem' }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                        <AlertTriangle size={16} aria-hidden="true" />
                        <strong>
                          Pengakuan Diagnostik INFEASIBLE (MUS: {psveReport.diagnostics.conflict_mus.join(', ')})
                        </strong>
                      </div>
                      <label
                        style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.8rem', cursor: 'pointer' }}
                      >
                        <input
                          id="ack-infeasible-checkbox"
                          type="checkbox"
                          checked={ackInfeasible}
                          onChange={(e) => setAckInfeasible(e.target.checked)}
                        />
                        <span>
                          Saya memahami bahwa spesifikasi ini sah secara semantik namun tidak memiliki solusi layak.
                        </span>
                      </label>
                      <label htmlFor="ack-note-input" className="visually-hidden">
                        Catatan pengakuan diagnostik infeasible
                      </label>
                      <input
                        id="ack-note-input"
                        type="text"
                        className="input"
                        value={ackNote}
                        onChange={(e) => setAckNote(e.target.value)}
                        placeholder="Catatan pengakuan diagnostik (opsional)…"
                      />
                    </div>
                  )}

                  {/* 3-Hash Digest Display */}
                  <div className="stack-sm" style={{ gap: '0.375rem' }}>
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

                  <div className="row-between" style={{ marginBlockStart: '0.25rem' }}>
                    {!isLocked ? (
                      <button
                        id="confirm-lock-psve-btn"
                        type="submit"
                        className="btn btn-primary"
                        disabled={Boolean(busyStage)}
                      >
                        <ShieldCheck size={15} aria-hidden="true" />
                        <span>{busyStage === 'confirm' ? 'Mengunci…' : 'Konfirmasi & Kunci 3-Hash'}</span>
                      </button>
                    ) : (
                      <button
                        id="proceed-step3-btn"
                        type="button"
                        className="btn btn-primary"
                        onClick={() => onSelectStep(3)}
                      >
                        <span>Lanjut ke MMVE Gate</span>
                        <ArrowRight size={15} aria-hidden="true" />
                      </button>
                    )}
                  </div>
                </form>
              </div>
            </div>
          </div>
        ))}

      {/* ================================================================= */}
      {/* STEP 3: MIR Generation, Privacy Proxy & MMVE Strict Formal Gate    */}
      {/* ================================================================= */}
      {activeStep === 3 && (
        <div className="surface-card stack-md">
          <div className="row-between">
            <div>
              <h2 className="section-title">3. Generasi Model MIR, Privacy Proxy &amp; MMVE Gate (Z3)</h2>
              <p className="section-desc" style={{ marginBlockEnd: 0 }}>
                Memverifikasi ulang 3-hash <span className="mono">PSVEConfirmedHandoff</span> secara lokal,
                menganonimkan data sensitif sebelum panggilan LLM, lalu membuktikan ekuivalensi formal dengan Z3.
              </p>
            </div>
            <button
              type="button"
              className="btn btn-outlined btn-sm"
              disabled={!psir}
              onClick={onOpenPrivacyTab}
            >
              <Lock size={14} aria-hidden="true" /> Inspeksi Privacy Proxy
            </button>
          </div>

          {!isLocked ? (
            <div className="alert-banner error" role="alert" style={{ marginBlockEnd: 0 }}>
              <ShieldAlert size={18} aria-hidden="true" style={{ flexShrink: 0, marginBlockStart: 2 }} />
              <div>
                <strong>Diblokir Fail-Closed oleh PSVE Gate:</strong> Selesaikan konfirmasi 3-hash pada Langkah 2
                terlebih dahulu sebelum menjalankan generator MIR dan MMVE.
              </div>
            </div>
          ) : (
            <div className="alert-banner success" style={{ marginBlockEnd: 0 }}>
              <CheckCircle2 size={18} aria-hidden="true" style={{ flexShrink: 0, marginBlockStart: 2 }} />
              <div>
                <strong>PSVE Handoff Terkunci Valid:</strong> disetujui oleh{' '}
                <strong className="mono">{handoff?.confirmed_by}</strong> (
                <span className="mono">{handoff?.evidence_level}</span>).
              </div>
            </div>
          )}

          <div className="tonal-panel row-between">
            <label
              style={{ display: 'flex', alignItems: 'center', gap: '0.625rem', cursor: 'pointer', fontSize: '0.85rem' }}
            >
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
              <Play size={15} aria-hidden="true" />
              <span>{busyStage === 'solve' ? 'Memverifikasi Z3 & HiGHS…' : 'Generate MIR → MMVE Z3 → Solve'}</span>
            </button>
          </div>

          {solveResponse?.generation.winning_result && (
            <div className="grid-2">
              <div className="stack-sm">
                <h3 className="section-title" style={{ fontSize: '0.925rem' }}>
                  Trajektori Bounded Repair Loop
                </h3>
                <div
                  className="table-wrap scroller"
                  tabIndex={0}
                  role="region"
                  aria-label="Tabel trajektori bounded repair loop"
                >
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
                          <td className="mono" style={{ fontSize: '0.76rem' }}>
                            {h.failed_rules.length ? h.failed_rules.join(', ') : '—'}
                          </td>
                          <td className="mono tnum">{h.tokens_used.toLocaleString('id-ID')}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="stack-sm">
                <h3 className="section-title" style={{ fontSize: '0.925rem' }}>
                  Ringkasan Bukti Formal MMVE (8 Tahap)
                </h3>
                <div
                  className="table-wrap scroller"
                  tabIndex={0}
                  role="region"
                  aria-label="Tabel ringkasan bukti formal MMVE"
                >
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
                <ArrowRight size={15} aria-hidden="true" />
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
            <div className="empty-state-box">
              <CheckCircle2 size={28} color="var(--md-primary)" aria-hidden="true" />
              <h2 className="section-title">Belum Ada Hasil Solver HiGHS</h2>
              <p>
                Selesaikan Langkah 2 (Kunci 3-Hash PSVE) dan Langkah 3 (Generasi MIR + MMVE Gate) untuk
                memperoleh solusi optimal terverifikasi beserta sertifikat JSON.
              </p>
              <button type="button" className="btn btn-outlined btn-sm" onClick={() => onSelectStep(3)}>
                Buka Langkah 3 · MMVE Gate
              </button>
            </div>
          ) : (
            <div className="surface-card stack-md">
              <div className="row-between">
                <div>
                  <h2 className="section-title">4. Hasil Solver HiGHS &amp; Sertifikat Verifikasi Independen</h2>
                  <p className="section-desc" style={{ marginBlockEnd: 0 }}>
                    {solveResponse.solve.solution_verification?.summary || solveResponse.solve.message}
                  </p>
                </div>
                <button
                  id="download-certificate-btn"
                  type="button"
                  className="btn btn-tonal"
                  onClick={handleDownloadCertificate}
                >
                  <Download size={15} aria-hidden="true" />
                  <span>Unduh Sertifikat JSON</span>
                </button>
              </div>

              <div className="kpi-strip" style={{ marginBlockEnd: 0 }}>
                <div className="kpi-tile">
                  <div className="kpi-label">Status Solver (HiGHS)</div>
                  <div className="kpi-val">
                    <span
                      className={`chip ${
                        solveResponse.solve.solver_result?.status === 'OPTIMAL'
                          ? 'chip-success'
                          : 'chip-warning'
                      }`}
                      style={{ fontSize: '0.82rem' }}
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
                  <div className="kpi-val" style={{ fontSize: '0.82rem' }}>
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
                    <h3 className="section-title" style={{ fontSize: '0.925rem', marginBlockEnd: '0.5rem' }}>
                      Nilai Keputusan Optimal
                    </h3>
                    <div
                      className="table-wrap scroller"
                      tabIndex={0}
                      role="region"
                      aria-label="Tabel nilai keputusan optimal"
                    >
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
                  </div>
                )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
