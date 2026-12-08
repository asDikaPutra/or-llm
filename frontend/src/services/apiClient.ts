import type {
  AuditLogRecord,
  BrainstormProposal,
  GenerateAndSolveResponse,
  GuardrailAudit,
  HealthResponse,
  JobEvent,
  JobRecord,
  PSIRRevisionRecord,
  PSVEConfirmedHandoff,
  PSVEDraftExtractionResult,
  PSVEReport,
  PrivacyPreviewResponse,
  TraceBundle,
} from '../types/mmve';

export interface ApiClientConfig {
  baseUrl: string;
  apiKey?: string;
}

function buildHeaders(apiKey?: string): Record<string, string> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
  };
  if (apiKey && apiKey.trim()) {
    headers['X-API-Key'] = apiKey.trim();
  }
  return headers;
}

function normalizeUrl(baseUrl: string, path: string): string {
  const trimmed = baseUrl.trim().replace(/\/+$/, '');
  return trimmed ? `${trimmed}${path}` : path;
}

async function requestJson<T>(
  cfg: ApiClientConfig,
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const res = await fetch(normalizeUrl(cfg.baseUrl, path), {
    ...init,
    headers: {
      ...buildHeaders(cfg.apiKey),
      ...(init.headers as Record<string, string> | undefined),
    },
  });
  const text = await res.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }
  }
  if (!res.ok) {
    const detail =
      parsed && typeof parsed === 'object' && 'detail' in parsed
        ? (parsed as { detail: unknown }).detail
        : text || `HTTP ${res.status}`;
    const msg = typeof detail === 'string' ? detail : JSON.stringify(detail);
    throw new Error(`HTTP ${res.status}: ${msg}`);
  }
  return parsed as T;
}

export async function checkApiHealth(cfg: ApiClientConfig): Promise<HealthResponse> {
  return requestJson<HealthResponse>(cfg, '/health', { method: 'GET' });
}

export async function apiGuardrailCheck(
  cfg: ApiClientConfig,
  text: string,
): Promise<GuardrailAudit> {
  return requestJson<GuardrailAudit>(cfg, '/api/v1/guardrails/check', {
    method: 'POST',
    body: JSON.stringify({ text }),
  });
}

