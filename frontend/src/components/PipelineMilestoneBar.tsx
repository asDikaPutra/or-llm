import {
  AlertTriangle,
  Check,
  Download,
  FileSearch,
  Loader2,
  Lock,
  Play,
  ShieldCheck,
  X,
} from 'lucide-react';
import type {
  GenerateAndSolveResponse,
  PSVEConfirmedHandoff,
  PSVEReport,
} from '../types/mmve';

export type MilestoneTone = 'idle' | 'running' | 'success' | 'warning' | 'error';

interface MilestoneStep {
  id: string;
  index: number;
  title: string;
  subtitle: string;
  statusLabel: string;
  tone: MilestoneTone;
  isCurrent: boolean;
  onClick?: () => void;
}

interface PipelineMilestoneBarProps {
  psir: Record<string, unknown> | null;
  psveReport: PSVEReport | null;
  handoff: PSVEConfirmedHandoff | null;
  solveResponse: GenerateAndSolveResponse | null;
  busyStage: string | null;
  privacyEnabled: boolean;
  onTogglePrivacy: (v: boolean) => void;
  onRunGenerateAndSolve: () => void;
  onOpenPsveStudio: () => void;
  onOpenPrivacyTab: () => void;
  onDownloadCertificate: () => void;
}

function getSpecStep(
  psveReport: PSVEReport | null,
  busyStage: string | null,
): { tone: MilestoneTone; label: string } {
  if (busyStage === 'extract') return { tone: 'running', label: 'Mengekstrak…' };
  const v = psveReport?.gate.specification_validation;
  if (!v) return { tone: 'idle', label: 'Menunggu' };
  if (v === 'PASSED') return { tone: 'success', label: 'PASSED' };
  if (v === 'INCONCLUSIVE') return { tone: 'warning', label: 'INCONCLUSIVE' };
  return { tone: 'error', label: v };
}

function getDiagStep(
  psveReport: PSVEReport | null,
  busyStage: string | null,
): { tone: MilestoneTone; label: string } {
  if (busyStage === 'extract') return { tone: 'running', label: 'Uji Z3…' };
  const f = psveReport?.diagnostics.feasibility;
  const b = psveReport?.diagnostics.boundedness;
  if (!f) return { tone: 'idle', label: 'Menunggu' };
  if (f === 'FEASIBLE' && b === 'UNBOUNDED') return { tone: 'warning', label: 'UNBOUNDED' };
  if (f === 'FEASIBLE') return { tone: 'success', label: 'FEASIBLE' };
  if (f === 'INFEASIBLE') return { tone: 'error', label: 'INFEASIBLE' };
  return { tone: 'warning', label: f };
}

function getLockStep(
  psveReport: PSVEReport | null,
  isLocked: boolean,
  busyStage: string | null,
): { tone: MilestoneTone; label: string } {
  if (busyStage === 'confirm') return { tone: 'running', label: 'Mengunci…' };
  if (isLocked) return { tone: 'success', label: 'CONFIRMED' };
  const c = psveReport?.gate.user_confirmation;
  if (!c) return { tone: 'idle', label: 'Menunggu' };
  if (c === 'INVALIDATED') return { tone: 'error', label: 'INVALIDATED' };
  if (c === 'PENDING') return { tone: 'warning', label: 'PENDING' };
  return { tone: 'idle', label: c };
}

function getMmveStep(
  solveResponse: GenerateAndSolveResponse | null,
  isLocked: boolean,
  busyStage: string | null,
): { tone: MilestoneTone; label: string } {
  if (busyStage === 'solve') return { tone: 'running', label: 'Bukti Z3…' };
  const st = solveResponse?.generation.status;
  if (!st) return { tone: 'idle', label: isLocked ? 'Siap jalan' : 'Belum jalan' };
  if (st === 'VERIFIED') return { tone: 'success', label: 'VERIFIED' };
  if (st === 'NEEDS_CLARIFICATION') return { tone: 'warning', label: 'KLARIFIKASI' };
  return { tone: 'error', label: st };
}

