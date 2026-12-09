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

function humanSpecLabel(val: string): string {
  if (val === 'PASSED') return 'Aturan Sesuai';
  if (val === 'INCONCLUSIVE') return 'Perlu Tinjauan';
  if (val === 'UNSUPPORTED') return 'Di Luar Cakupan';
  return 'Perlu Perbaikan';
}

function humanFeasLabel(val: string): string {
  if (val === 'FEASIBLE') return 'Bisa Dihitung';
  if (val === 'INFEASIBLE') return 'Ada Bentrok Aturan';
  return 'Sedang Dicek';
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
    'Bentrok aturan telah ditinjau dan memang sesuai dengan kondisi di lapangan.',
  );
  const [ackUnbounded, setAckUnbounded] = useState(false);
  const [ackUnboundedNote, setAckUnboundedNote] = useState(
    'Kondisi hasil tanpa batas telah ditinjau dan disetujui.',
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
      setValidationNotice('Isi nama penyetuju terlebih dahulu.');
      document.getElementById(`inline-approver-${draft.draftId}`)?.focus();
      return;
    }

    // Verify all unresolved questions answered
    const nextTouched: Record<string, boolean> = { ...touchedQuestions };
    for (const q of draft.unresolvedQuestions) {
      nextTouched[q.id] = true;
      if (!(questionAnswers[q.id] ?? '').trim()) {
        setTouchedQuestions(nextTouched);
        setValidationNotice('Jawab semua pertanyaan terlebih dahulu (atau balas langsung di kolom chat).');
        document.getElementById(`inline-q-${draft.draftId}-${q.id}`)?.focus();
        return;
      }
    }
    setTouchedQuestions(nextTouched);

    // Verify all pending assumptions approved
    const missingAssumps = draft.pendingAssumptions.filter((a) => !checkedAssumptions[a.id]);
    if (missingAssumps.length > 0) {
      setValidationNotice('Centang persetujuan untuk semua anggapan di atas sebelum melanjutkan.');
      return;
    }

    // Verify mandatory diagnostic acknowledgments
    if (draft.feasibility === 'INFEASIBLE' && !ackInfeasible) {
      setValidationNotice('Centang persetujuan kondisi aturan bertabrakan sebelum melanjutkan.');
      return;
    }
    if (draft.boundedness === 'UNBOUNDED' && !ackUnbounded) {
      setValidationNotice('Centang persetujuan kondisi hasil tanpa batas sebelum melanjutkan.');
      return;
    }

    // Verify manual review overrides for INCONCLUSIVE rules
    const manualReviewOverrides: ManualReviewOverride[] = [];
    if (draft.specValidation === 'INCONCLUSIVE') {
      for (const inc of draft.inconclusiveRules) {
        if (!checkedOverrides[inc.ruleId]) {
          setValidationNotice('Centang semua poin yang perlu tinjauan manual sebelum melanjutkan.');
          return;
        }
        const justif =
          (overrideNotes[inc.ruleId] ?? '').trim() ||
          `Sudah ditinjau dan disetujui oleh ${trimmedApprover}.`;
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
        acknowledged_note: ackInfeasibleNote.trim() || 'Bentrok aturan disetujui.',
      });
    }
    if (draft.boundedness === 'UNBOUNDED' && ackUnbounded) {
      acknowledgedDiagnostics.push({
        diagnostic_code: 'UNBOUNDED',
        acknowledged_note: ackUnboundedNote.trim() || 'Kondisi tak terbatas disetujui.',
      });
    }
    if (draft.hasIrrelevantDispositions) {
      acknowledgedDiagnostics.push({
        diagnostic_code: 'IRRELEVANT_ITEMS_REVIEWED',
        acknowledged_note: 'Angka tambahan yang tidak dipakai dalam hitungan sudah ditinjau.',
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
          <strong style={{ fontSize: '0.84rem' }}>
            {draft.problemId.replaceAll('_', ' ')}
          </strong>
          <span className={`chip ${chipTone(draft.specValidation)}`}>
            {humanSpecLabel(draft.specValidation)}
          </span>
          <span className={`chip ${chipTone(draft.feasibility)}`}>
            {humanFeasLabel(draft.feasibility)}
          </span>
          {draft.boundedness === 'UNBOUNDED' && (
            <span className="chip chip-warning">Hasil Tak Terbatas</span>
          )}
        </div>
        <button
          type="button"
          className="btn btn-outlined btn-sm"
          onClick={onOpenPsveStudio}
          title="Lihat asal angka dan kalimat yang dipakai"
        >
          <FileSearch size={13} aria-hidden="true" />
          <span>Cek Sumber</span>
        </button>
      </div>

      {/* Human-Readable Mathematical Formulation (Primary View) */}
      {formulation && (
        <div className="readable-math-box stack-sm">
          <div>
            <div className="math-section-label">Target ({formulation.objective_label})</div>
            <div className="math-eq mono">{formulation.objective_equation}</div>
          </div>

          {formulation.constraints.length > 0 && (
            <div>
              <div className="math-section-label">
                Batasan &amp; Aturan ({formulation.constraints.length})
              </div>
              <ol className="math-constraint-list">
                {formulation.constraints.map((c, idx) => (
                  <li key={c.id} className="math-constraint-item">
                    <div className="row-between" style={{ gap: '0.4rem' }}>
                      <span style={{ fontWeight: 600, fontSize: '0.8rem' }}>
                        {idx + 1}. {c.statement}
                      </span>
                    </div>
                    <div className="math-eq mono" style={{ marginBlockStart: '0.25rem' }}>
                      {c.equation}
                    </div>
                    {c.source_quote && (
                      <div className="math-quote">Dari teks Anda: &ldquo;{c.source_quote}&rdquo;</div>
                    )}
                  </li>
                ))}
              </ol>
            </div>
          )}

          {formulation.variables.length > 0 && (
            <div>
              <div className="math-section-label">Keputusan yang Akan Dihitung</div>
              <div className="row-gap" style={{ gap: '0.4rem', marginBlockStart: '0.2rem' }}>
                {formulation.variables.map((v) => (
                  <span key={v.id} className="chip chip-neutral" style={{ fontSize: '0.74rem' }}>
                    <strong>{v.id}</strong>
                    {v.axes_members.length > 0 ? ` (${v.axes_members.map((m) => m.join(', ')).join(' × ')})` : ''}:{' '}
                    {v.domain_label}{v.unit ? ` · ${v.unit}` : ''}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Optional Detail Disclosure */}
      {draft.renderedMarkdown && (
        <details className="mwg-details" open={!formulation && isLatestDraft && !isLocked}>
          <summary>Lihat Detail Ringkasan Lengkap</summary>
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
                ? 'Jenis perhitungan ini belum didukung oleh sistem saat ini'
                : 'Ada bagian yang masih perlu diperjelas sebelum bisa dihitung'}
            </strong>
            {draft.failedRuleNotes.length > 0 && (
              <ul style={{ margin: 0, paddingInlineStart: '1.1rem', fontSize: '0.8rem' }}>
                {draft.failedRuleNotes.map((n, idx) => (
                  <li key={`${n.ruleId}-${idx}`}>{n.detail}</li>
                ))}
              </ul>
            )}
            <div style={{ fontSize: '0.8rem' }}>
              Silakan balas langsung di kolom chat di bawah (misalnya meluruskan angka, satuan, atau batas
              maksimal/minimal) agar sistem menyusun ulang secara otomatis.
            </div>
          </div>
        </div>
      )}

      {/* Case 2: Already Locked or Superseded */}
      {canConfirmSpec && !isLatestDraft && (
        <div style={{ fontSize: '0.78rem', color: 'var(--md-on-surface-muted)' }}>
          Versi sebelumnya — silakan lanjutkan persetujuan pada ringkasan terbaru di bawah.
        </div>
      )}

      {canConfirmSpec && isLatestDraft && isLocked && (
        <div className="row-gap" style={{ fontSize: '0.8rem', color: 'var(--md-success-ink)' }}>
          <CheckCircle2 size={15} aria-hidden="true" />
          <span>Rencana dan aturan ini sudah Anda setujui dan tersimpan aman.</span>
        </div>
      )}

      {/* Case 3: Active Inline Confirmation Form right inside Chat! */}
      {canConfirmSpec && isLatestDraft && !isLocked && (
        <form className="inline-confirm-form stack-sm" noValidate onSubmit={handleFormSubmit}>
          {/* Unresolved Questions */}
          {draft.unresolvedQuestions.length > 0 && (
            <div className="stack-sm" style={{ gap: '0.45rem' }}>
              <div style={{ fontSize: '0.8rem', fontWeight: 600, color: 'var(--md-warning-ink)' }}>
                Pertanyaan Singkat ({draft.unresolvedQuestions.length}) — jawab di sini atau balas lewat chat:
              </div>
              {draft.unresolvedQuestions.map((q) => {
                const val = questionAnswers[q.id] ?? '';
                const isInvalid = Boolean(touchedQuestions[q.id]) && val.trim().length === 0;
                const inputId = `inline-q-${draft.draftId}-${q.id}`;
                const errId = `${inputId}-err`;
                return (
                  <div key={q.id} className="stack-sm" style={{ gap: '0.25rem' }}>
                    <label htmlFor={inputId} style={{ fontSize: '0.8rem', fontWeight: 500 }}>
                      {q.question}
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
                      placeholder="Contoh: Boleh angka pecahan / harus bilangan bulat…"
                      disabled={Boolean(busyStage)}
                    />
                    <span id={errId} className="field-error-msg">
                      Mohon isi jawaban ini agar perhitungan bisa dilanjutkan.
                    </span>
                  </div>
                );
              })}
            </div>
          )}

          {/* Pending Assumptions */}
          {draft.pendingAssumptions.length > 0 && (
            <div className="stack-sm" style={{ gap: '0.4rem' }}>
              <div className="row-between">
                <span style={{ fontSize: '0.8rem', fontWeight: 600, color: 'var(--md-on-surface-variant)' }}>
                  Anggapan yang Perlu Disetujui ({draft.pendingAssumptions.length})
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
                  <span>{a.statement}</span>
                </label>
              ))}
            </div>
          )}

          {/* Conflict Warning */}
          {draft.feasibility === 'INFEASIBLE' && (
            <div className="alert-banner warning" style={{ marginBlockEnd: 0, flexDirection: 'column', gap: '0.45rem' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
                <AlertTriangle size={15} aria-hidden="true" />
                <strong>
                  Ada aturan yang saling bertabrakan ({draft.conflictMus.join(', ') || 'kapasitas tidak mencukupi'})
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
                <span>Saya paham aturan ini memang tidak memiliki solusi yang memenuhi semua syarat sekaligus.</span>
              </label>
              <input
                type="text"
                aria-label="Catatan persetujuan kondisi bentrok"
                className="input"
                value={ackInfeasibleNote}
                onChange={(e) => setAckInfeasibleNote(e.target.value)}
                disabled={Boolean(busyStage)}
              />
            </div>
          )}

          {/* Unbounded Warning */}
          {draft.boundedness === 'UNBOUNDED' && (
            <div className="alert-banner warning" style={{ marginBlockEnd: 0, flexDirection: 'column', gap: '0.45rem' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
                <AlertTriangle size={15} aria-hidden="true" />
                <strong>Target belum memiliki batas atas — hasil bisa naik tanpa batas</strong>
              </div>
              <label style={{ display: 'flex', alignItems: 'flex-start', gap: '0.5rem', fontSize: '0.8rem', cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  checked={ackUnbounded}
                  onChange={(e) => setAckUnbounded(e.target.checked)}
                  disabled={Boolean(busyStage)}
                  style={{ marginBlockStart: 2 }}
                />
                <span>Saya memahami kondisi ini dan tetap ingin melanjutkan.</span>
              </label>
              <input
                type="text"
                aria-label="Catatan persetujuan kondisi tak terbatas"
                className="input"
                value={ackUnboundedNote}
                onChange={(e) => setAckUnboundedNote(e.target.value)}
                disabled={Boolean(busyStage)}
              />
            </div>
          )}

          {/* Manual Review Overrides */}
          {draft.specValidation === 'INCONCLUSIVE' && draft.inconclusiveRules.length > 0 && (
            <div className="stack-sm" style={{ gap: '0.4rem' }}>
              <span style={{ fontSize: '0.8rem', fontWeight: 600, color: 'var(--md-warning-ink)' }}>
                Perlu Pemeriksaan Singkat dari Anda:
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
                    <span>{inc.detail}</span>
                  </label>
                  <input
                    type="text"
                    aria-label="Catatan tinjauan"
                    className="input"
                    style={{ marginBlockStart: '0.35rem', fontSize: '0.78rem', paddingBlock: '0.35rem' }}
                    value={overrideNotes[inc.ruleId] ?? ''}
                    onChange={(e) =>
                      setOverrideNotes((prev) => ({ ...prev, [inc.ruleId]: e.target.value }))
                    }
                    placeholder="Tambahkan catatan singkat (opsional)…"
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
                Nama Penyetuju (dirahasiakan dari AI)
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
                Nama penyetuju wajib diisi.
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
                    ? 'Menyimpan Persetujuan…'
                    : busyStage === 'solve'
                      ? 'Menghitung Hasil Optimal…'
                      : 'Setujui & Hitung Sekarang'}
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
                <span>Simpan Persetujuan Saja</span>
              </button>
            </div>
          </div>

          {validationNotice && (
            <div className="alert-banner error" role="alert" style={{ marginBlockEnd: 0, paddingBlock: '0.5rem', fontSize: '0.8rem' }}>
              <ShieldAlert size={15} aria-hidden="true" style={{ flexShrink: 0 }} />
              <span>{validationNotice}</span>
            </div>
          )}

          {/* Collapsible Verification Code */}
          <details className="mwg-details">
            <summary>
              <ShieldCheck size={13} aria-hidden="true" style={{ marginInlineEnd: 4 }} />
              Lihat Kode Verifikasi Keaslian Data
            </summary>
            <div className="mwg-details-body stack-sm" style={{ gap: '0.3rem', marginBlockStart: '0.4rem' }}>
              <div className="hash-row">
                <span>Kode Teks Sumber</span>
                <span className="hash-value">{draft.corpusSha256.slice(0, 28)}…</span>
              </div>
              <div className="hash-row">
                <span>Kode Aturan</span>
                <span className="hash-value">{draft.psirSha256.slice(0, 28)}…</span>
              </div>
              <div className="hash-row">
                <span>Kode Laporan Pemeriksaan</span>
                <span className="hash-value">{draft.reportSha256.slice(0, 28)}…</span>
              </div>
            </div>
          </details>
        </form>
      )}
    </div>
  );
}
