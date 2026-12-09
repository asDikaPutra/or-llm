import { useState, type FormEvent } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  FileSearch,
  Lock,
  Play,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import type { ChatMessage, ConfirmationSubmitPayload, ManualReviewOverride } from '../types/mmve';

type PsveDraftPayload = NonNullable<ChatMessage['psveDraft']>;

interface InlineConfirmationCardProps {
  draft: PsveDraftPayload;
  isLatestDraft: boolean;
  isLocked: boolean;
  busyStage: string | null;
  defaultApprover: string;
  onChangeDefaultApprover: (name: string) => void;
  onConfirm: (payload: ConfirmationSubmitPayload) => void;
  onOpenPsveStudio: () => void;
}

function chipTone(val: string): string {
  if (val === 'PASSED' || val === 'FEASIBLE' || val === 'BOUNDED' || val === 'CONFIRMED') {
    return 'chip-success';
  }
  if (val === 'FAILED' || val === 'INFEASIBLE' || val === 'UNSUPPORTED' || val === 'INVALIDATED') {
    return 'chip-error';
  }
  if (val === 'INCONCLUSIVE' || val === 'UNBOUNDED' || val === 'PENDING') {
    return 'chip-warning';
  }
  return 'chip-neutral';
}

export function InlineConfirmationCard({
  draft,
  isLatestDraft,
  isLocked,
  busyStage,
  defaultApprover,
  onChangeDefaultApprover,
  onConfirm,
  onOpenPsveStudio,
}: InlineConfirmationCardProps) {
  const [approver, setApprover] = useState(defaultApprover.trim() || 'Operator');
  const [approverTouched, setApproverTouched] = useState(false);

  const [checkedAssumptions, setCheckedAssumptions] = useState<Record<string, boolean>>({});
  const [questionAnswers, setQuestionAnswers] = useState<Record<string, string>>({});
  const [touchedQuestions, setTouchedQuestions] = useState<Record<string, boolean>>({});

  const [ackInfeasible, setAckInfeasible] = useState(false);
  const [ackInfeasibleNote, setAckInfeasibleNote] = useState(
    'Konflik kendala (MUS) telah ditinjau dan diakui sebagai kondisi bisnis.',
  );
  const [ackUnbounded, setAckUnbounded] = useState(false);
  const [ackUnboundedNote, setAckUnboundedNote] = useState(
    'Status UNBOUNDED telah ditinjau dan diakui oleh approver.',
  );

  const [checkedOverrides, setCheckedOverrides] = useState<Record<string, boolean>>({});
  const [overrideNotes, setOverrideNotes] = useState<Record<string, string>>({});
  const [validationNotice, setValidationNotice] = useState<string | null>(null);

  const canConfirmSpec =
    draft.specValidation === 'PASSED' || draft.specValidation === 'INCONCLUSIVE';

  const submitConfirmation = (autoSolve: boolean) => {
    setValidationNotice(null);
    setApproverTouched(true);

    const trimmedApprover = approver.trim();
    if (!trimmedApprover) {
      setValidationNotice('Isi nama atau ID approver terlebih dahulu.');
      document.getElementById(`inline-approver-${draft.draftId}`)?.focus();
      return;
    }

    // Verify all unresolved questions answered
    const nextTouched: Record<string, boolean> = { ...touchedQuestions };
    for (const q of draft.unresolvedQuestions) {
      nextTouched[q.id] = true;
      if (!(questionAnswers[q.id] ?? '').trim()) {
        setTouchedQuestions(nextTouched);
        setValidationNotice(`Jawab pertanyaan klarifikasi ${q.id} terlebih dahulu (atau balas langsung di kolom chat).`);
        document.getElementById(`inline-q-${draft.draftId}-${q.id}`)?.focus();
        return;
      }
    }
    setTouchedQuestions(nextTouched);

    // Verify all pending assumptions approved
    const missingAssumps = draft.pendingAssumptions.filter((a) => !checkedAssumptions[a.id]);
    if (missingAssumps.length > 0) {
      setValidationNotice(
        `Centang persetujuan untuk seluruh asumsi usulan (${missingAssumps.map((a) => a.id).join(', ')}).`,
      );
      return;
    }

    // Verify mandatory diagnostic acknowledgments
    if (draft.feasibility === 'INFEASIBLE' && !ackInfeasible) {
      setValidationNotice('Centang pengakuan diagnostik INFEASIBLE (MUS) sebelum mengunci spesifikasi.');
      return;
    }
    if (draft.boundedness === 'UNBOUNDED' && !ackUnbounded) {
      setValidationNotice('Centang pengakuan diagnostik UNBOUNDED sebelum mengunci spesifikasi.');
      return;
    }

    // Verify manual review overrides for INCONCLUSIVE rules
    const manualReviewOverrides: ManualReviewOverride[] = [];
    if (draft.specValidation === 'INCONCLUSIVE') {
      for (const inc of draft.inconclusiveRules) {
        if (!checkedOverrides[inc.ruleId]) {
          setValidationNotice(
            `Centang tinjauan manual untuk aturan ${inc.ruleId} (${inc.module}) sebelum mengunci spesifikasi.`,
          );
          return;
        }
        const justif =
          (overrideNotes[inc.ruleId] ?? '').trim() ||
          `Ditinjau dan disetujui secara manual oleh ${trimmedApprover}.`;
        manualReviewOverrides.push({
          rule_id: inc.ruleId,
          item_ref: inc.ruleId,
          reviewer_decision: 'accepted_after_review',
          justification: justif,
        });
      }
    }

    const acknowledgedDiagnostics: Array<{ diagnostic_code: string; acknowledged_note: string }> = [];
    if (draft.feasibility === 'INFEASIBLE' && ackInfeasible) {
      acknowledgedDiagnostics.push({
        diagnostic_code: 'INFEASIBLE',
        acknowledged_note: ackInfeasibleNote.trim() || 'Infeasibility MUS acknowledged.',
      });
    }
    if (draft.boundedness === 'UNBOUNDED' && ackUnbounded) {
      acknowledgedDiagnostics.push({
        diagnostic_code: 'UNBOUNDED',
        acknowledged_note: ackUnboundedNote.trim() || 'Unbounded diagnostic acknowledged.',
      });
    }
    if (draft.hasIrrelevantDispositions) {
      acknowledgedDiagnostics.push({
        diagnostic_code: 'IRRELEVANT_ITEMS_REVIEWED',
        acknowledged_note: 'Angka kontekstual IRRELEVANT telah ditinjau oleh approver.',
      });
    }

    onChangeDefaultApprover(trimmedApprover);
    onConfirm({
      confirmedBy: trimmedApprover,
      confirmedAssumptions: draft.pendingAssumptions.map((a) => a.id),
      resolvedQuestions: draft.unresolvedQuestions.map((q) => ({
        id: q.id,
        answer: (questionAnswers[q.id] ?? '').trim(),
      })),
      acknowledgedDiagnostics,
      manualReviewOverrides,
      autoSolve,
    });
  };

  const handleFormSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    submitConfirmation(true);
  };

  const approverInvalid = approverTouched && approver.trim().length === 0;
  const formulation = draft.readableFormulation;

  return (
    <div className="chat-artifact-box stack-sm">
      {/* Header Row */}
      <div className="row-between">
        <div className="row-gap" style={{ gap: '0.4rem' }}>
          <strong className="mono" style={{ fontSize: '0.82rem' }}>
            {draft.problemId}
          </strong>
          <span className={`chip ${chipTone(draft.specValidation)}`}>
            Spec: {draft.specValidation}
          </span>
          <span className={`chip ${chipTone(draft.feasibility)}`}>
            Z3: {draft.feasibility}
          </span>
          {draft.boundedness === 'UNBOUNDED' && (
            <span className="chip chip-warning">UNBOUNDED</span>
          )}
        </div>
        <button
          type="button"
          className="btn btn-outlined btn-sm"
          onClick={onOpenPsveStudio}
          title="Lihat keterlacakan span dan tabel PSV-01..10 secara detail"
        >
          <FileSearch size={13} aria-hidden="true" />
          <span>Inspeksi Span</span>
        </button>
      </div>

      {/* Human-Readable Mathematical Formulation (Primary View) */}
      {formulation && (
        <div className="readable-math-box stack-sm">
          <div>
            <div className="math-section-label">Tujuan ({formulation.objective_label})</div>
            <div className="math-eq mono">{formulation.objective_equation}</div>
          </div>

          {formulation.constraints.length > 0 && (
            <div>
              <div className="math-section-label">
                Kendala Terverifikasi ({formulation.constraints.length})
              </div>
              <ol className="math-constraint-list">
                {formulation.constraints.map((c) => (
                  <li key={c.id} className="math-constraint-item">
                    <div className="row-between" style={{ gap: '0.4rem' }}>
                      <span style={{ fontWeight: 600, fontSize: '0.8rem' }}>{c.statement}</span>
                      <span className="chip chip-neutral mono" style={{ fontSize: '0.68rem', paddingBlock: 1, paddingInline: 6 }}>
                        {c.id}
                      </span>
                    </div>
                    <div className="math-eq mono" style={{ marginBlockStart: '0.25rem' }}>
                      {c.equation}
                    </div>
                    {c.source_quote && (
                      <div className="math-quote">Sumber: &ldquo;{c.source_quote}&rdquo;</div>
                    )}
                  </li>
                ))}
              </ol>
            </div>
          )}

          {formulation.variables.length > 0 && (
            <div>
              <div className="math-section-label">Variabel Keputusan &amp; Domain</div>
              <div className="row-gap" style={{ gap: '0.4rem', marginBlockStart: '0.2rem' }}>
                {formulation.variables.map((v) => (
                  <span key={v.id} className="chip chip-neutral mono" style={{ fontSize: '0.74rem' }}>
                    {v.id}
                    {v.axes_members.length > 0 ? `[${v.axes_members.map((m) => m.join(', ')).join(' × ')}]` : ''}:{' '}
                    {v.domain_label} ({v.bounds}){v.unit ? ` · ${v.unit}` : ''}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Deterministic Back-Translation Disclosure (Collapsed by default when ReadableFormulation is shown) */}
      {draft.renderedMarkdown && (
        <details className="mwg-details" open={!formulation && isLatestDraft && !isLocked}>
          <summary>Lihat Ringkasan AST Deterministik (PSV-09 · 0 LLM)</summary>
          <div className="mwg-details-body">
            <pre className="code-pane scroller" style={{ maxBlockSize: '13rem' }}>
              {draft.renderedMarkdown}
            </pre>
          </div>
        </details>
      )}

      {/* Case 1: FAILED / UNSUPPORTED */}
      {!canConfirmSpec && (
        <div className="alert-banner error" role="alert" style={{ marginBlockEnd: 0 }}>
          <ShieldAlert size={16} aria-hidden="true" style={{ flexShrink: 0, marginBlockStart: 2 }} />
          <div className="stack-sm" style={{ gap: '0.35rem' }}>
            <strong>
              {draft.specValidation === 'UNSUPPORTED'
                ? 'Di luar cakupan LP / IP / MILP deterministik'
                : 'Verifikasi deterministik PSVE belum lulus — butuh klarifikasi'}
            </strong>
            {draft.failedRuleNotes.length > 0 && (
              <ul style={{ margin: 0, paddingInlineStart: '1.1rem', fontSize: '0.8rem' }}>
                {draft.failedRuleNotes.map((n, idx) => (
                  <li key={`${n.ruleId}-${idx}`}>
                    <strong className="mono">{n.ruleId}:</strong> {n.detail}
                  </li>
                ))}
              </ul>
            )}
            <div style={{ fontSize: '0.8rem' }}>
              Cukup balas langsung di kolom chat di bawah (misalnya meluruskan angka, satuan, atau batas
              maksimal/minimal) agar asisten mengekstrak ulang secara otomatis.
            </div>
          </div>
        </div>
      )}

      {/* Case 2: Already Locked or Superseded */}
      {canConfirmSpec && !isLatestDraft && (
        <div style={{ fontSize: '0.78rem', color: 'var(--md-on-surface-muted)' }}>
          Draft versi sebelumnya — lanjutkan konfirmasi pada pesan terbaru di bawah.
        </div>
      )}

      {canConfirmSpec && isLatestDraft && isLocked && (
        <div className="row-gap" style={{ fontSize: '0.8rem', color: 'var(--md-success-ink)' }}>
          <CheckCircle2 size={15} aria-hidden="true" />
          <span>Spesifikasi sudah dikonfirmasi dan dikunci dengan 3-hash SHA-256.</span>
        </div>
      )}

      {/* Case 3: Active Inline Confirmation Form right inside Chat! */}
      {canConfirmSpec && isLatestDraft && !isLocked && (
        <form className="inline-confirm-form stack-sm" noValidate onSubmit={handleFormSubmit}>
          {/* Unresolved Questions (PSV-08) */}
          {draft.unresolvedQuestions.length > 0 && (
            <div className="stack-sm" style={{ gap: '0.45rem' }}>
              <div style={{ fontSize: '0.8rem', fontWeight: 600, color: 'var(--md-warning-ink)' }}>
                Pertanyaan Klarifikasi ({draft.unresolvedQuestions.length}) — jawab di sini atau balas lewat chat:
              </div>
              {draft.unresolvedQuestions.map((q) => {
                const val = questionAnswers[q.id] ?? '';
                const isInvalid = Boolean(touchedQuestions[q.id]) && val.trim().length === 0;
                const inputId = `inline-q-${draft.draftId}-${q.id}`;
                const errId = `${inputId}-err`;
                return (
                  <div key={q.id} className="stack-sm" style={{ gap: '0.25rem' }}>
                    <label htmlFor={inputId} style={{ fontSize: '0.8rem' }}>
                      <strong className="mono">{q.id}</strong>: {q.question}
                    </label>
                    <input
                      id={inputId}
                      type="text"
                      required
                      className="input"
                      value={val}
                      onChange={(e) =>
                        setQuestionAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))
                      }
                      onBlur={() => setTouchedQuestions((prev) => ({ ...prev, [q.id]: true }))}
                      aria-invalid={isInvalid ? 'true' : 'false'}
                      aria-describedby={isInvalid ? errId : undefined}
                      placeholder="Contoh: Boleh pecahan (kontinu) / harus bilangan bulat (integer)…"
                      disabled={Boolean(busyStage)}
                    />
                    <span id={errId} className="field-error-msg">
                      Jawaban {q.id} wajib diisi untuk mengunci spesifikasi.
                    </span>
                  </div>
                );
              })}
            </div>
          )}

          {/* Pending Assumptions (PSV-08) */}
          {draft.pendingAssumptions.length > 0 && (
            <div className="stack-sm" style={{ gap: '0.4rem' }}>
              <div className="row-between">
                <span style={{ fontSize: '0.8rem', fontWeight: 600, color: 'var(--md-on-surface-variant)' }}>
                  Asumsi Usulan Wajib Disetujui ({draft.pendingAssumptions.length})
                </span>
                {draft.pendingAssumptions.length > 1 && (
                  <button
                    type="button"
                    className="btn btn-outlined btn-sm"
                    onClick={() => {
                      const all: Record<string, boolean> = {};
                      for (const a of draft.pendingAssumptions) all[a.id] = true;
                      setCheckedAssumptions(all);
                    }}
                  >
                    Setujui Semua
                  </button>
                )}
              </div>
              {draft.pendingAssumptions.map((a) => (
                <label key={a.id} className="inline-check-card">
                  <input
                    type="checkbox"
                    checked={Boolean(checkedAssumptions[a.id])}
                    onChange={(e) =>
                      setCheckedAssumptions((prev) => ({ ...prev, [a.id]: e.target.checked }))
                    }
                    disabled={Boolean(busyStage)}
                  />
                  <span>
                    <strong className="mono">{a.id}</strong>: {a.statement}
                  </span>
                </label>
              ))}
            </div>
          )}

          {/* INFEASIBLE MUS Diagnostic Ack */}
          {draft.feasibility === 'INFEASIBLE' && (
            <div className="alert-banner warning" style={{ marginBlockEnd: 0, flexDirection: 'column', gap: '0.45rem' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
                <AlertTriangle size={15} aria-hidden="true" />
                <strong>
                  Diagnostik INFEASIBLE (MUS: {draft.conflictMus.join(' ∩ ') || 'konflik kendala'})
                </strong>
              </div>
              <label style={{ display: 'flex', alignItems: 'flex-start', gap: '0.5rem', fontSize: '0.8rem', cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  checked={ackInfeasible}
                  onChange={(e) => setAckInfeasible(e.target.checked)}
                  disabled={Boolean(busyStage)}
                  style={{ marginBlockStart: 2 }}
                />
                <span>Saya memahami spesifikasi ini sah namun tidak memiliki solusi layak (infeasible).</span>
              </label>
              <input
                type="text"
                aria-label="Catatan pengakuan diagnostik infeasible"
                className="input"
                value={ackInfeasibleNote}
                onChange={(e) => setAckInfeasibleNote(e.target.value)}
                disabled={Boolean(busyStage)}
              />
            </div>
          )}

          {/* UNBOUNDED Diagnostic Ack */}
          {draft.boundedness === 'UNBOUNDED' && (
            <div className="alert-banner warning" style={{ marginBlockEnd: 0, flexDirection: 'column', gap: '0.45rem' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
                <AlertTriangle size={15} aria-hidden="true" />
                <strong>Diagnostik UNBOUNDED — objektif tidak terbatas oleh kendala saat ini</strong>
              </div>
              <label style={{ display: 'flex', alignItems: 'flex-start', gap: '0.5rem', fontSize: '0.8rem', cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  checked={ackUnbounded}
                  onChange={(e) => setAckUnbounded(e.target.checked)}
                  disabled={Boolean(busyStage)}
                  style={{ marginBlockStart: 2 }}
                />
                <span>Saya mengakui kondisi UNBOUNDED ini untuk tetap melanjutkan.</span>
              </label>
              <input
                type="text"
                aria-label="Catatan pengakuan diagnostik unbounded"
                className="input"
                value={ackUnboundedNote}
                onChange={(e) => setAckUnboundedNote(e.target.value)}
                disabled={Boolean(busyStage)}
              />
            </div>
          )}

          {/* INCONCLUSIVE Manual Review Overrides */}
          {draft.specValidation === 'INCONCLUSIVE' && draft.inconclusiveRules.length > 0 && (
            <div className="stack-sm" style={{ gap: '0.4rem' }}>
              <span style={{ fontSize: '0.8rem', fontWeight: 600, color: 'var(--md-warning-ink)' }}>
                Tinjauan Manual Wajib (aturan INCONCLUSIVE tidak pernah diluluskan otomatis):
              </span>
              {draft.inconclusiveRules.map((inc) => (
                <div key={inc.ruleId} className="inline-check-card" style={{ flexDirection: 'column', alignItems: 'stretch' }}>
                  <label style={{ display: 'flex', alignItems: 'flex-start', gap: '0.5rem', cursor: 'pointer' }}>
                    <input
                      type="checkbox"
                      checked={Boolean(checkedOverrides[inc.ruleId])}
                      onChange={(e) =>
                        setCheckedOverrides((prev) => ({ ...prev, [inc.ruleId]: e.target.checked }))
                      }
                      disabled={Boolean(busyStage)}
                      style={{ marginBlockStart: 2 }}
                    />
                    <span>
                      <strong className="mono">{inc.ruleId}</strong> ({inc.module}): {inc.detail}
                    </span>
                  </label>
                  <input
                    type="text"
                    aria-label={`Justifikasi tinjauan manual ${inc.ruleId}`}
                    className="input"
                    style={{ marginBlockStart: '0.35rem', fontSize: '0.78rem', paddingBlock: '0.35rem' }}
                    value={overrideNotes[inc.ruleId] ?? ''}
                    onChange={(e) =>
                      setOverrideNotes((prev) => ({ ...prev, [inc.ruleId]: e.target.value }))
                    }
                    placeholder="Justifikasi singkat tinjauan manual (opsional)…"
                    disabled={Boolean(busyStage)}
                  />
                </div>
              ))}
            </div>
          )}

          {/* Approver Identity + One-Click Actions */}
          <div className="inline-confirm-footer">
            <div style={{ flex: '1 1 13rem' }}>
              <label htmlFor={`inline-approver-${draft.draftId}`} className="field-label" style={{ marginBlockEnd: '0.2rem' }}>
                Nama / ID Approver (diredaksi oleh Privacy Proxy)
              </label>
              <input
                id={`inline-approver-${draft.draftId}`}
                type="text"
                required
                className="input"
                style={{ paddingBlock: '0.42rem' }}
                value={approver}
                onChange={(e) => setApprover(e.target.value)}
                onBlur={() => setApproverTouched(true)}
                aria-invalid={approverInvalid ? 'true' : 'false'}
                aria-describedby={approverInvalid ? `inline-approver-err-${draft.draftId}` : undefined}
                placeholder="Masukkan nama Anda…"
                disabled={Boolean(busyStage)}
              />
              <span id={`inline-approver-err-${draft.draftId}`} className="field-error-msg">
                Nama approver wajib diisi.
              </span>
            </div>

            <div className="row-gap" style={{ paddingBlockStart: '1.15rem' }}>
              <button
                id="inline-confirm-solve-btn"
                type="submit"
                className="btn btn-primary btn-sm"
                disabled={Boolean(busyStage)}
              >
                <Play size={13} aria-hidden="true" />
                <span>
                  {busyStage === 'confirm'
                    ? 'Mengunci 3-Hash…'
                    : busyStage === 'solve'
                      ? 'Mengompilasi & Verifikasi Z3 + HiGHS…'
                      : 'Setujui & Hitung Optimal (< 1 dtk)'}
                </span>
              </button>

              <button
                id="inline-confirm-lock-only-btn"
                type="button"
                className="btn btn-outlined btn-sm"
                disabled={Boolean(busyStage)}
                onClick={() => submitConfirmation(false)}
              >
                <Lock size={13} aria-hidden="true" />
                <span>Kunci 3-Hash Saja</span>
              </button>
            </div>
          </div>

          {validationNotice && (
            <div className="alert-banner error" role="alert" style={{ marginBlockEnd: 0, paddingBlock: '0.5rem', fontSize: '0.8rem' }}>
              <ShieldAlert size={15} aria-hidden="true" style={{ flexShrink: 0 }} />
              <span>{validationNotice}</span>
            </div>
          )}

          {/* Collapsible 3-Hash Preview */}
          <details className="mwg-details">
            <summary>
              <ShieldCheck size={13} aria-hidden="true" style={{ marginInlineEnd: 4 }} />
              Lihat 3-Hash Integritas ({draft.attemptsUsed} percobaan PSVE)
            </summary>
            <div className="mwg-details-body stack-sm" style={{ gap: '0.3rem', marginBlockStart: '0.4rem' }}>
              <div className="hash-row">
                <span>source_sha256</span>
                <span className="hash-value">{draft.corpusSha256.slice(0, 28)}…</span>
              </div>
              <div className="hash-row">
                <span>psir_sha256</span>
                <span className="hash-value">{draft.psirSha256.slice(0, 28)}…</span>
              </div>
              <div className="hash-row">
                <span>report_sha256</span>
                <span className="hash-value">{draft.reportSha256.slice(0, 28)}…</span>
              </div>
            </div>
          </details>
        </form>
      )}
    </div>
  );
}
