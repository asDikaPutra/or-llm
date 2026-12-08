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
  GenerateAndSolveResponse,
  HealthResponse,
  JobRecord,
  LLMProvider,
  PSIRRevisionRecord,
  PSVEConfirmedHandoff,
  PSVEDraftExtractionResult,
  PSVEReport,
  PrivacyPreviewResponse,
  PromptMode,
  TraceBundle,
  WorkspaceTab,
} from './types/mmve';

function makeWelcomeMessages(): ChatMessage[] {
  return [
    {
      id: 'welcome-1',
      role: 'assistant',
      timestamp: new Date().toISOString(),
      mode: 'system',
      text:
        'Tulis kebutuhan masalah optimasi Anda (LP, IP, atau MILP) di bawah. Gunakan mode "Ekstrak & PSVE" untuk verifikasi spesifikasi PSV-01..PSV-10, "Brainstorm OR" untuk memetakan keputusan & kendala terlebih dahulu, atau "Revisi PSIR" untuk memperbarui aturan aktif.',
    },
  ];
}

function makeMessageId(): string {
  return typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : `msg-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

export function App() {
  const [activeTab, setActiveTab] = useState<WorkspaceTab>('workbench');
  const [activeStep, setActiveStep] = useState<1 | 2 | 3 | 4>(1);
  const [promptMode, setPromptMode] = useState<PromptMode>('extract');
  const [messages, setMessages] = useState<ChatMessage[]>(() => makeWelcomeMessages());
  const [apiBaseUrl, setApiBaseUrl] = useState<string>('');
  const [apiKey, setApiKey] = useState<string>('');
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);

  const [requirementsText, setRequirementsText] = useState<string>('');
  const [provider, setProvider] = useState<LLMProvider>('gemini');
  const [modelName, setModelName] = useState<string>('gemini-3.5-flash-lite');
  const [privacyEnabled, setPrivacyEnabled] = useState<boolean>(true);

  const [extraction, setExtraction] = useState<PSVEDraftExtractionResult | null>(null);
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
        id: makeMessageId(),
        timestamp: new Date().toISOString(),
      },
    ]);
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
    setRequirementsText('');
    setExtraction(null);
    setPsir(null);
    setTraceBundle(null);
    setPsveReport(null);
    setHandoff(null);
    setSolveResponse(null);
    setPrivacyPreview(null);
    setErrorBanner(null);
    setPromptMode('extract');
    setActiveStep(1);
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
          text: 'Berikut hasil framing terstruktur dari LLM untuk masalah optimasi Anda:',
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
          text: 'Belum ada PSIR aktif yang bisa direvisi. Jalankan "Ekstrak & PSVE" terlebih dahulu.',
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
          setPsveReport({
            ...psveReport,
            gate: {
              ...psveReport.gate,
              user_confirmation: 'INVALIDATED',
              gate_action: 'RECONFIRM_REQUIRED',
              can_proceed_to_mmve: false,
              reasons: [`Revisi v${res.revision} pada ${targetReqId} memerlukan konfirmasi ulang 3-hash.`],
            },
          });
        }
        appendMessage({
          role: 'assistant',
          mode: 'revise',
          text: `Aturan ${targetReqId} diperbarui di server menjadi revisi v${res.revision} (baseline="draft"). Konfirmasi sebelumnya dibatalkan sesuai kebijakan fail-closed.`,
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

    // Mode 3: Extract & PSVE Verification
    setHandoff(null);
    setSolveResponse(null);
    setBusyStage('extract');
    try {
      const ext = await apiPsveExtract(apiConfig, {
        user_requirements: text,
        language: 'id',
        max_repairs: 2,
        provider,
        model_name: modelName.trim() || undefined,
      });
      setExtraction(ext);
      setPsir(ext.psir);
      setTraceBundle(ext.trace_bundle);
      setPsveReport(ext.psve_report);
      setPrivacyPreview(null);
      if (ext.psir) {
        try {
          const prev = await apiPrivacyPreview(apiConfig, ext.psir);
          setPrivacyPreview(prev);
        } catch {
          // Non-blocking: user can refresh Privacy Preview later
        }
      }
      appendMessage({
        role: 'assistant',
        mode: 'extract',
        text: ext.summary,
        psveSummary: ext.psve_report
          ? {
              problemId: String(ext.psir?.problem_id ?? 'draft_psir'),
              specValidation: ext.psve_report.gate.specification_validation,
              feasibility: ext.psve_report.diagnostics.feasibility,
              gateAction: ext.psve_report.gate.gate_action,
              attemptsUsed: ext.attempts_used,
              conflictMus: ext.psve_report.diagnostics.conflict_mus,
              openQuestionsCount: ext.psve_report.unresolved_questions.length,
            }
          : null,
      });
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

  const handleConfirmSpecification = async (payload: {
    confirmedBy: string;
    confirmedAssumptions: string[];
    resolvedQuestions: Array<{ id: string; answer: string }>;
    acknowledgedDiagnostics: Array<{ diagnostic_code: string; acknowledged_note: string }>;
  }) => {
    if (!psir || !traceBundle || !psveReport) return;
    setErrorBanner(null);
    setBusyStage('confirm');

    try {
      const res = await apiPsveConfirm(apiConfig, {
        draft_psir: psir,
        trace_bundle: traceBundle,
        confirmed_by: payload.confirmedBy,
        confirmed_assumptions: payload.confirmedAssumptions,
        resolved_questions: payload.resolvedQuestions,
        acknowledged_diagnostics: payload.acknowledgedDiagnostics,
      });
      setPsveReport(res.psve_report);
      if (res.handoff) {
        setPsir(res.handoff.psir);
        setTraceBundle(res.handoff.trace_bundle);
        setHandoff(res.handoff);
        try {
          const prev = await apiPrivacyPreview(apiConfig, res.handoff.psir);
          setPrivacyPreview(prev);
        } catch {
          // Non-blocking
        }
      } else {
        setHandoff(null);
        setErrorBanner(res.psve_report.gate.reasons.join(' '));
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyStage(null);
    }
  };

  const handleRunGenerateAndSolve = async () => {
    if (!handoff) return;
    setErrorBanner(null);
    setBusyStage('solve');

    try {
      const res = await apiGenerateAndSolve(apiConfig, {
        confirmed_psir: handoff.psir,
        psir_sha256: handoff.psir_sha256,
        psve_handoff: handoff,
        require_psve_handoff: true,
        provider,
        model_name: modelName.trim() || undefined,
        max_repairs: 3,
        privacy_enabled: privacyEnabled,
      });
      setSolveResponse(res);
      if (res.solve && !res.solve.blocked_by_gate) {
        appendMessage({
          role: 'assistant',
          mode: 'system',
          text: `MMVE formal gate lulus (${res.generation.status}) dan HiGHS selesai memecahkan model.`,
          solveSummary: {
            solverStatus: res.solve.solver_result?.status ?? 'DONE',
            objectiveValue: res.solve.solver_result?.objective_value ?? null,
            solutionVerification: res.solve.solution_verification?.status ?? 'VERIFIED',
          },
        });
        setActiveStep(4);
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyStage(null);
    }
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
            activeStep={activeStep}
            onSelectStep={setActiveStep}
            promptMode={promptMode}
            onChangePromptMode={setPromptMode}
            messages={messages}
            requirementsText={requirementsText}
            onChangeRequirementsText={setRequirementsText}
            provider={provider}
            onChangeProvider={setProvider}
            modelName={modelName}
            onChangeModelName={setModelName}
            privacyEnabled={privacyEnabled}
            onTogglePrivacy={setPrivacyEnabled}
            extraction={extraction}
            psir={psir}
            traceBundle={traceBundle}
            psveReport={psveReport}
            handoff={handoff}
            solveResponse={solveResponse}
            busyStage={busyStage}
            errorBanner={errorBanner}
            onSubmitPrompt={(txt, m, reqId) => void handleSubmitPrompt(txt, m, reqId)}
            onResetSession={handleResetSession}
            onConfirmSpecification={(p) => void handleConfirmSpecification(p)}
            onRunGenerateAndSolve={() => void handleRunGenerateAndSolve()}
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
            onOpenWorkbench={() => {
              setActiveTab('workbench');
              setActiveStep(1);
            }}
          />
        )}

        {activeTab === 'privacy' && (
          <PrivacyProxyView
            psir={psir}
            handoff={handoff}
            privacyPreview={privacyPreview}
            loading={busyStage === 'privacy'}
            onRefreshPreview={() => void handleRefreshPrivacy()}
            onOpenWorkbench={() => {
              setActiveTab('workbench');
              setActiveStep(1);
            }}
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
