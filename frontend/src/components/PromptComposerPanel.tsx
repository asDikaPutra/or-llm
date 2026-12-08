import { useRef, useState } from 'react';
import {
  ArrowRight,
  Compass,
  Edit3,
  FileSearch,
  Lock,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import type {
  ChatMessage,
  ConnectionMode,
  GenerateAndSolveResponse,
  PSVEConfirmedHandoff,
  PSVEReport,
  PromptMode,
} from '../types/mmve';
import { DEMO_SCENARIOS, type DemoScenarioPreset } from '../data/demoScenarios';

interface PromptComposerPanelProps {
  mode: ConnectionMode;
  promptMode: PromptMode;
  onChangePromptMode: (m: PromptMode) => void;
  messages: ChatMessage[];
  draftText: string;
  onChangeDraftText: (t: string) => void;
  selectedPresetId: DemoScenarioPreset['id'];
  onSelectPreset: (id: DemoScenarioPreset['id']) => void;
  provider: 'gemini' | 'openai' | 'anthropic' | 'ollama' | 'mock';
  onChangeProvider: (p: 'gemini' | 'openai' | 'anthropic' | 'ollama' | 'mock') => void;
  modelName: string;
  onChangeModelName: (m: string) => void;
  psir: Record<string, unknown> | null;
  psveReport: PSVEReport | null;
  handoff: PSVEConfirmedHandoff | null;
  solveResponse: GenerateAndSolveResponse | null;
  busyStage: string | null;
  onSubmitPrompt: (text: string, overrideMode?: PromptMode, targetReqId?: string) => void;
  onGoToStep: (step: 1 | 2 | 3 | 4) => void;
  onOpenPsveStudio: () => void;
  onOpenPrivacyTab: () => void;
}

const QUICK_STARTERS: Array<{
  id: string;
  label: string;
  mode: PromptMode;
  presetId?: DemoScenarioPreset['id'];
  text: string;
}> = [
  {
    id: 'q-pe01',
    label: 'PE01 · LP Produksi 2 Produk',
    mode: 'extract',
    presetId: 'PE01',
    text: DEMO_SCENARIOS[0].userRequirements,
  },
  {
    id: 'q-pe02',
    label: 'PE02 · Tahun 1998 + 500g → ½ kg',
    mode: 'extract',
    presetId: 'PE02',
    text: DEMO_SCENARIOS[1].userRequirements,
  },
  {
    id: 'q-pe03',
    label: 'PE03/P14 · Kontradiksi Bisnis (MUS)',
    mode: 'extract',
    presetId: 'PE03',
    text: DEMO_SCENARIOS[2].userRequirements,
  },
  {
    id: 'q-pe04',
    label: 'PE04/P16 · Domain Ambigu',
    mode: 'extract',
    presetId: 'PE04',
    text: DEMO_SCENARIOS[3].userRequirements,
  },
  {
    id: 'q-brainstorm',
    label: 'Brainstorm · Lokasi Gudang & Armada',
    mode: 'brainstorm',
    text: 'Kami ingin memilih gudang regional mana yang perlu dibuka (biaya sewa tetap per bulan) serta alokasi pengiriman ke 12 toko agar total biaya sewa dan ongkos kirim minimal.',
  },
  {
    id: 'q-guardrail',
    label: 'Uji Guardrail · Nonlinear A*B',
    mode: 'extract',
    text: 'Maksimalkan 40000*A + 30000*B dengan kendala interaksi nonlinear kuadratik A * B <= 500 dan kapasitas mesin 2*A + B <= 100.',
  },
];

export function PromptComposerPanel({
  mode,
  promptMode,
  onChangePromptMode,
  messages,
  draftText,
  onChangeDraftText,
  selectedPresetId,
  onSelectPreset,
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
  onGoToStep,
  onOpenPsveStudio,
  onOpenPrivacyTab,
}: PromptComposerPanelProps) {
  const [reviseReqId, setReviseReqId] = useState<string>('R-MACH');
  const feedEndRef = useRef<HTMLDivElement | null>(null);

  const reqIds = Array.isArray(psir?.requirements)
    ? (psir.requirements as Array<Record<string, unknown>>)
        .map((r) => String(r.id ?? ''))
        .filter(Boolean)
    : [];

  const effectiveReqId = reqIds.includes(reviseReqId) ? reviseReqId : (reqIds[0] ?? 'R-MACH');

  const handleSend = () => {
    const trimmed = draftText.trim();
    if (!trimmed || busyStage) return;
    onSubmitPrompt(trimmed, promptMode, promptMode === 'revise' ? effectiveReqId : undefined);
    setTimeout(() => feedEndRef.current?.scrollIntoView({ behavior: 'smooth' }), 60);
  };

  return (
    <div className="prompt-studio-grid">
      {/* Left: Conversational Prompt Workspace */}
      <div className="chat-card" aria-label="Ruang interaksi prompt optimasi">
        <div className="chat-header">
          <div className="row-gap">
            <strong style={{ fontSize: 14.5, fontFamily: 'var(--font-display)' }}>
              Prompt Studio — Diskusi &amp; Ekstraksi Kebutuhan
            </strong>
            <span className="chip chip-primary">Pre-LLM Guardrails Aktif</span>
          </div>

          <div className="subtabs" role="tablist" aria-label="Mode prompt" style={{ marginBottom: 0 }}>
            <button
              id="prompt-mode-extract"
              type="button"
              role="tab"
              aria-selected={promptMode === 'extract'}
              className={`subtab ${promptMode === 'extract' ? 'active' : ''}`}
              onClick={() => onChangePromptMode('extract')}
            >
              <Sparkles size={12} style={{ marginRight: 4, verticalAlign: '-1px' }} />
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
              <Compass size={12} style={{ marginRight: 4, verticalAlign: '-1px' }} />
              Brainstorm OR
            </button>
            <button
              id="prompt-mode-revise"
              type="button"
              role="tab"
              aria-selected={promptMode === 'revise'}
              className={`subtab ${promptMode === 'revise' ? 'active' : ''}`}
              onClick={() => onChangePromptMode('revise')}
              disabled={!psir}
            >
              <Edit3 size={12} style={{ marginRight: 4, verticalAlign: '-1px' }} />
              Revisi PSIR
            </button>
          </div>
        </div>

        {/* Message Feed */}
        <div className="chat-feed" role="log" aria-live="polite">
          {messages.map((msg) => (
            <div key={msg.id} className={`chat-msg ${msg.role}`}>
              <div className="chat-msg-meta">
                <span>{msg.role === 'user' ? 'Anda' : 'OR-LLM Assistant'}</span>
                <span>·</span>
                <span className="mono">{msg.timestamp.slice(11, 19)}</span>
                {msg.mode !== 'system' && (
                  <span className="chip chip-neutral" style={{ fontSize: 10, padding: '1px 6px' }}>
                    {msg.mode}
                  </span>
                )}
              </div>

              <div className="chat-bubble">
                <div>{msg.text}</div>

                {/* Guardrail Blocked Card */}
                {msg.guardrailBlocked && (
                  <div className="alert-banner error" style={{ marginTop: 10, marginBottom: 0 }}>
                    <ShieldAlert size={16} style={{ flexShrink: 0, marginTop: 2 }} />
                    <div>
                      <strong className="mono">{msg.guardrailBlocked.code}</strong>
                      <div style={{ marginTop: 2 }}>{msg.guardrailBlocked.message}</div>
                    </div>
                  </div>
                )}

                {/* Brainstorm Framing Card */}
                {msg.brainstorm && (
                  <div className="chat-artifact-box">
                    <div className="row-between">
                      <strong style={{ fontSize: 13 }}>Framing Masalah Optimasi</strong>
                      <span className="chip chip-primary mono">
                        Kelas Model: {msg.brainstorm.recommended_model_class}
                      </span>
                    </div>
                    <div style={{ fontSize: 12.5 }}>{msg.brainstorm.problem_framing}</div>
                    <div style={{ fontSize: 12.5 }}>
                      <strong>Kandidat Keputusan:</strong> {msg.brainstorm.candidate_decisions.join('; ')}
                    </div>
                    <div style={{ fontSize: 12.5 }}>
                      <strong>Kandidat Kendala:</strong>
                      <ul style={{ margin: '4px 0 0 18px', padding: 0 }}>
                        {msg.brainstorm.candidate_constraints.map((c, i) => (
                          <li key={i}>{c}</li>
                        ))}
                      </ul>
                    </div>
                    <div style={{ fontSize: 12.5 }}>
                      <strong>Pertanyaan Klarifikasi:</strong>
                      <ul style={{ margin: '4px 0 0 18px', padding: 0 }}>
                        {msg.brainstorm.clarifying_questions.map((q, i) => (
                          <li key={i}>{q}</li>
                        ))}
                      </ul>
                    </div>
                    <div className="row-between" style={{ marginTop: 4 }}>
                      <span style={{ fontSize: 11.5, color: 'var(--md-on-surface-muted)' }}>
                        {msg.brainstorm.scope_notes}
                      </span>
                      <button
                        type="button"
                        className="btn btn-tonal btn-sm"
                        onClick={() => {
                          onChangePromptMode('extract');
                          onChangeDraftText(DEMO_SCENARIOS[0].userRequirements);
                        }}
                      >
                        Lanjut Ekstraksi PSVE
                      </button>
                    </div>
                  </div>
                )}

                {/* PSVE Extraction Result Card */}
                {msg.psveSummary && (
                  <div className="chat-artifact-box">
                    <div className="row-between">
                      <strong className="mono" style={{ fontSize: 12.5 }}>
                        {msg.psveSummary.problemId}
                      </strong>
                      <div className="row-gap" style={{ gap: 6 }}>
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
                              : 'chip-success'
                          }`}
                        >
                          Z3: {msg.psveSummary.feasibility}
                        </span>
                      </div>
                    </div>

                    {msg.psveSummary.conflictMus && msg.psveSummary.conflictMus.length > 0 && (
                      <div style={{ fontSize: 12.5, color: 'var(--md-error-ink)' }}>
                        <strong>Konflik MUS terverifikasi:</strong>{' '}
                        <span className="mono">{msg.psveSummary.conflictMus.join(' ∩ ')}</span> — perlu
                        pengakuan sadar di Tahap 2.
                      </div>
                    )}

                    {msg.psveSummary.openQuestionsCount && msg.psveSummary.openQuestionsCount > 0 ? (
                      <div style={{ fontSize: 12.5, color: 'var(--md-warning-ink)' }}>
                        <strong>PSV-08:</strong> {msg.psveSummary.openQuestionsCount} pertanyaan ambiguitas
                        wajib dijawab sebelum penguncian 3-hash.
                      </div>
                    ) : null}

                    <div className="row-between" style={{ marginTop: 2 }}>
                      <span style={{ fontSize: 11.5, color: 'var(--md-on-surface-muted)' }}>
                        {msg.psveSummary.attemptsUsed} percobaan PSVE · Gate: {msg.psveSummary.gateAction}
                      </span>
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        onClick={() => onGoToStep(2)}
                      >
                        <span>Tinjau &amp; Kunci 3-Hash</span>
                        <ArrowRight size={13} />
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

        {/* Bottom Prompt Composer */}
        <div className="composer-area">
          <div className="preset-row" style={{ marginBottom: 0 }}>
            {QUICK_STARTERS.map((q) => (
              <button
                key={q.id}
                id={`starter-${q.id}`}
                type="button"
                className={`preset-btn ${
                  q.presetId && selectedPresetId === q.presetId && promptMode === q.mode ? 'active' : ''
                }`}
                onClick={() => {
                  if (q.presetId) onSelectPreset(q.presetId);
                  onChangePromptMode(q.mode);
                  onChangeDraftText(q.text);
                }}
              >
                {q.label}
              </button>
            ))}
          </div>

          {promptMode === 'revise' && reqIds.length > 0 && (
            <div className="row-gap" style={{ fontSize: 12.5 }}>
              <label htmlFor="revise-req-select" style={{ fontWeight: 600, color: 'var(--md-on-surface-variant)' }}>
                Target Aturan PSIR yang Direvisi:
              </label>
              <select
                id="revise-req-select"
                className="select mono"
                style={{ width: 'auto', padding: '5px 10px' }}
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

          {mode === 'live' && (
            <div className="row-gap" style={{ fontSize: 12 }}>
              <select
                aria-label="Provider LLM"
                className="select"
                style={{ width: 'auto', padding: '5px 10px', fontSize: 12 }}
                value={provider}
                onChange={(e) => onChangeProvider(e.target.value as typeof provider)}
              >
                <option value="gemini">Google AI Studio (Gemini)</option>
                <option value="openai">OpenAI</option>
                <option value="anthropic">Anthropic</option>
                <option value="ollama">Ollama (Lokal)</option>
                <option value="mock">Mock Server</option>
              </select>
              <input
                aria-label="Nama model LLM"
                className="input mono"
                style={{ width: 220, padding: '5px 10px', fontSize: 12 }}
                value={modelName}
                onChange={(e) => onChangeModelName(e.target.value)}
                placeholder="gemini-3.5-flash-lite"
              />
            </div>
          )}

          <div className="composer-shell">
            <textarea
              id="prompt-composer-textarea"
              className="composer-input"
              value={draftText}
              onChange={(e) => onChangeDraftText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                  handleSend();
                }
              }}
              placeholder={
                promptMode === 'brainstorm'
                  ? 'Ceritakan masalah operasional/bisnis Anda untuk dibantu framing LP/IP/MILP… (Enter untuk kirim)'
                  : promptMode === 'revise'
                    ? `Tulis pernyataan revisi baru untuk ${effectiveReqId} (akan reset konfirmasi ke draft)…`
                    : 'Tulis kebutuhan optimasi dalam Bahasa Indonesia/Inggris (produk, kapasitas, domain, tujuan)… (Enter untuk kirim)'
              }
            />
            <button
              id="send-prompt-btn"
              type="button"
              className="send-circle-btn"
              disabled={Boolean(busyStage) || !draftText.trim()}
              onClick={handleSend}
              aria-label="Kirim prompt"
              title="Kirim prompt (Enter)"
            >
              <Send size={17} />
            </button>
          </div>

          <div className="row-between" style={{ fontSize: 11.5, color: 'var(--md-on-surface-muted)' }}>
            <span>
              Tekan <kbd className="mono">Enter</kbd> untuk kirim · <kbd className="mono">Shift+Enter</kbd> baris baru.
              LLM tidak pernah boleh mengonfirmasi spesifikasinya sendiri.
            </span>
            {busyStage && <span className="chip chip-primary">Memproses ({busyStage})…</span>}
          </div>
        </div>
      </div>

      {/* Right: Live Verification Pipeline Snapshot Rail */}
      <aside className="pipeline-rail" aria-label="Ringkasan status verifikasi saat ini">
        <div className="surface-card stack-sm">
          <div className="row-between">
            <strong style={{ fontSize: 14, fontFamily: 'var(--font-display)' }}>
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
                    : 'chip-warning'
              }`}
            >
              {psveReport?.gate.user_confirmation ?? 'PENDING'}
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

          <div className="divider" style={{ margin: '6px 0' }} />

          <div className="stack-sm" style={{ gap: 8 }}>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              style={{ width: '100%' }}
              disabled={!psveReport}
              onClick={() => onGoToStep(2)}
            >
              <ShieldCheck size={14} />
              <span>Buka Tahap 2 · PSVE &amp; Kunci 3-Hash</span>
            </button>
            <button
              type="button"
              className="btn btn-outlined btn-sm"
              style={{ width: '100%' }}
              disabled={!psveReport}
              onClick={onOpenPsveStudio}
            >
              <FileSearch size={14} />
              <span>Inspeksi Span di PSVE Studio</span>
            </button>
            <button
              type="button"
              className="btn btn-outlined btn-sm"
              style={{ width: '100%' }}
              disabled={!psir}
              onClick={onOpenPrivacyTab}
            >
              <Lock size={14} />
              <span>Cek Zero-Data-Exposure Privacy</span>
            </button>
          </div>
        </div>

        <div className="surface-card stack-sm" style={{ padding: '16px 18px' }}>
          <strong style={{ fontSize: 13 }}>3 Lapisan Verifikasi Independen</strong>
          <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12.5, color: 'var(--md-on-surface-variant)' }}>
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
