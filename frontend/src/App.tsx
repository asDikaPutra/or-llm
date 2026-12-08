import { useCallback, useMemo, useState } from 'react';
import { GovernanceView } from './components/GovernanceView';
import { PrivacyProxyView } from './components/PrivacyProxyView';
import { PsveStudioView } from './components/PsveStudioView';
import { TopBar } from './components/TopBar';
import { WorkbenchView } from './components/WorkbenchView';
import {
  DEMO_AUDIT_LOGS,
  DEMO_JOBS,
  DEMO_REVISIONS,
  DEMO_SCENARIOS,
  buildOfflineConfirmedHandoff,
  buildOfflinePrivacyPreview,
  matchDemoScenarioForPrompt,
  runOfflineBrainstorm,
  runOfflineGuardrailCheck,
  type DemoScenarioPreset,
} from './data/demoScenarios';
import {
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
  ConnectionMode,
  GenerateAndSolveResponse,
  HealthResponse,
  JobRecord,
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
        'Selamat datang di OR-LLM Verification Workbench. Tulis masalah optimasi Anda (LP, IP, atau MILP) di bawah — pilih "Ekstrak & PSVE" untuk langsung memverifikasi spesifikasi dengan PSV-01..10, "Brainstorm OR" untuk memetakan keputusan & kendala terlebih dahulu, atau "Revisi PSIR" untuk memperbarui aturan aktif.',
    },
  ];
}

