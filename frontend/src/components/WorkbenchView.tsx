import { ShieldAlert } from 'lucide-react';
import type {
  ChatMessage,
  ConfirmationSubmitPayload,
  GenerateAndSolveResponse,
  LLMProvider,
  PSVEConfirmedHandoff,
  PSVEReport,
  PromptMode,
} from '../types/mmve';
import type { ApiClientConfig } from '../services/apiClient';
import { PromptComposerPanel } from './PromptComposerPanel';

interface WorkbenchViewProps {
  apiConfig: ApiClientConfig;
  promptMode: PromptMode;
  onChangePromptMode: (m: PromptMode) => void;
  messages: ChatMessage[];
  requirementsText: string;
  onChangeRequirementsText: (txt: string) => void;
  hasActiveContext: boolean;
  provider: LLMProvider;
  onChangeProvider: (p: LLMProvider) => void;
  modelName: string;
  onChangeModelName: (m: string) => void;
  privacyEnabled: boolean;
  onTogglePrivacy: (v: boolean) => void;
  defaultApprover: string;
  onChangeDefaultApprover: (name: string) => void;
  latestDraftId: string | null;
  psir: Record<string, unknown> | null;
  psveReport: PSVEReport | null;
  handoff: PSVEConfirmedHandoff | null;
  solveResponse: GenerateAndSolveResponse | null;
  busyStage: string | null;
  errorBanner: string | null;
  onSubmitPrompt: (text: string, overrideMode?: PromptMode, targetReqId?: string) => void;
  onResetSession: () => void;
  onConfirmSpecification: (payload: ConfirmationSubmitPayload) => void;
  onRunGenerateAndSolve: () => void;
  onDownloadCertificate: () => void;
  onOpenPsveStudio: () => void;
  onOpenPrivacyTab: () => void;
}

export function WorkbenchView({
  apiConfig,
  promptMode,
  onChangePromptMode,
  messages,
  requirementsText,
  onChangeRequirementsText,
  hasActiveContext,
  provider,
  onChangeProvider,
  modelName,
  onChangeModelName,
  privacyEnabled,
  onTogglePrivacy,
  defaultApprover,
  onChangeDefaultApprover,
  latestDraftId,
  psir,
  psveReport,
  handoff,
  solveResponse,
  busyStage,
  errorBanner,
  onSubmitPrompt,
  onResetSession,
  onConfirmSpecification,
  onRunGenerateAndSolve,
  onDownloadCertificate,
  onOpenPsveStudio,
  onOpenPrivacyTab,
}: WorkbenchViewProps) {
  return (
    <section id="panel-workbench" className="stack-sm">
      {errorBanner && (
        <div className="alert-banner error" role="alert" style={{ marginBlockEnd: 0 }}>
          <ShieldAlert size={18} aria-hidden="true" style={{ flexShrink: 0, marginBlockStart: 2 }} />
          <div>{errorBanner}</div>
        </div>
      )}

      <PromptComposerPanel
        apiConfig={apiConfig}
        promptMode={promptMode}
        onChangePromptMode={onChangePromptMode}
        messages={messages}
        draftText={requirementsText}
        onChangeDraftText={onChangeRequirementsText}
        hasActiveContext={hasActiveContext}
        provider={provider}
        onChangeProvider={onChangeProvider}
        modelName={modelName}
        onChangeModelName={onChangeModelName}
        privacyEnabled={privacyEnabled}
        onTogglePrivacy={onTogglePrivacy}
        defaultApprover={defaultApprover}
        onChangeDefaultApprover={onChangeDefaultApprover}
        latestDraftId={latestDraftId}
        psir={psir}
        psveReport={psveReport}
        handoff={handoff}
        solveResponse={solveResponse}
        busyStage={busyStage}
        onSubmitPrompt={onSubmitPrompt}
        onConfirmSpecification={onConfirmSpecification}
        onRunGenerateAndSolve={onRunGenerateAndSolve}
        onDownloadCertificate={onDownloadCertificate}
        onResetSession={onResetSession}
        onOpenPsveStudio={onOpenPsveStudio}
        onOpenPrivacyTab={onOpenPrivacyTab}
      />
    </section>
  );
}
