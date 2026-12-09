import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import {
  CheckCircle2,
  Compass,
  Download,
  Edit3,
  FileSearch,
  Lock,
  Play,
  RotateCcw,
  Send,
  ShieldAlert,
  Sparkles,
} from 'lucide-react';
import type {
  ChatMessage,
  ConfirmationSubmitPayload,
  GenerateAndSolveResponse,
  LLMProvider,
  PSVEConfirmedHandoff,
  PSVEReport,
  PromptMode,
} from '../types/mmve';
import { InlineConfirmationCard } from './InlineConfirmationCard';

interface PromptComposerPanelProps {
  promptMode: PromptMode;
  onChangePromptMode: (m: PromptMode) => void;
  messages: ChatMessage[];
  draftText: string;
  onChangeDraftText: (t: string) => void;
  hasActiveContext: boolean;
  provider: LLMProvider;
  onChangeProvider: (p: LLMProvider) => void;
  modelName: string;
  onChangeModelName: (m: string) => void;
  privacyEnabled: boolean;
  onTogglePrivacy: (v: boolean) => void;
  defaultApprover: string;
  onChangeDefaultApprover: (name: string) => void;
  latestDraftId: string | null;
  psir: Record<string, unknown> | null;
  psveReport: PSVEReport | null;
  handoff: PSVEConfirmedHandoff | null;
  solveResponse: GenerateAndSolveResponse | null;
  busyStage: string | null;
  onSubmitPrompt: (text: string, overrideMode?: PromptMode, targetReqId?: string) => void;
  onConfirmSpecification: (payload: ConfirmationSubmitPayload) => void;
  onRunGenerateAndSolve: () => void;
  onDownloadCertificate: () => void;
  onResetSession: () => void;
  onOpenPsveStudio: () => void;
  onOpenPrivacyTab: () => void;
}

