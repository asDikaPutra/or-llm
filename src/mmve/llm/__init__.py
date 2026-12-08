"""Phase 8 LangChain + LangGraph LLM orchestration layer for MMVE."""

from mmve.llm.extractor import (
    brainstorm_optimization_problem,
    confirm_psir,
    extract_draft_psir,
    revise_psir_requirement,
)
from mmve.llm.gemini_rest import DEFAULT_GEMINI_MODEL, GeminiAIStudioChatModel
from mmve.llm.generator import build_repair_feedback, generate_candidate_bundle
from mmve.llm.graph import MMVEGraphState, build_mmve_langgraph, run_llm_verification_pipeline
from mmve.llm.guardrails import (
    GuardrailAudit,
    GuardrailConfig,
    GuardrailViolation,
    GuardrailViolationError,
    InputIntent,
    audit_psir_numeric_grounding,
    check_input_guardrails,
    check_output_size_guardrail,
    classify_or_intent,
    enforce_input_guardrails,
)
from mmve.llm.mock_models import ScriptedChatModel
from mmve.llm.model_gen_engine import (
    ClarificationReport,
    ModelGenerationEngine,
    MultiCandidateGenerationResult,
)
from mmve.llm.patterns import (
    PATTERN_LIBRARY,
    ModelingPattern,
    format_patterns_for_prompt,
    select_relevant_patterns,
)
from mmve.llm.privacy import (
    PRIVACY_MODE_GUIDANCE,
    PrivacyConfig,
    PrivacyLeakError,
    PrivacyVault,
    RehydrationAuditResult,
    anonymize_psir,
    anonymize_repair_feedback,
    assert_no_secret_leak,
    audit_rehydrated_bundle,
    rehydrate_decision_mapping,
    rehydrate_mir,
)
from mmve.llm.prompts import BRAINSTORM_PROMPT, EXTRACTION_PROMPT, GENERATION_PROMPT, REPAIR_PROMPT
from mmve.llm.schemas import (
    AttemptRecord,
    BrainstormProposal,
    CandidateBundle,
    DraftPSIRProposal,
    PipelineOutcomeStatus,
    PipelineResult,
    RepairFeedback,
)

__all__ = [
    "AttemptRecord",
    "BRAINSTORM_PROMPT",
    "BrainstormProposal",
    "CandidateBundle",
    "ClarificationReport",
    "DEFAULT_GEMINI_MODEL",
    "DraftPSIRProposal",
    "EXTRACTION_PROMPT",
    "GENERATION_PROMPT",
    "GeminiAIStudioChatModel",
    "GuardrailAudit",
    "GuardrailConfig",
    "GuardrailViolation",
    "GuardrailViolationError",
    "InputIntent",
    "MMVEGraphState",
    "ModelGenerationEngine",
    "ModelingPattern",
    "MultiCandidateGenerationResult",
    "PATTERN_LIBRARY",
    "PRIVACY_MODE_GUIDANCE",
    "PipelineOutcomeStatus",
    "PipelineResult",
    "PrivacyConfig",
    "PrivacyLeakError",
    "PrivacyVault",
    "REPAIR_PROMPT",
    "RehydrationAuditResult",
    "RepairFeedback",
    "ScriptedChatModel",
    "anonymize_psir",
    "anonymize_repair_feedback",
    "assert_no_secret_leak",
    "audit_psir_numeric_grounding",
    "audit_rehydrated_bundle",
    "brainstorm_optimization_problem",
    "build_mmve_langgraph",
    "build_repair_feedback",
    "check_input_guardrails",
    "check_output_size_guardrail",
    "classify_or_intent",
    "confirm_psir",
    "enforce_input_guardrails",
    "extract_draft_psir",
    "format_patterns_for_prompt",
    "generate_candidate_bundle",
    "rehydrate_decision_mapping",
    "rehydrate_mir",
    "revise_psir_requirement",
    "run_llm_verification_pipeline",
    "select_relevant_patterns",
]
