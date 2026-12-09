/* Strict TypeScript contracts mirroring FastAPI /api/v1 & mmve.psve / mmve.solver */

export type WorkspaceTab = 'workbench' | 'psve' | 'privacy' | 'governance';
export type PromptMode = 'extract' | 'brainstorm' | 'revise';
export type LLMProvider = 'gemini' | 'openai' | 'anthropic' | 'ollama';

export interface EditableParameter {
  pointer: string;
  label: string;
  value: number;
  display_value: string;
}

export interface ReadableVariable {
  id: string;
  domain: string;
  domain_label: string;
  axes_members: string[][];
  bounds: string;
  unit: string;
}

export interface ReadableConstraint {
  id: string;
  statement: string;
  equation: string;
  relation: string;
  relation_symbol: string;
  rhs_value: number | null;
  source_quote: string;
}

export interface ReadableFormulation {
  problem_id: string;
  objective_direction: string;
  objective_label: string;
  objective_equation: string;
  variables: ReadableVariable[];
  constraints: ReadableConstraint[];
  editable_parameters: EditableParameter[];
}

export interface ConstraintAuditRow {
  id: string;
  statement: string;
  equation: string;
  substituted: string;
  lhs_value: number;
  rhs_value: number;
  relation_symbol: string;
  slack: number;
  utilization_pct: number | null;
  is_binding: boolean;
  violation: number;
  passed: boolean;
}

export interface ProofLayerItem {
  layer: string;
  title: string;
  status: string;
  detail: string;
}

export interface ProofSummary {
  compile_mode: 'direct_deterministic' | 'llm_verified' | string;
  total_ms: number;
  max_violation: number;
  objective_value: number | null;
  formulation: ReadableFormulation;
  constraint_audit: ConstraintAuditRow[];
  proof_layers: ProofLayerItem[];
}

export interface WhatIfResponse {
  elapsed_ms: number;
  blocked_by_gate: boolean;
  gate_decision: string;
  solver_status: string;
  objective_value: number | null;
  primal_values: Record<string, number>;
  verification_status: string | null;
  proof_summary: ProofSummary | null;
  message: string;
}

export interface BrainstormProposal {
  problem_framing: string;
  recommended_model_class: 'LP' | 'IP' | 'MILP' | 'NEEDS_REFORMULATION';
  candidate_decisions: string[];
  candidate_objectives: string[];
  candidate_constraints: string[];
  clarifying_questions: string[];
  scope_notes: string;
}

export interface GuardrailAudit {
  allowed: boolean;
  intent: string;
  sanitized_text: string;
  warnings: string[];
  violation?: {
    code: string;
    category: string;
    message: string;
  } | null;
}

export interface ManualReviewOverride {
  rule_id: string;
  item_ref: string;
  reviewer_decision: 'accepted_after_review' | 'rejected_after_review';
  justification: string;
}

export interface ConfirmationSubmitPayload {
  confirmedBy: string;
  confirmedAssumptions: string[];
  resolvedQuestions: Array<{ id: string; answer: string }>;
  acknowledgedDiagnostics: Array<{ diagnostic_code: string; acknowledged_note: string }>;
  manualReviewOverrides: ManualReviewOverride[];
  autoSolve: boolean;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  timestamp: string;
  mode: PromptMode | 'system';
  text: string;
  guardrailBlocked?: { code: string; message: string } | null;
  brainstorm?: BrainstormProposal | null;
  psveDraft?: {
    draftId: string;
    problemId: string;
    attemptsUsed: number;
    specValidation: PSVEReport['gate']['specification_validation'];
    feasibility: MathematicalDiagnostics['feasibility'];
    boundedness: MathematicalDiagnostics['boundedness'];
    gateAction: PSVEGateDecision['gate_action'];
    conflictMus: string[];
    renderedMarkdown: string;
    readableFormulation: ReadableFormulation | null;
    failedRuleNotes: Array<{ ruleId: string; detail: string }>;
    inconclusiveRules: Array<{ ruleId: string; module: string; detail: string }>;
    pendingAssumptions: Array<{ id: string; statement: string }>;
    unresolvedQuestions: Array<{ id: string; question: string }>;
    hasIrrelevantDispositions: boolean;
    corpusSha256: string;
    psirSha256: string;
    reportSha256: string;
  } | null;
  confirmationReceipt?: {
    confirmedBy: string;
    evidenceLevel: string;
    gateAction: string;
    corpusSha256: string;
    psirSha256: string;
    confirmationSha256: string;
  } | null;
  revisionSummary?: {
    requirementId: string;
    newRevision: number;
  } | null;
  solveResult?: {
    generationStatus: string;
    solverStatus: string;
    objectiveValue: number | null;
    primalValues: Record<string, number>;
    solveTimeMs: number;
    verificationStatus: string;
    summary: string;
    attemptsUsed: number;
    tokensUsed: number;
    proofSummary: ProofSummary | null;
    basePsir: Record<string, unknown> | null;
  } | null;
}