function getSolverStep(
  solveResponse: GenerateAndSolveResponse | null,
  busyStage: string | null,
): { tone: MilestoneTone; label: string } {
  if (busyStage === 'solve') return { tone: 'running', label: 'HiGHS…' };
  const sr = solveResponse?.solve?.solver_result;
  if (!sr) return { tone: 'idle', label: 'Terkunci' };
  if (sr.status === 'OPTIMAL') {
    const label =
      sr.objective_value !== null && sr.objective_value !== undefined
        ? sr.objective_value.toLocaleString('id-ID')
        : 'OPTIMAL';
    return { tone: 'success', label };
  }
  if (sr.status === 'INFEASIBLE' || sr.status === 'UNBOUNDED') {
    return { tone: 'warning', label: sr.status };
  }
  return { tone: 'error', label: sr.status };
}

function MilestoneIcon({ tone, index }: { tone: MilestoneTone; index: number }) {
  if (tone === 'running') {
    return <Loader2 size={14} className="milestone-spin" aria-hidden="true" />;
  }
  if (tone === 'success') {
    return <Check size={14} strokeWidth={2.6} aria-hidden="true" />;
  }
  if (tone === 'warning') {
    return <AlertTriangle size={13} aria-hidden="true" />;
  }
  if (tone === 'error') {
    return <X size={14} strokeWidth={2.6} aria-hidden="true" />;
  }
  return <span className="mono">{index}</span>;
}

