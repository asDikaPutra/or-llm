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
  if (busyStage === 'extract') return { tone: 'running', label: 'Memeriksa…' };
  const v = psveReport?.gate.specification_validation;
  if (!v) return { tone: 'idle', label: 'Menunggu' };
  if (v === 'PASSED') return { tone: 'success', label: 'Sesuai' };
  if (v === 'INCONCLUSIVE') return { tone: 'warning', label: 'Perlu Tinjauan' };
  if (v === 'UNSUPPORTED') return { tone: 'error', label: 'Di Luar Cakupan' };
  return { tone: 'error', label: 'Perlu Perbaikan' };
}

function getDiagStep(
  psveReport: PSVEReport | null,
  busyStage: string | null,
): { tone: MilestoneTone; label: string } {
  if (busyStage === 'extract') return { tone: 'running', label: 'Mengecek…' };
  const f = psveReport?.diagnostics.feasibility;
  const b = psveReport?.diagnostics.boundedness;
  if (!f) return { tone: 'idle', label: 'Menunggu' };
  if (f === 'FEASIBLE' && b === 'UNBOUNDED') return { tone: 'warning', label: 'Tak Terbatas' };
  if (f === 'FEASIBLE') return { tone: 'success', label: 'Layak Dihitung' };
  if (f === 'INFEASIBLE') return { tone: 'error', label: 'Ada Bentrok Aturan' };
  return { tone: 'warning', label: 'Perlu Dicek' };
}

function getLockStep(
  psveReport: PSVEReport | null,
  isLocked: boolean,
  busyStage: string | null,
): { tone: MilestoneTone; label: string } {
  if (busyStage === 'confirm') return { tone: 'running', label: 'Menyimpan…' };
  if (isLocked) return { tone: 'success', label: 'Disetujui' };
  const c = psveReport?.gate.user_confirmation;
  if (!c) return { tone: 'idle', label: 'Menunggu' };
  if (c === 'INVALIDATED') return { tone: 'error', label: 'Perlu Setuju Ulang' };
  if (c === 'PENDING') return { tone: 'warning', label: 'Menunggu Anda' };
  return { tone: 'idle', label: 'Menunggu' };
}

function getMmveStep(
  solveResponse: GenerateAndSolveResponse | null,
  isLocked: boolean,
  busyStage: string | null,
): { tone: MilestoneTone; label: string } {
  if (busyStage === 'solve') return { tone: 'running', label: 'Memvalidasi…' };
  const st = solveResponse?.generation.status;
  if (!st) return { tone: 'idle', label: isLocked ? 'Siap Dihitung' : 'Belum Mulai' };
  if (st === 'VERIFIED') return { tone: 'success', label: 'Tervalidasi' };
  if (st === 'NEEDS_CLARIFICATION') return { tone: 'warning', label: 'Perlu Kejelasan' };
  return { tone: 'error', label: 'Perlu Tinjauan' };
}