export function App() {
  const [activeTab, setActiveTab] = useState<WorkspaceTab>('workbench');
  const [activeStep, setActiveStep] = useState<1 | 2 | 3 | 4>(1);
  const [promptMode, setPromptMode] = useState<PromptMode>('extract');
  const [messages, setMessages] = useState<ChatMessage[]>(() => makeWelcomeMessages());
  const [mode, setMode] = useState<ConnectionMode>('demo');
  const [apiBaseUrl, setApiBaseUrl] = useState<string>('');
  const [apiKey, setApiKey] = useState<string>('');
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);

  const [selectedPresetId, setSelectedPresetId] = useState<DemoScenarioPreset['id']>('PE01');
  const initialPreset = DEMO_SCENARIOS[0];
  const [requirementsText, setRequirementsText] = useState<string>(initialPreset.userRequirements);
  const [provider, setProvider] = useState<'gemini' | 'openai' | 'anthropic' | 'ollama' | 'mock'>('gemini');
  const [modelName, setModelName] = useState<string>('gemini-3.5-flash-lite');
  const [privacyEnabled, setPrivacyEnabled] = useState<boolean>(true);

  const [extraction, setExtraction] = useState<PSVEDraftExtractionResult | null>(initialPreset.extraction);
  const [psir, setPsir] = useState<Record<string, unknown> | null>(initialPreset.extraction.psir);
  const [traceBundle, setTraceBundle] = useState<TraceBundle | null>(initialPreset.extraction.trace_bundle);
  const [psveReport, setPsveReport] = useState<PSVEReport | null>(initialPreset.extraction.psve_report);
  const [handoff, setHandoff] = useState<PSVEConfirmedHandoff | null>(null);
  const [solveResponse, setSolveResponse] = useState<GenerateAndSolveResponse | null>(null);

  const [privacyPreview, setPrivacyPreview] = useState<PrivacyPreviewResponse | null>(() =>
    initialPreset.extraction.psir ? buildOfflinePrivacyPreview(initialPreset.extraction.psir) : null,
  );
  const [revisions, setRevisions] = useState<PSIRRevisionRecord[]>(DEMO_REVISIONS);
  const [auditLogs, setAuditLogs] = useState<AuditLogRecord[]>(DEMO_AUDIT_LOGS);
  const [jobs, setJobs] = useState<JobRecord[]>(DEMO_JOBS);

  const [busyStage, setBusyStage] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const apiConfig = useMemo(() => ({ baseUrl: apiBaseUrl, apiKey }), [apiBaseUrl, apiKey]);

  const appendMessage = (msg: Omit<ChatMessage, 'id' | 'timestamp'>) => {
    setMessages((prev) => [
      ...prev,
      {
        ...msg,
        id: `msg-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        timestamp: new Date().toISOString(),
      },
    ]);
  };

  const handleCheckHealth = useCallback(async () => {
    setHealthError(null);
    try {
      const h = await checkApiHealth(apiConfig);
      setHealth(h);
    } catch (err) {
      setHealth(null);
      setHealthError(err instanceof Error ? err.message : String(err));
    }
  }, [apiConfig]);

  const handleSelectPreset = (id: DemoScenarioPreset['id']) => {
    const preset = DEMO_SCENARIOS.find((p) => p.id === id) ?? DEMO_SCENARIOS[0];
    setSelectedPresetId(preset.id);
    setRequirementsText(preset.userRequirements);
    setExtraction(preset.extraction);
    setPsir(preset.extraction.psir);
    setTraceBundle(preset.extraction.trace_bundle);
    setPsveReport(preset.extraction.psve_report);
    setHandoff(null);
    setSolveResponse(null);
    setErrorBanner(null);
    if (preset.extraction.psir) {
      setPrivacyPreview(buildOfflinePrivacyPreview(preset.extraction.psir));
    }
  };

  const handleRefreshPrivacy = useCallback(async () => {
    if (!psir) return;
    if (mode === 'demo') {
      setPrivacyPreview(buildOfflinePrivacyPreview(psir));
      return;
    }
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
  }, [mode, apiConfig, psir]);

  const handleRefreshGovernance = useCallback(async () => {
    if (mode === 'demo') {
      setRevisions(DEMO_REVISIONS);
      setAuditLogs(DEMO_AUDIT_LOGS);
      setJobs(DEMO_JOBS);
      return;
    }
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
  }, [mode, apiConfig]);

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
      if (mode === 'demo') {
        const guard = runOfflineGuardrailCheck(text);
        if (!guard.allowed) {
          appendMessage({
            role: 'assistant',
            mode: 'brainstorm',
            text: 'Permintaan diblokir oleh Pre-LLM Input Guardrail (0 token terpakai).',
            guardrailBlocked: { code: guard.code ?? 'GUARDRAIL_BLOCKED', message: guard.message ?? '' },
          });
          return;
        }
        const proposal = runOfflineBrainstorm(text);
        appendMessage({
          role: 'assistant',
          mode: 'brainstorm',
          text: 'Berikut hasil framing terstruktur untuk masalah optimasi Anda:',
          brainstorm: proposal,
        });
        return;
      }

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
        const msg = err instanceof Error ? err.message : String(err);
        appendMessage({
          role: 'assistant',
          mode: 'brainstorm',
          text: 'Permintaan brainstorm ditolak atau gagal diproses:',
          guardrailBlocked: { code: 'API_OR_GUARDRAIL_ERROR', message: msg },
        });
      } finally {
        setBusyStage(null);
      }
      return;
    }

    // Mode 2: Revise active PSIR requirement
    if (activeMode === 'revise') {
      if (!psir) {
        appendMessage({
          role: 'assistant',
          mode: 'revise',
          text: 'Belum ada PSIR aktif yang bisa direvisi. Jalankan "Ekstrak & PSVE" terlebih dahulu.',
        });
        return;
      }
      const rid = targetReqId || 'R-MACH';
      if (mode === 'demo') {
        const updated = JSON.parse(JSON.stringify(psir)) as Record<string, unknown>;
        const nextRev = Number(updated.revision ?? 1) + 1;
        updated.revision = nextRev;
        updated.baseline = { status: 'draft' };
        if (Array.isArray(updated.requirements)) {
          for (const r of updated.requirements as Array<Record<string, unknown>>) {
            if (String(r.id) === rid) r.statement = text;
          }
        }
        setPsir(updated);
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
              reasons: [`Revisi v${nextRev} pada ${rid} memerlukan konfirmasi ulang 3-hash.`],
            },
          });
        }
        appendMessage({
          role: 'assistant',
          mode: 'revise',
          text: `Aturan ${rid} diperbarui menjadi revisi v${nextRev}. Sesuai kebijakan fail-closed, baseline direset ke "draft" dan konfirmasi sebelumnya dibatalkan.`,
          revisionSummary: { requirementId: rid, newRevision: nextRev },
        });
        return;
      }

      setBusyStage('revise');
      try {
        const res = await apiRevisePsir(apiConfig, {
          psir,
          requirement_id: rid,
          new_statement: text,
        });
        setPsir(res.draft_psir);
        setHandoff(null);
        setSolveResponse(null);
        appendMessage({
          role: 'assistant',
          mode: 'revise',
          text: `Aturan ${rid} diperbarui di server menjadi revisi v${res.revision} (baseline="draft").`,
          revisionSummary: { requirementId: rid, newRevision: res.revision },
        });
      } catch (err) {
        setErrorBanner(err instanceof Error ? err.message : String(err));
      } finally {
        setBusyStage(null);
      }
      return;
    }

    // Mode 3: Extract & PSVE Verification
    setHandoff(null);
    setSolveResponse(null);

    if (mode === 'demo') {
      const guard = runOfflineGuardrailCheck(text);
      if (!guard.allowed) {
        appendMessage({
          role: 'assistant',
          mode: 'extract',
          text: 'Input ditolak sebelum panggilan LLM oleh Pre-LLM Input Guardrail (0 token terpakai).',
          guardrailBlocked: { code: guard.code ?? 'GUARDRAIL_BLOCKED', message: guard.message ?? '' },
        });
        setAuditLogs((prev) => [
          {
            id: Date.now(),
            timestamp: new Date().toISOString(),
            subject: 'local-dev',
            role: 'operator',
            action: 'psve.extract',
            decision: guard.code ?? 'GUARDRAIL_BLOCKED',
            resource_id: 'user_prompt',
          },
          ...prev,
        ]);
        return;
      }

      const preset = matchDemoScenarioForPrompt(text, selectedPresetId);
      setSelectedPresetId(preset.id);
      setExtraction(preset.extraction);
      setPsir(preset.extraction.psir);
      setTraceBundle(preset.extraction.trace_bundle);
      setPsveReport(preset.extraction.psve_report);
      if (preset.extraction.psir) {
        setPrivacyPreview(buildOfflinePrivacyPreview(preset.extraction.psir));
      }
      const rep = preset.extraction.psve_report;
      appendMessage({
        role: 'assistant',
        mode: 'extract',
        text: preset.extraction.summary,
        psveSummary: rep
          ? {
              problemId: String(preset.extraction.psir?.problem_id ?? preset.id),
              specValidation: rep.gate.specification_validation,
              feasibility: rep.diagnostics.feasibility,
              gateAction: rep.gate.gate_action,
              attemptsUsed: preset.extraction.attempts_used,
              conflictMus: rep.diagnostics.conflict_mus,
              openQuestionsCount: rep.unresolved_questions.length,
            }
          : null,
      });
      return;
    }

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
      if (ext.psir) {
        try {
          const prev = await apiPrivacyPreview(apiConfig, ext.psir);
          setPrivacyPreview(prev);
        } catch {
          setPrivacyPreview(buildOfflinePrivacyPreview(ext.psir));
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
      const msg = err instanceof Error ? err.message : String(err);
      appendMessage({
        role: 'assistant',
        mode: 'extract',
        text: 'Ekstraksi PSVE ditolak atau gagal:',
        guardrailBlocked: { code: 'PSVE_EXTRACT_ERROR', message: msg },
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
      if (mode === 'demo') {
        const res = await buildOfflineConfirmedHandoff({
          psir,
          traceBundle,
          report: psveReport,
          confirmedBy: payload.confirmedBy,
          confirmedAssumptions: payload.confirmedAssumptions,
          resolvedQuestions: payload.resolvedQuestions,
          acknowledgedDiagnostics: payload.acknowledgedDiagnostics,
        });
        setPsveReport(res.report);
        if (res.handoff) {
          setPsir(res.handoff.psir);
          setTraceBundle(res.handoff.trace_bundle);
          setHandoff(res.handoff);
          setPrivacyPreview(buildOfflinePrivacyPreview(res.handoff.psir));
          setAuditLogs((prev) => [
            {
              id: Date.now(),
              timestamp: new Date().toISOString(),
              subject: payload.confirmedBy,
              role: 'approver',
              action: 'psve.confirm',
              decision: 'ALLOW_TO_MMVE',
              resource_id: String(res.handoff?.psir.problem_id ?? ''),
            },
            ...prev,
          ]);
        } else {
          setHandoff(null);
          setErrorBanner(res.report.gate.reasons.join(' '));
        }
      } else {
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
            setPrivacyPreview(buildOfflinePrivacyPreview(res.handoff.psir));
          }
        } else {
          setHandoff(null);
          setErrorBanner(res.psve_report.gate.reasons.join(' '));
        }
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyStage(null);
    }
  };

  const handleSimulateTamper = () => {
    if (!psir || !psveReport) return;
    const mutated = JSON.parse(JSON.stringify(psir)) as Record<string, unknown>;
    mutated.revision = Number(mutated.revision ?? 1) + 1;
    setPsir(mutated);
    setHandoff(null);
    setSolveResponse(null);
    setPsveReport({
      ...psveReport,
      rules: psveReport.rules.map((r) =>
        r.rule_id === 'PSV-10'
          ? {
              ...r,
              status: 'FAILED',
              evidence: { reason: 'psir_sha256 mismatch pasca-mutasi (P18).' },
            }
          : r,
      ),
      gate: {
        ...psveReport.gate,
        user_confirmation: 'INVALIDATED',
        gate_action: 'RECONFIRM_REQUIRED',
        can_proceed_to_mmve: false,
        evidence_level: 'invalidated_after_edit',
        reasons: ['PSIR diubah setelah konfirmasi (P18): 3-hash ConfirmationRecord tidak lagi valid.'],
      },
    });
  };

  const handleRunGenerateAndSolve = async () => {
    if (!handoff) return;
    setErrorBanner(null);
    setBusyStage('solve');

    try {
      if (mode === 'demo') {
        const preset = DEMO_SCENARIOS.find((p) => p.id === selectedPresetId) ?? DEMO_SCENARIOS[0];
        setSolveResponse(preset.expectedSolve);
        setAuditLogs((prev) => [
          {
            id: Date.now(),
            timestamp: new Date().toISOString(),
            subject: 'local-dev',
            role: 'admin',
            action: 'mmve.generate_and_solve',
            decision: preset.expectedSolve.generation.status,
            resource_id: String(handoff.psir.problem_id ?? ''),
          },
          ...prev,
        ]);
        appendMessage({
          role: 'assistant',
          mode: 'system',
          text: `MMVE formal gate lulus (${preset.expectedSolve.generation.status}) dan HiGHS selesai memecahkan model.`,
          solveSummary: {
            solverStatus: preset.expectedSolve.solve?.solver_result?.status ?? 'DONE',
            objectiveValue: preset.expectedSolve.solve?.solver_result?.objective_value ?? null,
            solutionVerification: preset.expectedSolve.solve?.solution_verification?.status ?? 'VERIFIED',
          },
        });
        setActiveStep(4);
      } else {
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
          setActiveStep(4);
        }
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
          if (tab === 'governance' && mode === 'live') {
            void handleRefreshGovernance();
          }
          if (tab === 'privacy') {
            void handleRefreshPrivacy();
          }
        }}
        mode={mode}
        onChangeMode={(next) => {
          setMode(next);
          setErrorBanner(null);
          if (next === 'live') {
            void handleCheckHealth();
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
            mode={mode}
            activeStep={activeStep}
            onSelectStep={setActiveStep}
            promptMode={promptMode}
            onChangePromptMode={setPromptMode}
            messages={messages}
            selectedPresetId={selectedPresetId}
            onSelectPreset={handleSelectPreset}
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
            onConfirmSpecification={(p) => void handleConfirmSpecification(p)}
            onSimulateTamper={handleSimulateTamper}
            onRunGenerateAndSolve={() => void handleRunGenerateAndSolve()}
            onOpenPsveStudio={() => setActiveTab('psve')}
            onOpenPrivacyTab={() => {
              setActiveTab('privacy');
              void handleRefreshPrivacy();
            }}
          />
        )}

        {activeTab === 'psve' && (
          <PsveStudioView psir={psir} traceBundle={traceBundle} report={psveReport} />
        )}

        {activeTab === 'privacy' && (
          <PrivacyProxyView
            psir={psir}
            handoff={handoff}
            privacyPreview={privacyPreview}
            loading={busyStage === 'privacy'}
            onRefreshPreview={() => void handleRefreshPrivacy()}
          />
        )}

        {activeTab === 'governance' && (
          <GovernanceView
            mode={mode}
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