export interface SourceCorpusEntry {
  source_id: string;
  kind?: string;
  language?: string;
  text: string;
  source_sha256: string;
}

export interface SourceSpan {
  span_id: string;
  source_id: string;
  char_start: number;
  char_end: number;
  exact_quote: string;
}

export type DispositionStatus =
  | 'MAPPED'
  | 'DERIVED'
  | 'IRRELEVANT'
  | 'AMBIGUOUS'
  | 'UNMAPPED'
  | 'UNSUPPORTED';

export interface DispositionRecord {
  item_id: string;
  item_kind: 'number' | 'entity' | 'clause' | 'unit_phrase';
  span_id: string;
  raw_text: string;
  normalized_rational?: string | null;
  status: DispositionStatus;
  target_pointers?: string[];
  derivation_id?: string | null;
  question_id?: string | null;
  justification?: string;
}

export interface DerivationProof {
  derivation_id: string;
  source_span_ids: string[];
  raw_values: string[];
  raw_unit?: string;
  operation: string;
  exact_factor?: string | null;
  target_pointer: string;
  target_value: string;
  target_unit?: string;
}

export interface RequirementTraceLink {
  requirement_id: string;
  epistemic_origin: string;
  source_span_ids: string[];
  assumption_id?: string | null;
  entity_value_bindings?: Array<{
    entity: string;
    target_pointer: string;
    expected_value: string;
  }>;
}

export interface ConfirmationRecord {
  source_sha256: string;
  psir_sha256: string;
  verification_report_sha256: string;
  confirmed_by: string;
  confirmed_at: string;
  confirmed_assumptions: string[];
  resolved_questions: Array<{ id: string; answer: string }>;
  acknowledged_diagnostics: Array<{ diagnostic_code: string; acknowledged_note: string }>;
  manual_review_overrides?: ManualReviewOverride[];
}

export interface TraceBundle {
  psve_trace_version: string;
  sources: SourceCorpusEntry[];
  spans: SourceSpan[];
  dispositions: DispositionRecord[];
  derivations: DerivationProof[];
  requirement_links: RequirementTraceLink[];
  objective_link: {
    objective_id: string;
    epistemic_origin: string;
    source_span_ids: string[];
    entity_value_bindings?: Array<{
      entity: string;
      target_pointer: string;
      expected_value: string;
    }>;
  };
  decision_field_links: Array<{
    field_id: string;
    domain_origin: string;
    nonnegativity_origin?: string;
    source_span_ids: string[];
    assumption_id?: string | null;
    question_id?: string | null;
  }>;
  data_units?: Record<string, Record<string, number>>;
  confirmation_record?: ConfirmationRecord | null;
}

export interface PSVRuleResult {
  rule_id: string;
  module: string;
  severity: 'BLOCKING' | 'CLARIFICATION' | 'DIAGNOSTIC' | 'ADVISORY';
  status: 'PASSED' | 'FAILED' | 'INCONCLUSIVE' | 'UNSUPPORTED' | 'NOT_APPLICABLE';
  elapsed_ms: number;
  evidence: Record<string, unknown>;
}

export interface MathematicalDiagnostics {
  feasibility: 'FEASIBLE' | 'INFEASIBLE' | 'UNKNOWN';
  boundedness: 'BOUNDED' | 'UNBOUNDED' | 'NOT_APPLICABLE' | 'UNKNOWN';
  cardinality_hint: 'MULTIPLE' | 'SINGLETON' | 'EMPTY' | 'UNKNOWN';
  conflict_mus: string[];
  mus_minimality_verified: boolean | null;
  implied_finite_bounds?: Record<string, Record<string, boolean>>;
  feasible_witness?: Record<string, unknown> | null;
}

export interface PSVEExplanationCard {
  rendered_spec_markdown: string;
  concrete_examples: Array<Record<string, unknown>>;
  explanation_sha256: string;
}

export interface PSVEGateDecision {
  specification_validation: 'PASSED' | 'FAILED' | 'INCONCLUSIVE' | 'UNSUPPORTED';
  mathematical_diagnostics: MathematicalDiagnostics;
  user_confirmation: 'CONFIRMED' | 'PENDING' | 'INVALIDATED';
  gate_action:
    | 'ALLOW_TO_MMVE'
    | 'ALLOW_TO_MMVE_WITH_MANUAL_AUDIT'
    | 'CLARIFY_OR_CONFIRM'
    | 'ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM'
    | 'MANUAL_REVIEW_REQUIRED'
    | 'RECONFIRM_REQUIRED'
    | 'REPAIR_EXTRACTOR'
    | 'BLOCK_UNSUPPORTED';
  can_proceed_to_mmve: boolean;
  evidence_level: string;
  reasons: string[];
}

export interface PSVEReport {
  psve_version: string;
  corpus_sha256: string;
  psir_sha256: string;
  report_sha256: string;
  rules: PSVRuleResult[];
  diagnostics: MathematicalDiagnostics;
  pending_assumptions: string[];
  unresolved_questions: Array<Record<string, unknown>>;
  explanation: PSVEExplanationCard | null;
  gate: PSVEGateDecision;
}