function getSolverStep(
  solveResponse: GenerateAndSolveResponse | null,
  busyStage: string | null,
): { tone: MilestoneTone; label: string } {
  if (busyStage === 'solve') return { tone: 'running', label: 'Menghitung…' };
  const sr = solveResponse?.solve?.solver_result;
  if (!sr) return { tone: 'idle', label: 'Belum Ada Hasil' };
  if (sr.status === 'OPTIMAL') {
    const label =
      sr.objective_value !== null && sr.objective_value !== undefined
        ? sr.objective_value.toLocaleString('id-ID')
        : 'Optimal';
    return { tone: 'success', label };
  }
  if (sr.status === 'INFEASIBLE') return { tone: 'warning', label: 'Tidak Ada Solusi' };
  if (sr.status === 'UNBOUNDED') return { tone: 'warning', label: 'Tak Terbatas' };
  return { tone: 'error', label: 'Belum Selesai' };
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
      title: 'Cek Kesesuaian',
      subtitle: 'Cocok dengan teks',
      statusLabel: s1.label,
      tone: s1.tone,
      isCurrent: busyStage === 'extract' || (!psveReport && !busyStage),
      onClick: psveReport ? onOpenPsveStudio : undefined,
    },
    {
      id: 'ms-z3-diag',
      index: 2,
      title: 'Cek Kelayakan',
      subtitle: 'Bebas bentrok aturan',
      statusLabel: s2.label,
      tone: s2.tone,
      isCurrent: busyStage === 'extract',
      onClick: psveReport ? onOpenPsveStudio : undefined,
    },
    {
      id: 'ms-hash-lock',
      index: 3,
      title: 'Persetujuan',
      subtitle: 'Konfirmasi Anda',
      statusLabel: s3.label,
      tone: s3.tone,
      isCurrent: busyStage === 'confirm' || (Boolean(psveReport) && !isLocked),
    },
    {
      id: 'ms-mmve-formal',
      index: 4,
      title: 'Validasi Rumus',
      subtitle: 'Keakuratan hitungan',
      statusLabel: s4.label,
      tone: s4.tone,
      isCurrent: busyStage === 'solve' || (isLocked && !solveResponse),
    },
    {
      id: 'ms-highs-solver',
      index: 5,
      title: 'Hasil Optimal',
      subtitle: 'Keputusan terbaik',
      statusLabel: s5.label,
      tone: s5.tone,
      isCurrent: busyStage === 'solve' || Boolean(solveResponse?.solve),
    },
  ];

  const readableSessionName = psir
    ? String(psir.problem_id ?? 'draf').replaceAll('_', ' ')
    : 'belum ada sesi';

  return (
    <section className="milestone-bar-card" aria-label="Tahapan proses optimasi">
      {/* Compact Top Meta & Quick Actions */}
      <div className="milestone-bar-head">
        <div className="row-gap" style={{ gap: '0.5rem' }}>
          <ShieldCheck size={16} aria-hidden="true" style={{ color: 'var(--md-primary)' }} />
          <strong style={{ fontSize: '0.86rem', fontFamily: 'var(--font-display)' }}>
            Tahapan Proses Optimasi
          </strong>
          <span className="chip chip-neutral" style={{ fontSize: '0.72rem' }}>
            {readableSessionName}
          </span>
        </div>

        <div className="milestone-bar-actions">
          <label className="milestone-privacy-toggle" title="Sembunyikan nama dan angka bisnis Anda sebelum diproses oleh AI">
            <input
              id="rail-privacy-toggle"
              type="checkbox"
              checked={privacyEnabled}
              onChange={(e) => onTogglePrivacy(e.target.checked)}
            />
            <span>Sembunyikan Data Rahasia</span>
          </label>

          {psveReport && (
            <button
              type="button"
              className="btn btn-outlined btn-sm"
              onClick={onOpenPsveStudio}
              title="Lihat sumber teks dan daftar angka yang dipakai"
            >
              <FileSearch size={13} aria-hidden="true" />
              <span>Cek Sumber</span>
            </button>
          )}

          {psir && (
            <button
              type="button"
              className="btn btn-outlined btn-sm"
              onClick={onOpenPrivacyTab}
              title="Periksa data apa saja yang disembunyikan sebelum ke AI"
            >
              <Lock size={13} aria-hidden="true" />
              <span>Cek Privasi</span>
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
              <span>{solveResponse ? 'Hitung Ulang' : 'Mulai Hitung'}</span>
            </button>
          )}

          {solveResponse?.solve && (
            <button
              type="button"
              className="btn btn-tonal btn-sm"
              onClick={onDownloadCertificate}
            >
              <Download size={13} aria-hidden="true" />
              <span>Unduh Laporan</span>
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
                      title={`Lihat detail ${step.title}`}
                    >
                      {step.title}
                    </button>
                  ) : (
                    <span className="milestone-title">{step.title}</span>
                  )}
                  <span className="milestone-sub">{step.subtitle}</span>
                </div>
              </div>

              <span className={`milestone-badge badge-${step.tone}`}>
                {step.statusLabel}
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
