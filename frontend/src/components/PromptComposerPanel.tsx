import { useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import {
  ArrowRight,
  Compass,
  Edit3,
  FileSearch,
  Lock,
  RotateCcw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import type {
  ChatMessage,
  GenerateAndSolveResponse,
  LLMProvider,
  PSVEConfirmedHandoff,
  PSVEReport,
  PromptMode,
} from '../types/mmve';

interface PromptComposerPanelProps {
  promptMode: PromptMode;
  onChangePromptMode: (m: PromptMode) => void;
  messages: ChatMessage[];
  draftText: string;
  onChangeDraftText: (t: string) => void;
  provider: LLMProvider;
  onChangeProvider: (p: LLMProvider) => void;
  modelName: string;
  onChangeModelName: (m: string) => void;
  psir: Record<string, unknown> | null;
  psveReport: PSVEReport | null;
  handoff: PSVEConfirmedHandoff | null;
  solveResponse: GenerateAndSolveResponse | null;
  busyStage: string | null;
  onSubmitPrompt: (text: string, overrideMode?: PromptMode, targetReqId?: string) => void;
  onResetSession: () => void;
  onGoToStep: (step: 1 | 2 | 3 | 4) => void;
  onOpenPsveStudio: () => void;
  onOpenPrivacyTab: () => void;
}

export function PromptComposerPanel({
  promptMode,
  onChangePromptMode,
  messages,
  draftText,
  onChangeDraftText,
  provider,
  onChangeProvider,
  modelName,
  onChangeModelName,
  psir,
  psveReport,
  handoff,
  solveResponse,
  busyStage,
  onSubmitPrompt,
  onResetSession,
  onGoToStep,
  onOpenPsveStudio,
  onOpenPrivacyTab,
}: PromptComposerPanelProps) {
  const [reviseReqId, setReviseReqId] = useState<string>('');
  const formRef = useRef<HTMLFormElement | null>(null);
  const feedEndRef = useRef<HTMLDivElement | null>(null);

  const reqIds = Array.isArray(psir?.requirements)
    ? (psir.requirements as Array<Record<string, unknown>>)
        .map((r) => String(r.id ?? ''))
        .filter(Boolean)
    : [];

  const effectiveReqId = reqIds.includes(reviseReqId) ? reviseReqId : (reqIds[0] ?? '');

  const handleFormSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const trimmed = draftText.trim();
    if (!trimmed || busyStage) return;
    onSubmitPrompt(trimmed, promptMode, promptMode === 'revise' ? effectiveReqId : undefined);
    setTimeout(() => feedEndRef.current?.scrollIntoView({ behavior: 'smooth' }), 60);
  };

  // IME-safe Enter-to-submit (handles isComposing + Safari keyCode 229 fallback)
  const handleTextareaKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      if (e.nativeEvent.isComposing || e.keyCode === 229) {
        return;
      }
      formRef.current?.requestSubmit();
    }
  };

  return (
    <div className="prompt-studio-grid">
      {/* Left: Conversational Prompt Workspace */}
      <div className="chat-card" aria-label="Ruang interaksi prompt optimasi">
        <div className="chat-header">
          <div className="row-gap">
            <strong style={{ fontSize: '0.925rem', fontFamily: 'var(--font-display)' }}>
              Prompt Studio
            </strong>
            <span className="chip chip-primary">Pre-LLM Guardrails Aktif</span>
          </div>

          <div className="row-gap">
            <div className="subtabs" role="tablist" aria-label="Mode prompt" style={{ marginBlockEnd: 0 }}>
              <button
                id="prompt-mode-extract"
                type="button"
                role="tab"
                aria-selected={promptMode === 'extract'}
                className={`subtab ${promptMode === 'extract' ? 'active' : ''}`}
                onClick={() => onChangePromptMode('extract')}
              >
                <Sparkles size={12} aria-hidden="true" style={{ marginInlineEnd: 4, verticalAlign: '-1px' }} />
                Ekstrak &amp; PSVE
              </button>
              <button
                id="prompt-mode-brainstorm"
                type="button"
                role="tab"
                aria-selected={promptMode === 'brainstorm'}
                className={`subtab ${promptMode === 'brainstorm' ? 'active' : ''}`}
                onClick={() => onChangePromptMode('brainstorm')}
              >
                <Compass size={12} aria-hidden="true" style={{ marginInlineEnd: 4, verticalAlign: '-1px' }} />
                Brainstorm OR
              </button>
              <button
                id="prompt-mode-revise"
                type="button"
                role="tab"
                aria-selected={promptMode === 'revise'}
                className={`subtab ${promptMode === 'revise' ? 'active' : ''}`}
                onClick={() => onChangePromptMode('revise')}
                disabled={!psir || reqIds.length === 0}
              >
                <Edit3 size={12} aria-hidden="true" style={{ marginInlineEnd: 4, verticalAlign: '-1px' }} />
                Revisi PSIR
              </button>
            </div>

            {(messages.length > 1 || psir) && (
              <button
                id="reset-session-btn"
                type="button"
                className="btn btn-outlined btn-sm"
                onClick={onResetSession}
                disabled={Boolean(busyStage)}
                title="Mulai sesi verifikasi baru"
              >
                <RotateCcw size={13} aria-hidden="true" />
                <span>Sesi Baru</span>
              </button>
            )}
          </div>
        </div>

        {/* Message Feed */}
        <div className="chat-feed scroller" role="log" aria-live="polite" aria-label="Riwayat percakapan prompt">
          {messages.map((msg) => (
            <div key={msg.id} className={`chat-msg ${msg.role}`}>
              <div className="chat-msg-meta">
                <span>{msg.role === 'user' ? 'Anda' : 'OR-LLM Assistant'}</span>
                <span aria-hidden="true">·</span>
                <span className="mono">{msg.timestamp.slice(11, 19)}</span>
                {msg.mode !== 'system' && (
                  <span className="chip chip-neutral" style={{ fontSize: '0.68rem', paddingBlock: 1, paddingInline: 6 }}>
                    {msg.mode}
                  </span>
                )}
              </div>

              <div className="chat-bubble">
                <div>{msg.text}</div>

                {/* Guardrail Blocked Card */}
                {msg.guardrailBlocked && (
                  <div className="alert-banner error" role="alert" style={{ marginBlockStart: '0.625rem', marginBlockEnd: 0 }}>
                    <ShieldAlert size={16} aria-hidden="true" style={{ flexShrink: 0, marginBlockStart: 2 }} />
                    <div>
                      <strong className="mono">{msg.guardrailBlocked.code}</strong>
                      <div style={{ marginBlockStart: 2 }}>{msg.guardrailBlocked.message}</div>
                    </div>
                  </div>
                )}

                {/* Brainstorm Framing Card */}
                {msg.brainstorm && (
                  <div className="chat-artifact-box">
                    <div className="row-between">
                      <strong style={{ fontSize: '0.84rem' }}>Framing Masalah Optimasi</strong>
                      <span className="chip chip-primary mono">
                        Kelas Model: {msg.brainstorm.recommended_model_class}
                      </span>
                    </div>
                    <div style={{ fontSize: '0.82rem' }}>{msg.brainstorm.problem_framing}</div>
                    {msg.brainstorm.candidate_decisions.length > 0 && (
                      <div style={{ fontSize: '0.82rem' }}>
                        <strong>Kandidat Keputusan:</strong> {msg.brainstorm.candidate_decisions.join('; ')}
                      </div>
                    )}
                    {msg.brainstorm.candidate_constraints.length > 0 && (
                      <div style={{ fontSize: '0.82rem' }}>
                        <strong>Kandidat Kendala:</strong>
                        <ul style={{ marginBlock: '0.25rem 0', marginInline: '1.125rem 0', padding: 0 }}>
                          {msg.brainstorm.candidate_constraints.map((c, i) => (
                            <li key={i}>{c}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {msg.brainstorm.clarifying_questions.length > 0 && (
                      <div style={{ fontSize: '0.82rem' }}>
                        <strong>Pertanyaan Klarifikasi:</strong>
                        <ul style={{ marginBlock: '0.25rem 0', marginInline: '1.125rem 0', padding: 0 }}>
                          {msg.brainstorm.clarifying_questions.map((q, i) => (
                            <li key={i}>{q}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                    <div className="row-between" style={{ marginBlockStart: '0.25rem' }}>
                      <span style={{ fontSize: '0.76rem', color: 'var(--md-on-surface-muted)' }}>
                        {msg.brainstorm.scope_notes}
                      </span>
                      <button
                        type="button"
                        className="btn btn-tonal btn-sm"
                        onClick={() => onChangePromptMode('extract')}
                      >
                        Beralih ke Mode Ekstrak &amp; PSVE
                      </button>
                    </div>
                  </div>
                )}

                {/* PSVE Extraction Result Card */}
                {msg.psveSummary && (
                  <div className="chat-artifact-box">
                    <div className="row-between">
                      <strong className="mono" style={{ fontSize: '0.82rem' }}>
                        {msg.psveSummary.problemId}
                      </strong>
                      <div className="row-gap" style={{ gap: '0.375rem' }}>
                        <span
                          className={`chip ${
                            msg.psveSummary.specValidation === 'PASSED'
                              ? 'chip-success'
                              : 'chip-error'
                          }`}
                        >
                          Spec: {msg.psveSummary.specValidation}
                        </span>
                        <span
                          className={`chip ${
                            msg.psveSummary.feasibility === 'INFEASIBLE'
                              ? 'chip-error'
                              : msg.psveSummary.feasibility === 'FEASIBLE'
                                ? 'chip-success'
                                : 'chip-neutral'
                          }`}
                        >
                          Z3: {msg.psveSummary.feasibility}
                        </span>
                      </div>
                    </div>

                    {msg.psveSummary.conflictMus && msg.psveSummary.conflictMus.length > 0 && (
                      <div style={{ fontSize: '0.82rem', color: 'var(--md-error-ink)' }}>
                        <strong>Konflik MUS terverifikasi:</strong>{' '}
                        <span className="mono">{msg.psveSummary.conflictMus.join(' ∩ ')}</span> — perlu
                        pengakuan sadar di Tahap 2.
                      </div>
                    )}

                    {msg.psveSummary.openQuestionsCount && msg.psveSummary.openQuestionsCount > 0 ? (
                      <div style={{ fontSize: '0.82rem', color: 'var(--md-warning-ink)' }}>
                        <strong>PSV-08:</strong> {msg.psveSummary.openQuestionsCount} pertanyaan ambiguitas
                        wajib dijawab sebelum penguncian 3-hash.
                      </div>
                    ) : null}

                    <div className="row-between" style={{ marginBlockStart: '0.125rem' }}>
                      <span style={{ fontSize: '0.76rem', color: 'var(--md-on-surface-muted)' }}>
                        {msg.psveSummary.attemptsUsed} percobaan PSVE · Gate: {msg.psveSummary.gateAction}
                      </span>
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        onClick={() => onGoToStep(2)}
                      >
                        <span>Tinjau &amp; Kunci 3-Hash</span>
                        <ArrowRight size={13} aria-hidden="true" />
                      </button>
                    </div>
                  </div>
                )}

                {/* Revision Summary Card */}
                {msg.revisionSummary && (
                  <div className="chat-artifact-box">
                    <div className="row-between">
                      <span className="chip chip-warning mono">
                        Revisi v{msg.revisionSummary.newRevision} · baseline = draft
                      </span>
                      <button
                        type="button"
                        className="btn btn-tonal btn-sm"
                        onClick={() => onGoToStep(2)}
                      >
                        Konfirmasi Ulang di Tahap 2
                      </button>
                    </div>
                  </div>
                )}

                {/* Solve Summary Card */}
                {msg.solveSummary && (
                  <div className="chat-artifact-box">
                    <div className="row-between">
                      <span className="chip chip-success">
                        HiGHS: {msg.solveSummary.solverStatus}
                        {msg.solveSummary.objectiveValue !== null
                          ? ` · ${msg.solveSummary.objectiveValue.toLocaleString('id-ID')}`
                          : ''}
                      </span>
                      <button
                        type="button"
                        className="btn btn-tonal btn-sm"
                        onClick={() => onGoToStep(4)}
                      >
                        Lihat Solusi Detail
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          ))}
          <div ref={feedEndRef} />
        </div>

        {/* Semantic Form Composer */}
        <form ref={formRef} className="composer-area" onSubmit={handleFormSubmit}>
          <div className="row-between">
            <div className="row-gap">
              <label htmlFor="llm-provider-select" className="visually-hidden">
                Provider LLM
              </label>
              <select
                id="llm-provider-select"
                className="select select-inline"
                value={provider}
                onChange={(e) => onChangeProvider(e.target.value as LLMProvider)}
              >
                <option value="gemini">Google AI Studio (Gemini)</option>
                <option value="openai">OpenAI</option>
                <option value="anthropic">Anthropic</option>
                <option value="ollama">Ollama (Lokal)</option>
              </select>

              <label htmlFor="llm-model-input" className="visually-hidden">
                Nama model LLM
              </label>
              <input
                id="llm-model-input"
                type="text"
                className="input input-inline mono"
                value={modelName}
                onChange={(e) => onChangeModelName(e.target.value)}
                placeholder="gemini-3.5-flash-lite"
              />
            </div>

            {promptMode === 'revise' && reqIds.length > 0 && (
              <div className="row-gap">
                <label
                  htmlFor="revise-req-select"
                  style={{ fontSize: '0.78rem', fontWeight: 600, color: 'var(--md-on-surface-variant)' }}
                >
                  Target Aturan:
                </label>
                <select
                  id="revise-req-select"
                  className="select select-inline mono"
                  value={effectiveReqId}
                  onChange={(e) => setReviseReqId(e.target.value)}
                >
                  {reqIds.map((rid) => (
                    <option key={rid} value={rid}>
                      {rid}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>

          <div className="composer-shell">
            <label htmlFor="prompt-composer-textarea" className="visually-hidden">
              Tulis kebutuhan optimasi atau pesan prompt
            </label>
            <textarea
              id="prompt-composer-textarea"
              className="composer-input scroller"
              value={draftText}
              onChange={(e) => onChangeDraftText(e.target.value)}
              onKeyDown={handleTextareaKeyDown}
              placeholder={
                promptMode === 'brainstorm'
                  ? 'Ceritakan masalah operasional atau bisnis Anda untuk dibantu framing LP/IP/MILP…'
                  : promptMode === 'revise'
                    ? `Tulis pernyataan revisi baru untuk ${effectiveReqId || 'aturan PSIR'}…`
                    : 'Tulis kebutuhan optimasi Anda (variabel keputusan, kapasitas/kendala, satuan, domain, tujuan)…'
              }
            />
            <button
              id="send-prompt-btn"
              type="submit"
              className="send-circle-btn"
              disabled={Boolean(busyStage) || !draftText.trim()}
              aria-label="Kirim prompt"
              title="Kirim prompt (Enter)"
            >
              <Send size={17} aria-hidden="true" />
            </button>
          </div>

          <div className="row-between" style={{ fontSize: '0.75rem', color: 'var(--md-on-surface-muted)' }}>
            <span>
              <kbd className="mono">Enter</kbd> kirim · <kbd className="mono">Shift+Enter</kbd> baris baru.
              LLM tidak pernah boleh mengonfirmasi spesifikasinya sendiri.
            </span>
            {busyStage && (
              <span className="chip chip-primary" role="status">
                Memproses ({busyStage})…
              </span>
            )}
          </div>
        </form>
      </div>

      {/* Right: Live Verification Pipeline Snapshot Rail */}
      <aside className="pipeline-rail" aria-label="Ringkasan status verifikasi saat ini">
        <div className="surface-card stack-sm">
          <div className="row-between">
            <strong style={{ fontSize: '0.9rem', fontFamily: 'var(--font-display)' }}>
              Status Pipeline Aktif
            </strong>
            <span className="chip chip-neutral mono">
              {psir ? String(psir.problem_id ?? 'draft') : 'belum ada'}
            </span>
          </div>

          <div className="rail-step-row">
            <span>1. PSVE Spec (PSV-01..06)</span>
            <span
              className={`chip ${
                psveReport?.gate.specification_validation === 'PASSED'
                  ? 'chip-success'
                  : psveReport
                    ? 'chip-error'
                    : 'chip-neutral'
              }`}
            >
              {psveReport?.gate.specification_validation ?? 'Menunggu'}
            </span>
          </div>

          <div className="rail-step-row">
            <span>2. Z3 Diagnostics (PSV-07)</span>
            <span
              className={`chip ${
                psveReport?.diagnostics.feasibility === 'FEASIBLE'
                  ? 'chip-success'
                  : psveReport?.diagnostics.feasibility === 'INFEASIBLE'
                    ? 'chip-error'
                    : 'chip-neutral'
              }`}
            >
              {psveReport?.diagnostics.feasibility ?? 'Menunggu'}
            </span>
          </div>

          <div className="rail-step-row">
            <span>3. Kunci 3-Hash (PSV-10)</span>
            <span
              className={`chip ${
                handoff && psveReport?.gate.can_proceed_to_mmve
                  ? 'chip-success'
                  : psveReport?.gate.user_confirmation === 'INVALIDATED'
                    ? 'chip-error'
                    : psveReport
                      ? 'chip-warning'
                      : 'chip-neutral'
              }`}
            >
              {psveReport?.gate.user_confirmation ?? 'Menunggu'}
            </span>
          </div>

          <div className="rail-step-row">
            <span>4. MMVE Formal (Z3)</span>
            <span
              className={`chip ${
                solveResponse?.generation.status === 'VERIFIED' ? 'chip-success' : 'chip-neutral'
              }`}
            >
              {solveResponse?.generation.status ?? 'Belum jalan'}
            </span>
          </div>

          <div className="rail-step-row">
            <span>5. HiGHS + Solution Verifier</span>
            <span
              className={`chip ${
                solveResponse?.solve?.solver_result?.status === 'OPTIMAL'
                  ? 'chip-success'
                  : solveResponse?.solve?.solver_result?.status === 'INFEASIBLE'
                    ? 'chip-warning'
                    : 'chip-neutral'
              }`}
            >
              {solveResponse?.solve?.solver_result?.objective_value !== null &&
              solveResponse?.solve?.solver_result?.objective_value !== undefined
                ? solveResponse.solve.solver_result.objective_value.toLocaleString('id-ID')
                : (solveResponse?.solve?.solver_result?.status ?? 'Terkunci')}
            </span>
          </div>

          <div className="divider" style={{ marginBlock: '0.375rem' }} />

          <div className="stack-sm" style={{ gap: '0.5rem' }}>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              style={{ inlineSize: '100%' }}
              disabled={!psveReport}
              onClick={() => onGoToStep(2)}
            >
              <ShieldCheck size={14} aria-hidden="true" />
              <span>Buka Tahap 2 · PSVE &amp; Kunci 3-Hash</span>
            </button>
            <button
              type="button"
              className="btn btn-outlined btn-sm"
              style={{ inlineSize: '100%' }}
              disabled={!psveReport}
              onClick={onOpenPsveStudio}
            >
              <FileSearch size={14} aria-hidden="true" />
              <span>Inspeksi Span di PSVE Studio</span>
            </button>
            <button
              type="button"
              className="btn btn-outlined btn-sm"
              style={{ inlineSize: '100%' }}
              disabled={!psir}
              onClick={onOpenPrivacyTab}
            >
              <Lock size={14} aria-hidden="true" />
              <span>Cek Zero-Data-Exposure Privacy</span>
            </button>
          </div>
        </div>

        <div className="surface-card stack-sm" style={{ paddingBlock: '1rem', paddingInline: '1.125rem' }}>
          <strong style={{ fontSize: '0.85rem' }}>3 Lapisan Verifikasi Independen</strong>
          <ul
            style={{
              margin: 0,
              paddingInlineStart: '1.125rem',
              fontSize: '0.8rem',
              color: 'var(--md-on-surface-variant)',
            }}
          >
            <li>
              <strong>PSVE:</strong> memastikan PSIR &amp; span akurat terhadap teks pengguna sebelum dikunci.
            </li>
            <li>
              <strong>MMVE (Z3):</strong> membuktikan model MIR ekuivalen formal dengan PSIR terkunci.
            </li>
            <li>
              <strong>Solution Verifier:</strong> memverifikasi solusi HiGHS secara independen.
            </li>
          </ul>
        </div>
      </aside>
    </div>
  );
}
