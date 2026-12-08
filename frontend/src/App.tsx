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
  type DemoScenarioPreset,
} from './data/demoScenarios';
import {
  apiFetchAuditLogs,
  apiFetchHistory,
  apiFetchJobs,
  apiGenerateAndSolve,
  apiPrivacyPreview,
  apiPsveConfirm,
  apiPsveExtract,
  checkApiHealth,
} from './services/apiClient';
import type {
  AuditLogRecord,
  ConnectionMode,
  GenerateAndSolveResponse,
  HealthResponse,
  JobRecord,
  PSIRRevisionRecord,
  PSVEConfirmedHandoff,
  PSVEDraftExtractionResult,
  PSVEReport,
  PrivacyPreviewResponse,
  TraceBundle,
  WorkspaceTab,
} from './types/mmve';

export function App() {
  const [activeTab, setActiveTab] = useState<WorkspaceTab>('workbench');
  const [activeStep, setActiveStep] = useState<1 | 2 | 3 | 4>(1);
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

  const handleRunExtraction = async () => {
    setErrorBanner(null);
    setHandoff(null);
    setSolveResponse(null);

    if (mode === 'demo') {
      const preset = DEMO_SCENARIOS.find((p) => p.id === selectedPresetId) ?? DEMO_SCENARIOS[0];
      setExtraction(preset.extraction);
      setPsir(preset.extraction.psir);
      setTraceBundle(preset.extraction.trace_bundle);
      setPsveReport(preset.extraction.psve_report);
      if (preset.extraction.psir) {
        setPrivacyPreview(buildOfflinePrivacyPreview(preset.extraction.psir));
      }
      setActiveStep(2);
      return;
    }

    setBusyStage('extract');
    try {
      const ext = await apiPsveExtract(apiConfig, {
        user_requirements: requirementsText,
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
      setActiveStep(2);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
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
            onRunExtraction={() => void handleRunExtraction()}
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