export function PromptComposerPanel({
  promptMode,
  onChangePromptMode,
  messages,
  draftText,
  onChangeDraftText,
  hasActiveContext,
  provider,
  onChangeProvider,
  modelName,
  onChangeModelName,
  privacyEnabled,
  onTogglePrivacy,
  defaultApprover,
  onChangeDefaultApprover,
  latestDraftId,
  psir,
  psveReport,
  handoff,
  solveResponse,
  busyStage,
  onSubmitPrompt,
  onConfirmSpecification,
  onRunGenerateAndSolve,
  onDownloadCertificate,
  onResetSession,
  onOpenPsveStudio,
  onOpenPrivacyTab,
}: PromptComposerPanelProps) {
  const [reviseReqId, setReviseReqId] = useState<string>('');
  const formRef = useRef<HTMLFormElement | null>(null);
  const feedEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    feedEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages.length, busyStage]);

  const reqIds = Array.isArray(psir?.requirements)
    ? (psir.requirements as Array<Record<string, unknown>>)
        .map((r) => String(r.id ?? ''))
        .filter(Boolean)
    : [];

  const effectiveReqId = reqIds.includes(reviseReqId) ? reviseReqId : (reqIds[0] ?? '');
  const isLocked = Boolean(handoff && psveReport?.gate.can_proceed_to_mmve);

  const handleFormSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const trimmed = draftText.trim();
    if (!trimmed || busyStage) return;
    onSubmitPrompt(trimmed, promptMode, promptMode === 'revise' ? effectiveReqId : undefined);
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
      {/* Left: Full Flowing Conversational Workspace */}
      <div className="chat-card" aria-label="Ruang percakapan verifikasi optimasi">
        <div className="chat-header">
          <div className="row-gap">
            <h1 style={{ margin: 0, fontSize: '1.05rem', fontFamily: 'var(--font-display)', fontWeight: 700 }}>
              OR-LLM Chat Workbench
            </h1>
            <span className="chip chip-primary">Pre-LLM Guardrails</span>
          </div>

          <div className="row-gap">
            <div className="subtabs" role="tablist" aria-label="Mode percakapan" style={{ marginBlockEnd: 0 }}>
              <button
                id="prompt-mode-extract"
                type="button"
                role="tab"
                aria-selected={promptMode === 'extract'}
                className={`subtab ${promptMode === 'extract' ? 'active' : ''}`}
                onClick={() => onChangePromptMode('extract')}
              >
                <Sparkles size={12} aria-hidden="true" style={{ marginInlineEnd: 4, verticalAlign: '-1px' }} />
                Chat Optimasi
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
                Revisi Aturan
              </button>
            </div>

            {(messages.length > 1 || psir) && (
              <button
                id="reset-session-btn"
                type="button"
                className="btn btn-outlined btn-sm"
                onClick={onResetSession}
                disabled={Boolean(busyStage)}
                title="Mulai sesi percakapan optimasi baru"
              >
                <RotateCcw size={13} aria-hidden="true" />
                <span>Sesi Baru</span>
              </button>
            )}
          </div>
        </div>

        {/* Continuous Message Feed */}
        <div className="chat-feed scroller" role="log" aria-live="polite" aria-label="Riwayat percakapan">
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

                {/* Guardrail or API Error Card */}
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
                        Lanjut ke Chat Optimasi
                      </button>
                    </div>
                  </div>
                )}

                {/* Inline PSVE Verification & Confirmation Card (No Step Jumping!) */}
                {msg.psveDraft && (
                  <InlineConfirmationCard
                    draft={msg.psveDraft}
                    isLatestDraft={msg.psveDraft.draftId === latestDraftId}
                    isLocked={isLocked}
                    busyStage={busyStage}
                    defaultApprover={defaultApprover}
                    onChangeDefaultApprover={onChangeDefaultApprover}
                    onConfirm={onConfirmSpecification}
                    onOpenPsveStudio={onOpenPsveStudio}
                  />
                )}

                {/* 3-Hash Confirmation Receipt Card */}
                {msg.confirmationReceipt && (
                  <div className="chat-artifact-box">
                    <div className="row-between">
                      <span className="chip chip-success">
                        <CheckCircle2 size={13} aria-hidden="true" />
                        Terkunci 3-Hash ({msg.confirmationReceipt.gateAction})
                      </span>
                      <span className="mono" style={{ fontSize: '0.74rem', color: 'var(--md-on-surface-muted)' }}>
                        Approver: {msg.confirmationReceipt.confirmedBy}
                      </span>
                    </div>
                    <details className="mwg-details">
                      <summary>Lihat Digest SHA-256 Konfirmasi</summary>
                      <div className="mwg-details-body stack-sm" style={{ gap: '0.3rem' }}>
                        <div className="hash-row">
                          <span>psir_sha256</span>
                          <span className="hash-value">{msg.confirmationReceipt.psirSha256.slice(0, 28)}…</span>
                        </div>
                        <div className="hash-row">
                          <span>confirmation_sha256</span>
                          <span className="hash-value">{msg.confirmationReceipt.confirmationSha256.slice(0, 28)}…</span>
                        </div>
                      </div>
                    </details>
                    {isLocked && !solveResponse && (
                      <div className="row-between">
                        <span style={{ fontSize: '0.78rem', color: 'var(--md-on-surface-muted)' }}>
                          Siap menjalankan generasi MIR + bukti formal MMVE (Z3) + HiGHS.
                        </span>
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          disabled={Boolean(busyStage)}
                          onClick={onRunGenerateAndSolve}
                        >
                          <Play size={13} aria-hidden="true" />
                          <span>{busyStage === 'solve' ? 'Memproses Z3 & HiGHS…' : 'Jalankan MMVE & HiGHS'}</span>
                        </button>
                      </div>
                    )}
                  </div>
                )}

                {/* Revision Summary Card */}
                {msg.revisionSummary && (
                  <div className="chat-artifact-box">
                    <div className="row-between">
                      <span className="chip chip-warning mono">
                        Revisi v{msg.revisionSummary.newRevision} · baseline = draft
                      </span>
                      <span style={{ fontSize: '0.78rem', color: 'var(--md-on-surface-muted)' }}>
                        Konfirmasi sebelumnya dibatalkan otomatis (fail-closed).
                      </span>
                    </div>
                  </div>
                )}

                {/* Full HiGHS Optimal Solution Card right inside Chat! */}
                {msg.solveResult && (
                  <div className="chat-artifact-box stack-sm">
                    <div className="row-between">
                      <div className="row-gap" style={{ gap: '0.4rem' }}>
                        <span
                          className={`chip ${
                            msg.solveResult.solverStatus === 'OPTIMAL' ? 'chip-success' : 'chip-warning'
                          }`}
                        >
                          HiGHS: {msg.solveResult.solverStatus}
                        </span>
                        <span className="chip chip-success">
                          MMVE: {msg.solveResult.generationStatus}
                        </span>
                        <span className="chip chip-neutral mono">
                          {msg.solveResult.solveTimeMs.toFixed(1)} ms
                        </span>
                      </div>
                      <button
                        type="button"
                        className="btn btn-tonal btn-sm"
                        onClick={onDownloadCertificate}
                      >
                        <Download size={13} aria-hidden="true" />
                        <span>Unduh Sertifikat JSON</span>
                      </button>
                    </div>

                    <div className="row-between" style={{ paddingBlock: '0.25rem' }}>
                      <div>
                        <div style={{ fontSize: '0.74rem', color: 'var(--md-on-surface-muted)' }}>
                          Nilai Objektif Optimal
                        </div>
                        <div
                          className="mono tnum"
                          style={{ fontSize: '1.25rem', fontWeight: 700, fontFamily: 'var(--font-display)' }}
                        >
                          {msg.solveResult.objectiveValue !== null
                            ? msg.solveResult.objectiveValue.toLocaleString('id-ID')
                            : '— (Infeasible)'}
                        </div>
                      </div>
                      <div style={{ textAlign: 'end' }}>
                        <div style={{ fontSize: '0.74rem', color: 'var(--md-on-surface-muted)' }}>
                          Solution Verifier
                        </div>
                        <span className="chip chip-success">{msg.solveResult.verificationStatus}</span>
                      </div>
                    </div>

                    {Object.keys(msg.solveResult.primalValues).length > 0 && (
                      <div
                        className="table-wrap scroller"
                        tabIndex={0}
                        role="region"
                        aria-label="Tabel nilai variabel keputusan optimal"
                      >
                        <table className="data-table">
                          <thead>
                            <tr>
                              <th>Variabel Keputusan</th>
                              <th>Nilai Optimal</th>
                            </tr>
                          </thead>
                          <tbody>
                            {Object.entries(msg.solveResult.primalValues).map(([k, v]) => (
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

                    <div style={{ fontSize: '0.76rem', color: 'var(--md-on-surface-muted)' }}>
                      {msg.solveResult.summary} ({msg.solveResult.attemptsUsed} percobaan MIR ·{' '}
                      {msg.solveResult.tokensUsed.toLocaleString('id-ID')} token). Anda bisa langsung
                      mengajukan perubahan skenario di chat bawah.
                    </div>
                  </div>
                )}
              </div>
            </div>
          ))}

          {busyStage && (
            <div className="chat-msg assistant">
              <div className="chat-msg-meta">
                <span>OR-LLM Assistant</span>
              </div>
              <div className="chat-bubble" role="status">
                {busyStage === 'extract'
                  ? 'Mengekstrak spesifikasi PSIR & menjalankan verifikasi deterministik PSV-01..PSV-10…'
                  : busyStage === 'confirm'
                    ? 'Memverifikasi kelengkapan konfirmasi & mengunci 3-hash SHA-256…'
                    : busyStage === 'solve'
                      ? 'Menjalankan Zero-Data-Exposure Privacy Proxy → Generasi MIR → Bukti Formal MMVE (Z3) → HiGHS Solver…'
                      : busyStage === 'brainstorm'
                        ? 'Menyusun framing model optimasi…'
                        : 'Memproses permintaan…'}
              </div>
            </div>
          )}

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

            {promptMode === 'extract' && hasActiveContext && (
              <span className="chip chip-neutral" style={{ fontSize: '0.72rem' }}>
                Konteks chat aktif · ketik klarifikasi atau ubahan langsung
              </span>
            )}
          </div>

          <div className="composer-shell">
            <label htmlFor="prompt-composer-textarea" className="visually-hidden">
              Tulis pesan atau kebutuhan optimasi
            </label>
            <textarea
              id="prompt-composer-textarea"
              className="composer-input scroller"
              value={draftText}
              onChange={(e) => onChangeDraftText(e.target.value)}
              onKeyDown={handleTextareaKeyDown}
              placeholder={
                promptMode === 'brainstorm'
                  ? 'Ceritakan masalah operasional/bisnis Anda untuk dibantu framing LP/IP/MILP…'
                  : promptMode === 'revise'
                    ? `Tulis pernyataan revisi baru untuk ${effectiveReqId || 'aturan PSIR'}…`
                    : hasActiveContext
                      ? 'Ketik klarifikasi, jawaban domain, atau perubahan angka/kendala untuk melanjutkan percakapan…'
                      : 'Ceritakan masalah optimasi Anda (produk/keputusan, kapasitas/kendala, satuan, tujuan)…'
              }
            />
            <button
              id="send-prompt-btn"
              type="submit"
              className="send-circle-btn"
              disabled={Boolean(busyStage) || !draftText.trim()}
              aria-label="Kirim pesan"
              title="Kirim pesan (Enter)"
            >
              <Send size={17} aria-hidden="true" />
            </button>
          </div>

          <div className="row-between" style={{ fontSize: '0.74rem', color: 'var(--md-on-surface-muted)' }}>
            <span>
              <kbd className="mono">Enter</kbd> kirim · <kbd className="mono">Shift+Enter</kbd> baris baru ·
              Konfirmasi &amp; solver berjalan langsung di dalam utas chat.
            </span>
          </div>
        </form>
      </div>

      {/* Right: Compact Live Verification Pipeline Rail */}
      <aside className="pipeline-rail" aria-label="Status pipeline verifikasi aktif">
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
                  : psveReport?.gate.specification_validation === 'INCONCLUSIVE'
                    ? 'chip-warning'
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
                isLocked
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
            <span>5. HiGHS + Verifier</span>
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

          <div className="divider" style={{ marginBlock: '0.35rem' }} />

          <label
            style={{
              display: 'flex',
              alignItems: 'flex-start',
              gap: '0.5rem',
              fontSize: '0.78rem',
              color: 'var(--md-on-surface-variant)',
              cursor: 'pointer',
            }}
          >
            <input
              id="rail-privacy-toggle"
              type="checkbox"
              checked={privacyEnabled}
              onChange={(e) => onTogglePrivacy(e.target.checked)}
              style={{ marginBlockStart: 2 }}
            />
            <span>
              <strong>Zero-Data-Exposure Privacy Proxy</strong> aktif saat generasi model MIR
            </span>
          </label>

          <div className="stack-sm" style={{ gap: '0.45rem', marginBlockStart: '0.25rem' }}>
            {isLocked && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                style={{ inlineSize: '100%' }}
                disabled={Boolean(busyStage)}
                onClick={onRunGenerateAndSolve}
              >
                <Play size={14} aria-hidden="true" />
                <span>{solveResponse ? 'Jalankan Ulang MMVE & HiGHS' : 'Jalankan MMVE & HiGHS'}</span>
              </button>
            )}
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
              <span>Audit Wire Privacy Proxy</span>
            </button>
            {solveResponse?.solve && (
              <button
                type="button"
                className="btn btn-tonal btn-sm"
                style={{ inlineSize: '100%' }}
                onClick={onDownloadCertificate}
              >
                <Download size={14} aria-hidden="true" />
                <span>Unduh Sertifikat JSON</span>
              </button>
            )}
          </div>
        </div>

        <div className="surface-card stack-sm" style={{ paddingBlock: '0.9rem', paddingInline: '1.05rem' }}>
          <strong style={{ fontSize: '0.825rem' }}>Alur Verifikasi Fail-Closed</strong>
          <ul
            style={{
              margin: 0,
              paddingInlineStart: '1.1rem',
              fontSize: '0.77rem',
              color: 'var(--md-on-surface-variant)',
            }}
          >
            <li>
              <strong>PSVE:</strong> validasi keterlacakan teks, angka, satuan &amp; Z3 sebelum dikunci.
            </li>
            <li>
              <strong>MMVE (Z3):</strong> bukti ekuivalensi formal model MIR terhadap PSIR terkunci.
            </li>
            <li>
              <strong>HiGHS Verifier:</strong> verifikasi independen terhadap solusi optimal.
            </li>
          </ul>
        </div>
      </aside>
    </div>
  );
}