export function PipelineMilestoneBar({
  psir,
  psveReport,
  handoff,
  solveResponse,
  busyStage,
  privacyEnabled,
  onTogglePrivacy,
  onRunGenerateAndSolve,
  onOpenPsveStudio,
  onOpenPrivacyTab,
  onDownloadCertificate,
}: PipelineMilestoneBarProps) {
  const isLocked = Boolean(handoff && psveReport?.gate.can_proceed_to_mmve);

  const s1 = getSpecStep(psveReport, busyStage);
  const s2 = getDiagStep(psveReport, busyStage);
  const s3 = getLockStep(psveReport, isLocked, busyStage);
  const s4 = getMmveStep(solveResponse, isLocked, busyStage);
  const s5 = getSolverStep(solveResponse, busyStage);

  const steps: MilestoneStep[] = [
    {
      id: 'ms-psve-spec',
      index: 1,
      title: 'PSVE Spec',
      subtitle: 'PSV-01..06',
      statusLabel: s1.label,
      tone: s1.tone,
      isCurrent: busyStage === 'extract' || (!psveReport && !busyStage),
      onClick: psveReport ? onOpenPsveStudio : undefined,
    },
    {
      id: 'ms-z3-diag',
      index: 2,
      title: 'Z3 Diagnostics',
      subtitle: 'PSV-07',
      statusLabel: s2.label,
      tone: s2.tone,
      isCurrent: busyStage === 'extract',
      onClick: psveReport ? onOpenPsveStudio : undefined,
    },
    {
      id: 'ms-hash-lock',
      index: 3,
      title: 'Kunci 3-Hash',
      subtitle: 'PSV-10',
      statusLabel: s3.label,
      tone: s3.tone,
      isCurrent: busyStage === 'confirm' || (Boolean(psveReport) && !isLocked),
    },
    {
      id: 'ms-mmve-formal',
      index: 4,
      title: 'MMVE Formal',
      subtitle: 'Z3 Equivalence',
      statusLabel: s4.label,
      tone: s4.tone,
      isCurrent: busyStage === 'solve' || (isLocked && !solveResponse),
    },
    {
      id: 'ms-highs-solver',
      index: 5,
      title: 'HiGHS + Verifier',
      subtitle: 'Solusi Eksak',
      statusLabel: s5.label,
      tone: s5.tone,
      isCurrent: busyStage === 'solve' || Boolean(solveResponse?.solve),
    },
  ];

  return (
    <section className="milestone-bar-card" aria-label="Milestone status pipeline verifikasi">
      {/* Compact Top Meta & Quick Actions */}
      <div className="milestone-bar-head">
        <div className="row-gap" style={{ gap: '0.5rem' }}>
          <ShieldCheck size={16} aria-hidden="true" style={{ color: 'var(--md-primary)' }} />
          <strong style={{ fontSize: '0.86rem', fontFamily: 'var(--font-display)' }}>
            Milestone Pipeline Verifikasi
          </strong>
          <span className="chip chip-neutral mono" style={{ fontSize: '0.72rem' }}>
            {psir ? String(psir.problem_id ?? 'draft') : 'belum ada sesi'}
          </span>
        </div>

        <div className="milestone-bar-actions">
          <label className="milestone-privacy-toggle" title="Zero-Data-Exposure Privacy Proxy aktif saat generasi model MIR">
            <input
              id="rail-privacy-toggle"
              type="checkbox"
              checked={privacyEnabled}
              onChange={(e) => onTogglePrivacy(e.target.checked)}
            />
            <span>Privacy Proxy</span>
          </label>

          {psveReport && (
            <button
              type="button"
              className="btn btn-outlined btn-sm"
              onClick={onOpenPsveStudio}
              title="Inspeksi keterlacakan span & PSV-01..10 di PSVE Studio"
            >
              <FileSearch size={13} aria-hidden="true" />
              <span>PSVE Studio</span>
            </button>
          )}

          {psir && (
            <button
              type="button"
              className="btn btn-outlined btn-sm"
              onClick={onOpenPrivacyTab}
              title="Audit payload anonimisasi Zero-Data-Exposure Privacy Proxy"
            >
              <Lock size={13} aria-hidden="true" />
              <span>Audit Wire</span>
            </button>
          )}

          {isLocked && (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={Boolean(busyStage)}
              onClick={onRunGenerateAndSolve}
            >
              <Play size={13} aria-hidden="true" />
              <span>{solveResponse ? 'Hitung Ulang' : 'Jalankan Solver'}</span>
            </button>
          )}

          {solveResponse?.solve && (
            <button
              type="button"
              className="btn btn-tonal btn-sm"
              onClick={onDownloadCertificate}
            >
              <Download size={13} aria-hidden="true" />
              <span>Sertifikat JSON</span>
            </button>
          )}
        </div>
      </div>

      {/* Horizontal 5-Milestone Stepper Track */}
      <ol className="milestone-track">
        {steps.map((step, idx) => {
          const prevTone = idx > 0 ? steps[idx - 1].tone : null;
          const connectorState =
            prevTone === 'success'
              ? 'connector-success'
              : prevTone === 'error'
                ? 'connector-error'
                : prevTone === 'warning'
                  ? 'connector-warning'
                  : prevTone === 'running'
                    ? 'connector-running'
                    : '';

          return (
            <li
              key={step.id}
              id={step.id}
              className={`milestone-node tone-${step.tone} ${connectorState}`}
              aria-current={step.isCurrent ? 'step' : undefined}
            >
              <div className="milestone-node-top">
                <span className="milestone-dot" aria-hidden="true">
                  <MilestoneIcon tone={step.tone} index={step.index} />
                </span>
                <div className="milestone-title-group">
                  {step.onClick ? (
                    <button
                      type="button"
                      className="milestone-title-btn"
                      onClick={step.onClick}
                      title={`Buka detail ${step.title}`}
                    >
                      {step.title}
                    </button>
                  ) : (
                    <span className="milestone-title">{step.title}</span>
                  )}
                  <span className="milestone-sub">{step.subtitle}</span>
                </div>
              </div>

              <span className={`milestone-badge badge-${step.tone} mono`}>
                {step.statusLabel}
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
