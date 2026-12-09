import { useCallback, useEffect, useMemo, useState } from 'react';
import { GovernanceView } from './components/GovernanceView';
import { PrivacyProxyView } from './components/PrivacyProxyView';
import { PsveStudioView } from './components/PsveStudioView';
import { TopBar } from './components/TopBar';
import { WorkbenchView } from './components/WorkbenchView';
import {
  ApiError,
  apiBrainstorm,
  apiFetchAuditLogs,
  apiFetchHistory,
  apiFetchJobs,
  apiGenerateAndSolve,
  apiPrivacyPreview,
  apiPsveConfirm,
  apiPsveExtract,
  apiRevisePsir,
  checkApiHealth,
} from './services/apiClient';
import type {
  AuditLogRecord,
  ChatMessage,
  ConfirmationSubmitPayload,
  GenerateAndSolveResponse,
  HealthResponse,
  JobRecord,
  LLMProvider,
  PSIRRevisionRecord,
  PSVEConfirmedHandoff,
  PSVEReport,
  PSVRuleResult,
  PrivacyPreviewResponse,
  PromptMode,
  ReadableFormulation,
  TraceBundle,
  WorkspaceTab,
} from './types/mmve';

const SPEC_RULE_IDS = new Set(['PSV-01', 'PSV-02', 'PSV-03', 'PSV-04', 'PSV-05', 'PSV-06']);
const APPROVER_STORAGE_KEY = 'or_llm_approver_name';

function loadSavedApprover(): string {
  try {
    return window.localStorage.getItem(APPROVER_STORAGE_KEY) ?? '';
  } catch {
    return '';
  }
}

function makeWelcomeMessages(): ChatMessage[] {
  return [
    {
      id: 'welcome-1',
      role: 'assistant',
      timestamp: new Date().toISOString(),
      mode: 'system',
      text:
        'Halo! Ceritakan masalah optimasi Anda (LP, IP, atau MILP) langsung di sini. Saya akan mengekstrak formulasi matematika yang mudah dibaca, memverifikasi keakuratannya dengan PSVE & Z3, lalu menghitung solusi optimal HiGHS (< 1 detik setelah konfirmasi) lengkap dengan Simulator What-If instan.',
    },
  ];
}