export interface PSVEConfirmedHandoff {
  psir: Record<string, unknown>;
  trace_bundle: TraceBundle;
  psve_report: PSVEReport;
  corpus_sha256: string;
  psir_sha256: string;
  verification_report_sha256: string;
  confirmation_record_sha256: string;
  evidence_level: string;
  gate_action: string;
  diagnostics_acknowledged: boolean;
  confirmed_by: string;
  source_documents: string[];
}

export interface PSVEExtractionAttempt {
  attempt: number;
  psir_sha256?: string | null;
  specification_validation?: string | null;
  gate_action?: string | null;
  failed_rules: string[];
  parse_error?: string | null;
  elapsed_ms: number;
  tokens_used: number;
}

export interface PSVEDraftExtractionResult {
  psir: Record<string, unknown> | null;
  trace_bundle: TraceBundle | null;
  psve_report: PSVEReport | null;
  readable_formulation?: ReadableFormulation | null;
  source_corpus_sha256: string;
  gate_action: string;
  specification_validation: string;
  attempts_used: number;
  max_repairs: number;
  total_tokens_used: number;
  history: PSVEExtractionAttempt[];
  guardrail_warnings: string[];
  detected_intent: string;
  ready_for_human_confirmation: boolean;
  blocked_unsupported: boolean;
  summary: string;
}

export interface PrivacyPreviewResponse {
  anonymized_psir: Record<string, unknown>;
  summary: {
    entities_pseudonymized: number;
    numeric_parameters_substituted: number;
  };
}

export interface MMVERuleSummary {
  rule_id: string;
  module: string;
  status: string;
  method?: string;
}

export interface AttemptRecord {
  attempt: number;
  mir_sha256?: string | null;
  gate_decision: string;
  evidence_level: string;
  failed_rules: string[];
  inconclusive_rules: string[];
  parse_error?: string | null;
  elapsed_ms: number;
  tokens_used: number;
}

export interface PipelineResult {
  status: 'VERIFIED' | 'NEEDS_CLARIFICATION' | 'NEEDS_HUMAN_REVIEW';
  psir_sha256: string;
  psir_revision?: number | null;
  attempts_used: number;
  max_repairs: number;
  total_tokens_used: number;
  privacy_mode_used: boolean;
  privacy_summary: Record<string, number>;
  psve_verified: boolean;
  psve_evidence_level?: string | null;
  psve_confirmation_sha256?: string | null;
  verified_mir?: Record<string, unknown> | null;
  verified_mapping?: Array<Record<string, unknown>> | null;
  final_report?: {
    gate: {
      decision: string;
      evidence_level: string;
      policy: string;
      reasons?: string[];
    };
    vacuity?: {
      feasible_region_empty: boolean;
    };
    rules: MMVERuleSummary[];
  } | null;
  history: AttemptRecord[];
  human_review_reason: string;
}

export interface EndToEndSolveResult {
  blocked_by_gate: boolean;
  gate_decision: string;
  compiled_summary?: {
    num_variables: number;
    num_constraints: number;
    sense: string;
    model_class: string;
  } | null;
  solver_result?: {
    solver_name?: string;
    solver?: string;
    status: string;
    objective_value: number | null;
    primal_values: Record<string, number>;
    runtime_ms?: number;
    solve_time_ms?: number;
  } | null;
  solution_verification?: {
    status: string;
    max_constraint_violation?: number;
    mir_objective?: string | null;
    psir_objective?: string | null;
    summary?: string;
  } | null;
  message: string;
}

export interface GenerateAndSolveResponse {
  generation: {
    status: string;
    selected_candidate_index: number | null;
    candidates_tried: number;
    selected_patterns: string[];
    winning_result: PipelineResult | null;
    all_candidate_results: PipelineResult[];
    summary: string;
  };
  solve: EndToEndSolveResult | null;
  proof_summary?: ProofSummary | null;
}

export interface HealthResponse {
  status: string;
  service: string;
  api_version: string;
  mmve_version: string;
  solver_backend: string;
  solver_version: string;
  database_dialect: string;
  auth_enabled: boolean;
}

export interface JobEvent {
  timestamp: string;
  stage: string;
  message: string;
}

export interface JobRecord {
  job_id: string;
  kind: 'VERIFY' | 'SOLVE' | 'GENERATE_AND_SOLVE';
  status: 'QUEUED' | 'RUNNING' | 'SUCCEEDED' | 'FAILED' | 'CANCELLED';
  progress_stage: string;
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
  events?: JobEvent[];
  error?: string | null;
}

export interface PSIRRevisionRecord {
  id?: string | number;
  tenant_id?: string;
  problem_id: string;
  revision: number;
  psir_sha256: string;
  status?: string;
  authority?: string | null;
  created_at: string;
}

export interface AuditLogRecord {
  id?: string | number;
  tenant_id?: string;
  request_id?: string | null;
  actor: string;
  role: string;
  action: string;
  decision: string;
  resource_id?: string | null;
  details?: Record<string, unknown>;
  created_at: string;
}
