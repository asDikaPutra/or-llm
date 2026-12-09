import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import {
  CheckCircle2,
  Compass,
  Edit3,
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
import type { ApiClientConfig } from '../services/apiClient';
import { InlineConfirmationCard } from './InlineConfirmationCard';
import { PipelineMilestoneBar } from './PipelineMilestoneBar';
import { SolutionProofCard } from './SolutionProofCard';

interface PromptComposerPanelProps {
  apiConfig: ApiClientConfig;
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
  apiConfig,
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
    <div className="prompt-studio-stack">
      {/* Top: Horizontal Color-Coded Verification Pipeline Milestone Bar */}
      <PipelineMilestoneBar
        psir={psir}
        psveReport={psveReport}
        handoff={handoff}
        solveResponse={solveResponse}
        busyStage={busyStage}
        privacyEnabled={privacyEnabled}
        onTogglePrivacy={onTogglePrivacy}
        onRunGenerateAndSolve={onRunGenerateAndSolve}
        onOpenPsveStudio={onOpenPsveStudio}
        onOpenPrivacyTab={onOpenPrivacyTab}
        onDownloadCertificate={onDownloadCertificate}
      />

      {/* Main: Full-Width Flowing Conversational Workspace */}
      <div className="chat-card" aria-label="Ruang percakapan optimasi">
        <div className="chat-header">
          <div className="row-gap">
            <h1 style={{ margin: 0, fontSize: '1.05rem', fontFamily: 'var(--font-display)', fontWeight: 700 }}>
              Chat Optimasi
            </h1>
            <span className="chip chip-primary">Pemeriksaan Otomatis</span>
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
                Tanya &amp; Hitung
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
                Diskusi Masalah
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
                Ubah Aturan
              </button>
            </div>

            {(messages.length > 1 || psir) && (
              <button
                id="reset-session-btn"
                type="button"
                className="btn btn-outlined btn-sm"
                onClick={onResetSession}
                disabled={Boolean(busyStage)}
                title="Mulai percakapan baru"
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
                <span>{msg.role === 'user' ? 'Anda' : 'Asisten Optimasi'}</span>
                <span aria-hidden="true">·</span>
                <span className="mono">{msg.timestamp.slice(11, 19)}</span>
                {msg.mode !== 'system' && (
                  <span className="chip chip-neutral" style={{ fontSize: '0.68rem', paddingBlock: 1, paddingInline: 6 }}>
                    {msg.mode === 'extract'
                      ? 'Hitung'
                      : msg.mode === 'brainstorm'
                        ? 'Diskusi'
                        : 'Ubah Aturan'}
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
                      <strong>Perlu Perhatian</strong>
                      <div style={{ marginBlockStart: 2 }}>{msg.guardrailBlocked.message}</div>
                    </div>
                  </div>
                )}

                {/* Brainstorm Framing Card */}
                {msg.brainstorm && (
                  <div className="chat-artifact-box">
                    <div className="row-between">
                      <strong style={{ fontSize: '0.84rem' }}>Ringkasan Rencana Optimasi</strong>
                      <span className="chip chip-primary">
                        Siap Diformulasikan
                      </span>
                    </div>
                    <div style={{ fontSize: '0.82rem' }}>{msg.brainstorm.problem_framing}</div>
                    {msg.brainstorm.candidate_decisions.length > 0 && (
                      <div style={{ fontSize: '0.82rem' }}>
                        <strong>Hal yang Perlu Diputuskan:</strong> {msg.brainstorm.candidate_decisions.join('; ')}
                      </div>
                    )}
                    {msg.brainstorm.candidate_constraints.length > 0 && (
                      <div style={{ fontSize: '0.82rem' }}>
                        <strong>Batasan Utama:</strong>
                        <ul style={{ marginBlock: '0.25rem 0', marginInline: '1.125rem 0', padding: 0 }}>
                          {msg.brainstorm.candidate_constraints.map((c, i) => (
                            <li key={i}>{c}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {msg.brainstorm.clarifying_questions.length > 0 && (
                      <div style={{ fontSize: '0.82rem' }}>
                        <strong>Pertanyaan Pendukung:</strong>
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
                        Lanjut Hitung Sekarang
                      </button>
                    </div>
                  </div>
                )}

                {/* Inline Confirmation Card */}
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

                {/* Approval Receipt Card */}
                {msg.confirmationReceipt && (
                  <div className="chat-artifact-box">
                    <div className="row-between">
                      <span className="chip chip-success">
                        <CheckCircle2 size={13} aria-hidden="true" />
                        Persetujuan Tersimpan
                      </span>
                      <span style={{ fontSize: '0.74rem', color: 'var(--md-on-surface-muted)' }}>
                        Disetujui oleh: <strong>{msg.confirmationReceipt.confirmedBy}</strong>
                      </span>
                    </div>
                    <details className="mwg-details">
                      <summary>Lihat Kode Bukti Persetujuan</summary>
                      <div className="mwg-details-body stack-sm" style={{ gap: '0.3rem' }}>
                        <div className="hash-row">
                          <span>Kode Aturan</span>
                          <span className="hash-value">{msg.confirmationReceipt.psirSha256.slice(0, 28)}…</span>
                        </div>
                        <div className="hash-row">
                          <span>Kode Persetujuan</span>
                          <span className="hash-value">{msg.confirmationReceipt.confirmationSha256.slice(0, 28)}…</span>
                        </div>
                      </div>
                    </details>
                    {isLocked && !solveResponse && (
                      <div className="row-between">
                        <span style={{ fontSize: '0.78rem', color: 'var(--md-on-surface-muted)' }}>
                          Aturan sudah disetujui dan siap dihitung untuk mencari keputusan terbaik.
                        </span>
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          disabled={Boolean(busyStage)}
                          onClick={onRunGenerateAndSolve}
                        >
                          <Play size={13} aria-hidden="true" />
                          <span>{busyStage === 'solve' ? 'Menghitung Hasil…' : 'Hitung Hasil Optimal'}</span>
                        </button>
                      </div>
                    )}
                  </div>
                )}

                {/* Revision Summary Card */}
                {msg.revisionSummary && (
                  <div className="chat-artifact-box">
                    <div className="row-between">
                      <span className="chip chip-warning">
                        Pembaruan Versi {msg.revisionSummary.newRevision}
                      </span>
                      <span style={{ fontSize: '0.78rem', color: 'var(--md-on-surface-muted)' }}>
                        Karena ada perubahan, persetujuan sebelumnya perlu dikonfirmasi ulang.
                      </span>
                    </div>
                  </div>
                )}

                {/* Optimal Solution & Scenario Simulator Card */}
                {msg.solveResult && (
                  <SolutionProofCard
                    solveResult={msg.solveResult}
                    apiConfig={apiConfig}
                    onDownloadCertificate={onDownloadCertificate}
                  />
                )}
              </div>
            </div>
          ))}

          {busyStage && (
            <div className="chat-msg assistant">
              <div className="chat-msg-meta">
                <span>Asisten Optimasi</span>
              </div>
              <div className="chat-bubble" role="status">
                {busyStage === 'extract'
                  ? 'Sedang membaca kebutuhan Anda dan memeriksa kecocokan semua angka serta aturan…'
                  : busyStage === 'confirm'
                    ? 'Sedang menyimpan persetujuan Anda…'
                    : busyStage === 'solve'
                      ? 'Sedang menghitung keputusan terbaik dan memeriksa keakuratan setiap batasan…'
                      : busyStage === 'brainstorm'
                        ? 'Sedang merangkum gambaran masalah Anda…'
                        : 'Sedang memproses permintaan Anda…'}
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
                Layanan AI
              </label>
              <select
                id="llm-provider-select"
                className="select select-inline"
                value={provider}
                onChange={(e) => onChangeProvider(e.target.value as LLMProvider)}
              >
                <option value="gemini">Google Gemini</option>
                <option value="openai">OpenAI</option>
                <option value="anthropic">Anthropic</option>
                <option value="ollama">AI Lokal (Ollama)</option>
              </select>

              <label htmlFor="llm-model-input" className="visually-hidden">
                Model AI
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
                  Pilih Aturan:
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
                Percakapan aktif · ketik perubahan atau tambahan langsung di sini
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
                  ? 'Ceritakan masalah bisnis atau operasional Anda untuk didiskusikan bersama…'
                  : promptMode === 'revise'
                    ? 'Tulis bunyi aturan yang baru untuk menggantikan aturan terpilih…'
                    : hasActiveContext
                      ? 'Ketik penjelasan tambahan, jawaban, atau perubahan angka untuk melanjutkan…'
                      : 'Ceritakan kebutuhan Anda (produk/kegiatan, batas kapasitas/biaya, satuan, dan target yang ingin dicapai)…'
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
              Tekan <kbd className="mono">Enter</kbd> untuk mengirim · <kbd className="mono">Shift+Enter</kbd> untuk baris baru.
            </span>
          </div>
        </form>
      </div>
    </div>
  );
}
