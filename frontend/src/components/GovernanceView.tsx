import { useEffect, useState } from 'react';
import { Activity, History, Radio, RefreshCw, ShieldCheck } from 'lucide-react';
import type {
  AuditLogRecord,
  JobEvent,
  JobRecord,
  PSIRRevisionRecord,
} from '../types/mmve';
import { subscribeJobEvents, type ApiClientConfig } from '../services/apiClient';

interface GovernanceViewProps {
  apiConfig: ApiClientConfig;
  revisions: PSIRRevisionRecord[];
  auditLogs: AuditLogRecord[];
  jobs: JobRecord[];
  loading: boolean;
  onRefresh: () => void;
}

function decisionChip(decision: string): string {
  const upper = decision.toUpperCase();
  if (
    upper.includes('ALLOW') ||
    upper.includes('VERIFIED') ||
    upper.includes('SUCCEEDED') ||
    upper.includes('CONFIRMED')
  ) {
    return 'chip-success';
  }
  if (
    upper.includes('FAILED') ||
    upper.includes('BLOCK') ||
    upper.includes('GUARDRAIL') ||
    upper.includes('INVALID')
  ) {
    return 'chip-error';
  }
  if (
    upper.includes('RUNNING') ||
    upper.includes('QUEUED') ||
    upper.includes('CLARIFY') ||
    upper.includes('PENDING')
  ) {
    return 'chip-warning';
  }
  return 'chip-neutral';
}