function makeId(): string {
  return typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : `id-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function summarizeRuleEvidence(rule: PSVRuleResult): string {
  const ev = rule.evidence ?? {};
  const list = (Array.isArray(ev.issues) ? ev.issues : Array.isArray(ev.errors) ? ev.errors : []) as Array<unknown>;
  if (list.length > 0) {
    const first = list[0];
    if (typeof first === 'string') return first;
    if (first && typeof first === 'object') {
      const rec = first as Record<string, unknown>;
      return String(rec.message ?? rec.reason ?? rec.code ?? JSON.stringify(rec));
    }
  }
  if (typeof ev.reason === 'string' && ev.reason.trim()) return ev.reason;
  if (Array.isArray(ev.unmapped_numbers) && ev.unmapped_numbers.length > 0) {
    const nums = (ev.unmapped_numbers as Array<Record<string, unknown>>)
      .map((u) => String(u.raw_text ?? ''))
      .filter(Boolean);
    return `Angka pada teks sumber belum terpetakan di disposisi: ${nums.join(', ')}.`;
  }
  if (Array.isArray(ev.omitted_quantitative_clauses) && ev.omitted_quantitative_clauses.length > 0) {
    const first = ev.omitted_quantitative_clauses[0] as Record<string, unknown>;
    return `Klausa kuantitatif belum terhubung ke PSIR: "${String(first.text ?? '')}".`;
  }
  if (Array.isArray(ev.dead_data_pointers) && ev.dead_data_pointers.length > 0) {
    return `Data PSIR tidak dipakai oleh aturan atau objektif: ${(ev.dead_data_pointers as string[]).join(', ')}.`;
  }
  if (Array.isArray(ev.pre01_issues) && ev.pre01_issues.length > 0) {
    const first = ev.pre01_issues[0] as Record<string, unknown>;
    return String(first.message ?? first.code ?? 'Skema PSIR tidak valid.');
  }
  if (Array.isArray(ev.pre03_issues) && ev.pre03_issues.length > 0) {
    const first = ev.pre03_issues[0] as Record<string, unknown>;
    return String(first.message ?? first.code ?? 'Struktur matematis PSIR belum konsisten.');
  }
  return `Status ${rule.status} pada modul ${rule.module}.`;
}

function buildPsveDraftCard(
  draftId: string,
  psir: Record<string, unknown> | null,
  traceBundle: TraceBundle | null,
  report: PSVEReport,
  attemptsUsed: number,
  readableFormulation: ReadableFormulation | null,
): NonNullable<ChatMessage['psveDraft']> {
  const assumptionStmtById = new Map<string, string>();
  if (psir && Array.isArray(psir.assumptions)) {
    for (const raw of psir.assumptions) {
      if (raw && typeof raw === 'object') {
        const rec = raw as Record<string, unknown>;
        const id = String(rec.id ?? '').trim();
        const stmt = String(rec.statement ?? '').trim();
        if (id) assumptionStmtById.set(id, stmt || id);
      }
    }
  }

  const pendingAssumptions = (report.pending_assumptions ?? [])
    .map((item) => {
      if (typeof item === 'string') {
        const id = item.trim();
        return {
          id,
          statement: assumptionStmtById.get(id) ?? `Asumsi usulan (${id}) dari spesifikasi.`,
        };
      }
      const rec = item as unknown as Record<string, unknown>;
      const id = String(rec.id ?? '').trim();
      const stmt = String(rec.statement ?? '').trim() || assumptionStmtById.get(id) || id;
      return { id, statement: stmt };
    })
    .filter((a) => a.id.length > 0);

  const unresolvedQuestions = (report.unresolved_questions ?? [])
    .map((q) => ({
      id: String(q.id ?? '').trim(),
      question: String(q.question ?? 'Mohon klarifikasi parameter ini.').trim(),
    }))
    .filter((q) => q.id.length > 0);

  const failedRuleNotes = report.rules
    .filter((r) => SPEC_RULE_IDS.has(r.rule_id) && (r.status === 'FAILED' || r.status === 'UNSUPPORTED'))
    .map((r) => ({ ruleId: r.rule_id, detail: summarizeRuleEvidence(r) }));

  const inconclusiveRules = report.rules
    .filter((r) => SPEC_RULE_IDS.has(r.rule_id) && r.status === 'INCONCLUSIVE')
    .map((r) => ({ ruleId: r.rule_id, module: r.module, detail: summarizeRuleEvidence(r) }));

  return {
    draftId,
    problemId: String(psir?.problem_id ?? 'draft_psir'),
    attemptsUsed,
    specValidation: report.gate.specification_validation,
    feasibility: report.diagnostics.feasibility,
    boundedness: report.diagnostics.boundedness,
    gateAction: report.gate.gate_action,
    conflictMus: report.diagnostics.conflict_mus ?? [],
    renderedMarkdown: report.explanation?.rendered_spec_markdown ?? '',
    readableFormulation,
    failedRuleNotes,
    inconclusiveRules,
    pendingAssumptions,
    unresolvedQuestions,
    hasIrrelevantDispositions: Boolean(traceBundle?.dispositions.some((d) => d.status === 'IRRELEVANT')),
    corpusSha256: report.corpus_sha256,
    psirSha256: report.psir_sha256,
    reportSha256: report.report_sha256,
  };
}

function formatConfirmFailureDetails(report: PSVEReport): string {
  const parts: string[] = [];
  const r10 = report.rules.find((r) => r.rule_id === 'PSV-10');
  const ev = r10?.evidence ?? {};
  const missingA = Array.isArray(ev.missing_assumptions) ? (ev.missing_assumptions as string[]) : [];
  const missingQ = Array.isArray(ev.missing_questions) ? (ev.missing_questions as string[]) : [];
  const missingD = Array.isArray(ev.missing_diagnostic_acks) ? (ev.missing_diagnostic_acks as string[]) : [];
  const missingM = Array.isArray(ev.missing_manual_overrides) ? (ev.missing_manual_overrides as string[]) : [];

  if (missingA.length > 0) parts.push(`Asumsi belum disetujui: ${missingA.join(', ')}`);
  if (missingQ.length > 0) parts.push(`Pertanyaan belum dijawab: ${missingQ.join(', ')}`);
  if (missingD.length > 0) parts.push(`Diagnostik belum diakui: ${missingD.join(', ')}`);
  if (missingM.length > 0) parts.push(`Tinjauan manual belum disetujui: ${missingM.join(', ')}`);

  if (parts.length > 0) return parts.join(' · ');
  return report.gate.reasons.join(' ') || `Gate status: ${report.gate.gate_action}`;
}

export function App() {
  const [activeTab, setActiveTab] = useState<WorkspaceTab>('workbench');
  const [promptMode, setPromptMode] = useState<PromptMode>('extract');
  const [messages, setMessages] = useState<ChatMessage[]>(() => makeWelcomeMessages());
  const [requirementsHistory, setRequirementsHistory] = useState<string[]>([]);
  const [latestDraftId, setLatestDraftId] = useState<string | null>(null);
  const [defaultApprover, setDefaultApprover] = useState<string>(() => loadSavedApprover());

  const [apiBaseUrl, setApiBaseUrl] = useState<string>('');
  const [apiKey, setApiKey] = useState<string>('');
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);

  const [requirementsText, setRequirementsText] = useState<string>('');
  const [provider, setProvider] = useState<LLMProvider>('gemini');
  const [modelName, setModelName] = useState<string>('gemini-3.5-flash-lite');
  const [privacyEnabled, setPrivacyEnabled] = useState<boolean>(true);

  const [psir, setPsir] = useState<Record<string, unknown> | null>(null);
  const [traceBundle, setTraceBundle] = useState<TraceBundle | null>(null);
  const [psveReport, setPsveReport] = useState<PSVEReport | null>(null);
  const [handoff, setHandoff] = useState<PSVEConfirmedHandoff | null>(null);
  const [solveResponse, setSolveResponse] = useState<GenerateAndSolveResponse | null>(null);

  const [privacyPreview, setPrivacyPreview] = useState<PrivacyPreviewResponse | null>(null);
  const [revisions, setRevisions] = useState<PSIRRevisionRecord[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogRecord[]>([]);
  const [jobs, setJobs] = useState<JobRecord[]>([]);

  const [busyStage, setBusyStage] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const apiConfig = useMemo(() => ({ baseUrl: apiBaseUrl, apiKey }), [apiBaseUrl, apiKey]);

  const appendMessage = (msg: Omit<ChatMessage, 'id' | 'timestamp'>) => {
    setMessages((prev) => [
      ...prev,
      {
        ...msg,
        id: makeId(),
        timestamp: new Date().toISOString(),
      },
    ]);
  };

  const handleSaveApprover = (name: string) => {
    setDefaultApprover(name);
    try {
      window.localStorage.setItem(APPROVER_STORAGE_KEY, name);
    } catch {
      // ignore storage quota / privacy mode errors
    }
  };

  const handleCheckHealth = useCallback(async () => {
    try {
      const h = await checkApiHealth(apiConfig);
      setHealth(h);
      setHealthError(null);
    } catch (err) {
      setHealth(null);
      setHealthError(err instanceof Error ? err.message : String(err));
    }
  }, [apiConfig]);

  useEffect(() => {
    const controller = new AbortController();
    checkApiHealth(apiConfig, controller.signal)
      .then((h) => {
        setHealth(h);
        setHealthError(null);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setHealth(null);
        setHealthError(err instanceof Error ? err.message : String(err));
      });
    return () => controller.abort();
  }, [apiConfig]);

  const handleResetSession = () => {
    setMessages(makeWelcomeMessages());
    setRequirementsHistory([]);
    setLatestDraftId(null);
    setRequirementsText('');
    setPsir(null);
    setTraceBundle(null);
    setPsveReport(null);
    setHandoff(null);
    setSolveResponse(null);
    setPrivacyPreview(null);
    setErrorBanner(null);
    setPromptMode('extract');
  };

  const handleRefreshPrivacy = useCallback(async () => {
    if (!psir) return;
    setBusyStage('privacy');
    setErrorBanner(null);
    try {
      const prev = await apiPrivacyPreview(apiConfig, psir);
      setPrivacyPreview(prev);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyStage(null);
    }
  }, [apiConfig, psir]);

  const handleRefreshGovernance = useCallback(async () => {
    setBusyStage('governance');
    setErrorBanner(null);
    try {
      const [hist, logs, jobList] = await Promise.all([
        apiFetchHistory(apiConfig),
        apiFetchAuditLogs(apiConfig),
        apiFetchJobs(apiConfig),
      ]);
      setRevisions(hist);
      setAuditLogs(logs);
      setJobs(jobList);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyStage(null);
    }
  }, [apiConfig]);

  const executeGenerateAndSolve = async (activeHandoff: PSVEConfirmedHandoff) => {
    setErrorBanner(null);
    setBusyStage('solve');
    try {
      const res = await apiGenerateAndSolve(apiConfig, {
        confirmed_psir: activeHandoff.psir,
        psir_sha256: activeHandoff.psir_sha256,
        psve_handoff: activeHandoff,
        require_psve_handoff: true,
        provider,
        model_name: modelName.trim() || undefined,
        max_repairs: 3,
        privacy_enabled: privacyEnabled,
      });
      setSolveResponse(res);

      if (res.solve && !res.solve.blocked_by_gate) {
        const solverRes = res.solve.solver_result;
        const win = res.generation.winning_result;
        const isDirect = res.proof_summary?.compile_mode === 'direct_deterministic';
        appendMessage({
          role: 'assistant',
          mode: 'system',
          text:
            solverRes?.status === 'OPTIMAL'
              ? isDirect
                ? 'Selesai instan via Direct Deterministic Compiler (0 token LLM tahap kedua) — diverifikasi penuh oleh Z3 Formal & HiGHS Solution Verifier:'
                : 'Verifikasi formal MMVE (Z3) lulus dan solusi optimal HiGHS telah diverifikasi secara independen:'
              : `Verifikasi formal MMVE (Z3) lulus (${res.generation.status}). Status solver HiGHS: ${solverRes?.status ?? 'SELESAI'}.`,
          solveResult: {
            generationStatus: res.generation.status,
            solverStatus: solverRes?.status ?? 'DONE',
            objectiveValue: solverRes?.objective_value ?? null,
            primalValues: solverRes?.primal_values ?? {},
            solveTimeMs: solverRes?.runtime_ms ?? solverRes?.solve_time_ms ?? 0,
            verificationStatus: res.solve.solution_verification?.status ?? 'VERIFIED',
            summary: res.solve.solution_verification?.summary || res.solve.message,
            attemptsUsed: win?.attempts_used ?? 1,
            tokensUsed: win?.total_tokens_used ?? 0,
            proofSummary: res.proof_summary ?? null,
            basePsir: activeHandoff.psir,
          },
        });
      } else {
        appendMessage({
          role: 'assistant',
          mode: 'system',
          text: 'Pipeline MMVE tidak dapat meloloskan kandidat model ke solver HiGHS:',
          guardrailBlocked: {
            code: res.generation.status || 'MMVE_GATE_BLOCKED',
            message: res.solve?.message || res.generation.summary,
          },
        });
      }
    } catch (err) {
      const code = err instanceof ApiError ? err.code : 'SOLVE_ERROR';
      const msg = err instanceof Error ? err.message : String(err);
      appendMessage({
        role: 'assistant',
        mode: 'system',
        text: 'Eksekusi MMVE / HiGHS gagal diproses:',
        guardrailBlocked: { code, message: msg },
      });
    } finally {
      setBusyStage(null);
    }
  };

  const handleSubmitPrompt = async (
    text: string,
    overrideMode?: PromptMode,
    targetReqId?: string,
  ) => {
    const activeMode = overrideMode ?? promptMode;
    setErrorBanner(null);
    appendMessage({ role: 'user', mode: activeMode, text });
    setRequirementsText('');

    // Mode 1: Brainstorm OR
    if (activeMode === 'brainstorm') {
      setBusyStage('brainstorm');
      try {
        const res = await apiBrainstorm(apiConfig, {
          user_input: text,
          provider,
          model_name: modelName.trim() || undefined,
        });
        appendMessage({
          role: 'assistant',
          mode: 'brainstorm',
          text: 'Berikut hasil framing terstruktur untuk masalah optimasi Anda:',
          brainstorm: res.proposal,
        });
      } catch (err) {
        const code = err instanceof ApiError ? err.code : 'BRAINSTORM_ERROR';
        const msg = err instanceof Error ? err.message : String(err);
        appendMessage({
          role: 'assistant',
          mode: 'brainstorm',
          text: 'Permintaan brainstorm ditolak atau gagal diproses:',
          guardrailBlocked: { code, message: msg },
        });
      } finally {
        setBusyStage(null);
      }
      return;
    }

    // Mode 2: Revise active PSIR requirement
    if (activeMode === 'revise') {
      if (!psir || !targetReqId) {
        appendMessage({
          role: 'assistant',
          mode: 'revise',
          text: 'Belum ada PSIR aktif yang bisa direvisi. Kirim kebutuhan optimasi terlebih dahulu.',
        });
        return;
      }
      setBusyStage('revise');
      try {
        const res = await apiRevisePsir(apiConfig, {
          psir,
          requirement_id: targetReqId,
          new_statement: text,
        });
        setPsir(res.draft_psir);
        setHandoff(null);
        setSolveResponse(null);
        if (psveReport) {
          const updatedReport: PSVEReport = {
            ...psveReport,
            gate: {
              ...psveReport.gate,
              user_confirmation: 'INVALIDATED',
              gate_action: 'RECONFIRM_REQUIRED',
              can_proceed_to_mmve: false,
              reasons: [`Revisi v${res.revision} pada ${targetReqId} memerlukan konfirmasi ulang 3-hash.`],
            },
          };
          setPsveReport(updatedReport);
        }
        appendMessage({
          role: 'assistant',
          mode: 'revise',
          text: `Aturan ${targetReqId} diperbarui di server menjadi revisi v${res.revision} (baseline="draft").`,
          revisionSummary: { requirementId: targetReqId, newRevision: res.revision },
        });
      } catch (err) {
        const code = err instanceof ApiError ? err.code : 'REVISE_ERROR';
        const msg = err instanceof Error ? err.message : String(err);
        appendMessage({
          role: 'assistant',
          mode: 'revise',
          text: 'Revisi PSIR gagal diproses:',
          guardrailBlocked: { code, message: msg },
        });
      } finally {
        setBusyStage(null);
      }
      return;
    }

    // Mode 3: Flowing Multi-Turn Optimization Chat (Extract & PSVE Verification)
    setHandoff(null);
    setSolveResponse(null);
    setBusyStage('extract');

    const nextHistory = [...requirementsHistory, text];
    const combinedPrompt =
      nextHistory.length === 1
        ? nextHistory[0]
        : `${nextHistory[0]}\n\nKlarifikasi & pembaruan lanjutan dari pengguna:\n${nextHistory
            .slice(1)
            .map((item) => `- ${item}`)
            .join('\n')}`;

    try {
      const ext = await apiPsveExtract(apiConfig, {
        user_requirements: combinedPrompt,
        language: 'id',
        max_repairs: 3,
        provider,
        model_name: modelName.trim() || undefined,
      });

      setRequirementsHistory(nextHistory);
      setPsir(ext.psir);
      setTraceBundle(ext.trace_bundle);
      setPsveReport(ext.psve_report);
      setPrivacyPreview(null);

      if (ext.psir) {
        apiPrivacyPreview(apiConfig, ext.psir)
          .then((prev) => setPrivacyPreview(prev))
          .catch(() => {});
      }

      if (ext.psve_report) {
        const draftId = makeId();
        setLatestDraftId(draftId);
        const draftCard = buildPsveDraftCard(
          draftId,
          ext.psir,
          ext.trace_bundle,
          ext.psve_report,
          ext.attempts_used,
          ext.readable_formulation ?? null,
        );
        const canConfirm =
          draftCard.specValidation === 'PASSED' || draftCard.specValidation === 'INCONCLUSIVE';
        const assistantCopy = !canConfirm
          ? 'Draft spesifikasi belum lulus pemeriksaan deterministik PSVE. Silakan lihat detail di bawah dan balas langsung di chat untuk meluruskan kebutuhan Anda:'
          : draftCard.unresolvedQuestions.length > 0
            ? 'Spesifikasi sudah saya pahami, tetapi masih ada pertanyaan klarifikasi sebelum kita kunci dan jalankan solver. Anda bisa menjawab langsung di kartu di bawah atau membalas lewat chat:'
            : draftCard.feasibility === 'INFEASIBLE'
              ? 'Spesifikasi sesuai dengan teks Anda, tetapi Z3 mendeteksi kontradiksi kendala (INFEASIBLE). Anda bisa memperbaiki kendala lewat chat atau mengakui diagnostik ini langsung di kartu bawah:'
              : 'Spesifikasi sudah diverifikasi PSVE dan siap dikunci. Tinjau formulasi matematikanya lalu klik "Setujui & Hitung Optimal (< 1 dtk)" di bawah (atau ketik perubahan jika masih ada revisi):';

        appendMessage({
          role: 'assistant',
          mode: 'extract',
          text: assistantCopy,
          psveDraft: draftCard,
        });
      } else {
        appendMessage({
          role: 'assistant',
          mode: 'extract',
          text: ext.summary || 'Ekstraksi selesai tanpa laporan PSVE.',
        });
      }
    } catch (err) {
      const code = err instanceof ApiError ? err.code : 'PSVE_EXTRACT_ERROR';
      const msg = err instanceof Error ? err.message : String(err);
      appendMessage({
        role: 'assistant',
        mode: 'extract',
        text: 'Ekstraksi PSVE ditolak atau gagal diproses:',
        guardrailBlocked: { code, message: msg },
      });
    } finally {
      setBusyStage(null);
    }
  };

  const handleConfirmSpecification = async (payload: ConfirmationSubmitPayload) => {
    if (!psir || !traceBundle || !psveReport) return;
    setErrorBanner(null);
    setBusyStage('confirm');

    const userNoteParts = [`Konfirmasi spesifikasi oleh ${payload.confirmedBy}`];
    if (payload.resolvedQuestions.length > 0) {
      userNoteParts.push(
        payload.resolvedQuestions.map((q) => `${q.id}: ${q.answer}`).join('; '),
      );
    }
    if (payload.confirmedAssumptions.length > 0) {
      userNoteParts.push(`Asumsi disetujui: ${payload.confirmedAssumptions.join(', ')}`);
    }
    appendMessage({
      role: 'user',
      mode: 'system',
      text: userNoteParts.join(' · '),
    });

    try {
      const res = await apiPsveConfirm(apiConfig, {
        draft_psir: psir,
        trace_bundle: traceBundle,
        confirmed_by: payload.confirmedBy,
        confirmed_assumptions: payload.confirmedAssumptions,
        resolved_questions: payload.resolvedQuestions,
        acknowledged_diagnostics: payload.acknowledgedDiagnostics,
        manual_review_overrides: payload.manualReviewOverrides,
      });

      setPsveReport(res.psve_report);

      if (res.handoff && res.can_proceed_to_mmve) {
        const lockedHandoff = res.handoff;
        setPsir(lockedHandoff.psir);
        setTraceBundle(lockedHandoff.trace_bundle);
        setHandoff(lockedHandoff);
        apiPrivacyPreview(apiConfig, lockedHandoff.psir)
          .then((prev) => setPrivacyPreview(prev))
          .catch(() => {});

        appendMessage({
          role: 'assistant',
          mode: 'system',
          text: payload.autoSolve
            ? 'Spesifikasi berhasil dikunci dengan 3-hash SHA-256. Menjalankan Direct Deterministic Compiler → Z3 Formal → HiGHS Solver…'
            : 'Spesifikasi berhasil dikunci dengan 3-hash SHA-256 dan siap masuk ke tahap MMVE & HiGHS.',
          confirmationReceipt: {
            confirmedBy: lockedHandoff.confirmed_by,
            evidenceLevel: lockedHandoff.evidence_level,
            gateAction: lockedHandoff.gate_action,
            corpusSha256: lockedHandoff.corpus_sha256,
            psirSha256: lockedHandoff.psir_sha256,
            confirmationSha256: lockedHandoff.confirmation_record_sha256,
          },
        });

        setBusyStage(null);
        if (payload.autoSolve) {
          await executeGenerateAndSolve(lockedHandoff);
        }
      } else {
        setHandoff(null);
        const detail = formatConfirmFailureDetails(res.psve_report);
        appendMessage({
          role: 'assistant',
          mode: 'system',
          text: 'Penguncian 3-hash belum dapat dilanjutkan oleh PSVE Gate:',
          guardrailBlocked: {
            code: res.gate_action || 'PSVE_CONFIRM_PENDING',
            message: detail,
          },
        });
        setBusyStage(null);
      }
    } catch (err) {
      const code = err instanceof ApiError ? err.code : 'PSVE_CONFIRM_ERROR';
      const msg = err instanceof Error ? err.message : String(err);
      appendMessage({
        role: 'assistant',
        mode: 'system',
        text: 'Terjadi kesalahan saat mengonfirmasi spesifikasi:',
        guardrailBlocked: { code, message: msg },
      });
      setBusyStage(null);
    }
  };

  const handleDownloadCertificate = () => {
    const cert = {
      certificate_version: '1.0.0',
      generated_at: new Date().toISOString(),
      psve_handoff: handoff,
      mmve_generation: solveResponse?.generation,
      solver_and_verification: solveResponse?.solve,
      proof_summary: solveResponse?.proof_summary,
    };
    const blob = new Blob([JSON.stringify(cert, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${String(psir?.problem_id ?? 'mmve')}_verification_certificate.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="app-shell">
      <TopBar
        activeTab={activeTab}
        onSelectTab={(tab) => {
          setActiveTab(tab);
          if (tab === 'governance') {
            void handleRefreshGovernance();
          }
          if (tab === 'privacy' && psir) {
            void handleRefreshPrivacy();
          }
        }}
        apiBaseUrl={apiBaseUrl}
        onChangeApiBaseUrl={setApiBaseUrl}
        apiKey={apiKey}
        onChangeApiKey={setApiKey}
        health={health}
        healthError={healthError}
        onCheckHealth={() => void handleCheckHealth()}
      />

      <main id="main-content" className="main-container">
        {activeTab === 'workbench' && (
          <WorkbenchView
            apiConfig={apiConfig}
            promptMode={promptMode}
            onChangePromptMode={setPromptMode}
            messages={messages}
            requirementsText={requirementsText}
            onChangeRequirementsText={setRequirementsText}
            hasActiveContext={requirementsHistory.length > 0}
            provider={provider}
            onChangeProvider={setProvider}
            modelName={modelName}
            onChangeModelName={setModelName}
            privacyEnabled={privacyEnabled}
            onTogglePrivacy={setPrivacyEnabled}
            defaultApprover={defaultApprover}
            onChangeDefaultApprover={handleSaveApprover}
            latestDraftId={latestDraftId}
            psir={psir}
            psveReport={psveReport}
            handoff={handoff}
            solveResponse={solveResponse}
            busyStage={busyStage}
            errorBanner={errorBanner}
            onSubmitPrompt={(txt, m, reqId) => void handleSubmitPrompt(txt, m, reqId)}
            onResetSession={handleResetSession}
            onConfirmSpecification={(p) => void handleConfirmSpecification(p)}
            onRunGenerateAndSolve={() => {
              if (handoff) void executeGenerateAndSolve(handoff);
            }}
            onDownloadCertificate={handleDownloadCertificate}
            onOpenPsveStudio={() => setActiveTab('psve')}
            onOpenPrivacyTab={() => {
              setActiveTab('privacy');
              if (psir) void handleRefreshPrivacy();
            }}
          />
        )}

        {activeTab === 'psve' && (
          <PsveStudioView
            psir={psir}
            traceBundle={traceBundle}
            report={psveReport}
            onOpenWorkbench={() => setActiveTab('workbench')}
          />
        )}

        {activeTab === 'privacy' && (
          <PrivacyProxyView
            psir={psir}
            handoff={handoff}
            privacyPreview={privacyPreview}
            loading={busyStage === 'privacy'}
            onRefreshPreview={() => void handleRefreshPrivacy()}
            onOpenWorkbench={() => setActiveTab('workbench')}
          />
        )}

        {activeTab === 'governance' && (
          <GovernanceView
            apiConfig={apiConfig}
            revisions={revisions}
            auditLogs={auditLogs}
            jobs={jobs}
            loading={busyStage === 'governance'}
            onRefresh={() => void handleRefreshGovernance()}
          />
        )}
      </main>
    </div>
  );
}

export default App;