export async function apiBrainstorm(
  cfg: ApiClientConfig,
  payload: {
    user_input: string;
    provider?: 'gemini' | 'openai' | 'anthropic' | 'ollama' | 'mock';
    model_name?: string;
  },
): Promise<{ proposal: BrainstormProposal; guardrail_audit: GuardrailAudit }> {
  return requestJson(cfg, '/api/v1/psir/brainstorm', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function apiRevisePsir(
  cfg: ApiClientConfig,
  payload: {
    psir: Record<string, unknown>;
    requirement_id: string;
    new_statement: string;
    data_updates?: Record<string, unknown>;
  },
): Promise<{ draft_psir: Record<string, unknown>; revision: number }> {
  return requestJson(cfg, '/api/v1/psir/revise', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function apiPsveExtract(
  cfg: ApiClientConfig,
  payload: {
    user_requirements: string;
    language?: 'id' | 'en' | 'mixed';
    max_repairs?: number;
    provider?: 'gemini' | 'openai' | 'anthropic' | 'ollama' | 'mock';
    model_name?: string;
  },
): Promise<PSVEDraftExtractionResult> {
  return requestJson<PSVEDraftExtractionResult>(cfg, '/api/v1/psve/extract', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function apiPsveVerify(
  cfg: ApiClientConfig,
  psir: Record<string, unknown>,
  traceBundle: TraceBundle,
): Promise<PSVEReport> {
  return requestJson<PSVEReport>(cfg, '/api/v1/psve/verify', {
    method: 'POST',
    body: JSON.stringify({ psir, trace_bundle: traceBundle }),
  });
}

export async function apiPsveConfirm(
  cfg: ApiClientConfig,
  payload: {
    draft_psir: Record<string, unknown>;
    trace_bundle: TraceBundle;
    confirmed_by: string;
    confirmed_assumptions: string[];
    resolved_questions: Array<{ id: string; answer: string }>;
    acknowledged_diagnostics: Array<{ diagnostic_code: string; acknowledged_note: string }>;
  },
): Promise<{
  can_proceed_to_mmve: boolean;
  gate_action: string;
  psve_report: PSVEReport;
  handoff: PSVEConfirmedHandoff | null;
}> {
  return requestJson(cfg, '/api/v1/psve/confirm', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function apiPrivacyPreview(
  cfg: ApiClientConfig,
  psir: Record<string, unknown>,
): Promise<PrivacyPreviewResponse> {
  return requestJson<PrivacyPreviewResponse>(cfg, '/api/v1/privacy/preview', {
    method: 'POST',
    body: JSON.stringify({
      psir,
      privacy_config: {
        enabled: true,
        anonymize_entities: true,
        anonymize_numbers: true,
        scrub_prose: true,
        redact_declarative_prose: true,
        enforce_egress_leak_check: true,
      },
    }),
  });
}

export async function apiGenerateAndSolve(
  cfg: ApiClientConfig,
  payload: {
    confirmed_psir: Record<string, unknown>;
    psir_sha256?: string;
    psve_handoff?: PSVEConfirmedHandoff | null;
    require_psve_handoff?: boolean;
    provider?: 'gemini' | 'openai' | 'anthropic' | 'ollama' | 'mock';
    model_name?: string;
    max_repairs?: number;
    privacy_enabled?: boolean;
  },
): Promise<GenerateAndSolveResponse> {
  return requestJson<GenerateAndSolveResponse>(cfg, '/api/v1/generate-and-solve', {
    method: 'POST',
    body: JSON.stringify({
      confirmed_psir: payload.confirmed_psir,
      psir_sha256: payload.psir_sha256,
      psve_handoff: payload.psve_handoff ?? null,
      require_psve_handoff: Boolean(payload.require_psve_handoff),
      provider: payload.provider ?? 'gemini',
      model_name: payload.model_name || null,
      max_repairs: payload.max_repairs ?? 3,
      solve_after_verify: true,
      privacy_config: {
        enabled: payload.privacy_enabled ?? true,
        anonymize_entities: true,
        anonymize_numbers: true,
        scrub_prose: true,
        redact_declarative_prose: true,
        enforce_egress_leak_check: true,
      },
    }),
  });
}

export async function apiFetchHistory(cfg: ApiClientConfig): Promise<PSIRRevisionRecord[]> {
  const res = await requestJson<{ total: number; revisions: PSIRRevisionRecord[] }>(
    cfg,
    '/api/v1/psir/history',
    { method: 'GET' },
  );
  return res.revisions ?? [];
}

export async function apiFetchAuditLogs(cfg: ApiClientConfig): Promise<AuditLogRecord[]> {
  const res = await requestJson<{ total: number; logs: AuditLogRecord[] }>(
    cfg,
    '/api/v1/audit/logs',
    { method: 'GET' },
  );
  return res.logs ?? [];
}

export async function apiFetchJobs(cfg: ApiClientConfig): Promise<JobRecord[]> {
  const res = await requestJson<{ total: number; jobs: JobRecord[] }>(
    cfg,
    '/api/v1/jobs',
    { method: 'GET' },
  );
  return res.jobs ?? [];
}

export function subscribeJobEvents(
  cfg: ApiClientConfig,
  jobId: string,
  onEvent: (ev: JobEvent) => void,
  onError?: (err: string) => void,
): () => void {
  const controller = new AbortController();
  const url = normalizeUrl(cfg.baseUrl, `/api/v1/jobs/${encodeURIComponent(jobId)}/events`);

  (async () => {
    try {
      const res = await fetch(url, {
        headers: buildHeaders(cfg.apiKey),
        signal: controller.signal,
      });
      if (!res.ok || !res.body) {
        onError?.(`SSE connection failed (HTTP ${res.status})`);
        return;
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const chunks = buffer.split('\n\n');
        buffer = chunks.pop() ?? '';
        for (const chunk of chunks) {
          const dataLine = chunk
            .split('\n')
            .find((l) => l.startsWith('data:'));
          if (!dataLine) continue;
          const raw = dataLine.slice(5).trim();
          try {
            const parsed = JSON.parse(raw) as Partial<JobEvent>;
            onEvent({
              timestamp: parsed.timestamp ?? new Date().toISOString(),
              stage: parsed.stage ?? 'event',
              message: parsed.message ?? raw,
            });
          } catch {
            onEvent({
              timestamp: new Date().toISOString(),
              stage: 'stream',
              message: raw,
            });
          }
        }
      }
    } catch (err) {
      if (!controller.signal.aborted) {
        onError?.(err instanceof Error ? err.message : String(err));
      }
    }
  })();

  return () => controller.abort();
}