export function GovernanceView({
  apiConfig,
  revisions,
  auditLogs,
  jobs,
  loading,
  onRefresh,
}: GovernanceViewProps) {
  const [selectedJobId, setSelectedJobId] = useState<string | null>(jobs[0]?.job_id ?? null);
  const [liveEventsByJob, setLiveEventsByJob] = useState<Record<string, JobEvent[]>>({});
  const [liveStatusByJob, setLiveStatusByJob] = useState<Record<string, string>>({});

  const selectedJob = jobs.find((j) => j.job_id === selectedJobId) ?? jobs[0] ?? null;
  const activeJobId = selectedJob?.job_id ?? null;

  useEffect(() => {
    if (!activeJobId) {
      return;
    }
    const unsub = subscribeJobEvents(
      apiConfig,
      activeJobId,
      (ev) => {
        setLiveStatusByJob((prev) => ({ ...prev, [activeJobId]: 'streaming' }));
        setLiveEventsByJob((prev) => ({
          ...prev,
          [activeJobId]: [...(prev[activeJobId] ?? []), ev],
        }));
      },
      (err) => {
        setLiveStatusByJob((prev) => ({ ...prev, [activeJobId]: `error: ${err}` }));
      },
    );
    return unsub;
  }, [activeJobId, apiConfig]);

  const streamEvents: JobEvent[] = !selectedJob
    ? []
    : [...(selectedJob.events ?? []), ...(liveEventsByJob[selectedJob.job_id] ?? [])];

  const streamStatus = !selectedJob
    ? 'idle'
    : (liveStatusByJob[selectedJob.job_id] ?? 'connecting');

  return (
    <section id="panel-governance" className="stack-md">
      <div className="page-header" style={{ marginBlockEnd: '0.5rem' }}>
        <div>
          <h1>Governance, Audit Trail &amp; Async Job SSE Monitor</h1>
          <p className="page-subtitle">
            Riwayat revisi PSIR terkunci (<span className="mono">/api/v1/psir/history</span>), log kepatuhan
            otorisasi (<span className="mono">/api/v1/audit/logs</span>), serta pemantauan job asinkron via
            Server-Sent Events (<span className="mono">/api/v1/jobs/&#123;id&#125;/events</span>).
          </p>
        </div>
        <button
          id="governance-refresh-btn"
          type="button"
          className="btn btn-outlined"
          onClick={onRefresh}
          disabled={loading}
        >
          <RefreshCw size={15} aria-hidden="true" />
          <span>{loading ? 'Menyegarkan…' : 'Segarkan Data'}</span>
        </button>
      </div>

      {/* Async Job Monitor + Live SSE Stream */}
      <div className="grid-2">
        <div className="surface-card">
          <div className="row-between" style={{ marginBlockEnd: '0.75rem' }}>
            <h2 className="section-title" style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', margin: 0 }}>
              <Activity size={17} aria-hidden="true" /> Antrean Async Jobs
            </h2>
            <span className="chip chip-neutral tnum">{jobs.length} job</span>
          </div>

          {jobs.length === 0 ? (
            <p className="section-desc" style={{ marginBlockEnd: 0 }}>
              Belum ada async job tercatat pada server FastAPI.
            </p>
          ) : (
            <div
              className="table-wrap scroller"
              tabIndex={0}
              role="region"
              aria-label="Tabel antrean async jobs"
            >
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Job ID</th>
                    <th>Jenis</th>
                    <th>Stage</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {jobs.map((job) => (
                    <tr
                      key={job.job_id}
                      className={`clickable ${selectedJob?.job_id === job.job_id ? 'selected' : ''}`}
                      onClick={() => setSelectedJobId(job.job_id)}
                    >
                      <td className="mono">
                        <strong>{job.job_id}</strong>
                      </td>
                      <td className="mono" style={{ fontSize: '0.76rem' }}>
                        {job.kind}
                      </td>
                      <td>{job.progress_stage}</td>
                      <td>
                        <span className={`chip ${decisionChip(job.status)}`}>{job.status}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="surface-card">
          <div className="row-between" style={{ marginBlockEnd: '0.75rem' }}>
            <h2 className="section-title" style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', margin: 0 }}>
              <Radio size={17} aria-hidden="true" /> Live SSE Event Stream
            </h2>
            <span className="chip chip-primary mono">{streamStatus}</span>
          </div>

          <div
            className="code-pane scroller"
            role="log"
            aria-live="polite"
            style={{ minBlockSize: '11rem', maxBlockSize: '18rem' }}
          >
            {streamEvents.length === 0
              ? 'Pilih salah satu job di sebelah kiri untuk memantau event verifikasi & solver secara real-time.'
              : streamEvents
                  .map((e) => `[${e.timestamp.slice(11, 19)}] (${e.stage}) ${e.message}`)
                  .join('\n')}
          </div>
        </div>
      </div>

      {/* PSIR Revision History + Audit Log */}
      <div className="grid-2-eq">
        <div className="surface-card">
          <div className="row-between" style={{ marginBlockEnd: '0.75rem' }}>
            <h2 className="section-title" style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', margin: 0 }}>
              <History size={17} aria-hidden="true" /> Riwayat Revisi PSIR Terkunci
            </h2>
            <span className="chip chip-neutral tnum">{revisions.length} revisi</span>
          </div>
          {revisions.length === 0 ? (
            <p className="section-desc" style={{ marginBlockEnd: 0 }}>
              Belum ada revisi PSIR tersimpan di basis data server.
            </p>
          ) : (
            <div
              className="table-wrap scroller"
              tabIndex={0}
              role="region"
              aria-label="Tabel riwayat revisi PSIR terkunci"
            >
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Problem ID</th>
                    <th>Rev</th>
                    <th>Authority</th>
                    <th>SHA-256</th>
                  </tr>
                </thead>
                <tbody>
                  {revisions.map((rev, idx) => (
                    <tr key={`${rev.problem_id}-${rev.revision}-${idx}`}>
                      <td className="mono">
                        <strong>{rev.problem_id}</strong>
                      </td>
                      <td className="mono tnum">v{rev.revision}</td>
                      <td>{rev.authority || '—'}</td>
                      <td className="mono" style={{ fontSize: '0.74rem', whiteSpace: 'nowrap' }} title={rev.psir_sha256}>
                        {rev.psir_sha256.slice(0, 10)}…
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="surface-card">
          <div className="row-between" style={{ marginBlockEnd: '0.75rem' }}>
            <h2 className="section-title" style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', margin: 0 }}>
              <ShieldCheck size={17} aria-hidden="true" /> Compliance Audit Trail
            </h2>
            <span className="chip chip-neutral tnum">{auditLogs.length} entri</span>
          </div>
          {auditLogs.length === 0 ? (
            <p className="section-desc" style={{ marginBlockEnd: 0 }}>
              Belum ada entri audit kepatuhan tercatat pada server.
            </p>
          ) : (
            <div
              className="table-wrap scroller"
              tabIndex={0}
              role="region"
              aria-label="Tabel compliance audit trail"
            >
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Waktu</th>
                    <th>Aksi</th>
                    <th>Subjek / Role</th>
                    <th>Keputusan</th>
                  </tr>
                </thead>
                <tbody>
                  {auditLogs.map((log, idx) => (
                    <tr key={log.id ?? idx}>
                      <td className="mono" style={{ fontSize: '0.74rem', whiteSpace: 'nowrap' }}>
                        {typeof log.created_at === 'string' && log.created_at.length >= 19
                          ? log.created_at.slice(11, 19)
                          : (log.created_at ?? '—')}
                      </td>
                      <td className="mono" style={{ fontSize: '0.74rem' }}>
                        {log.action}
                      </td>
                      <td style={{ fontSize: '0.76rem' }}>
                        <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 5 }}>
                          <span>{log.actor || '—'}</span>
                          <span className="chip chip-neutral" style={{ fontSize: '0.68rem', paddingBlock: 1, paddingInline: 6 }}>
                            {log.role}
                          </span>
                        </div>
                      </td>
                      <td>
                        <span className={`chip ${decisionChip(log.decision)}`}>{log.decision}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
