"""Phase 8 LangChain + LangGraph LLM orchestration layer for MMVE."""

from mmve.llm.extractor import confirm_psir, extract_draft_psir, revise_psir_requirement
from mmve.llm.generator import build_repair_feedback, generate_candidate_bundle
from mmve.llm.graph import MMVEGraphState, build_mmve_langgraph, run_llm_verification_pipeline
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
from mmve.llm.prompts import EXTRACTION_PROMPT, GENERATION_PROMPT, REPAIR_PROMPT
from mmve.llm.schemas import (
    AttemptRecord,
    CandidateBundle,
    DraftPSIRProposal,
    PipelineOutcomeStatus,
    PipelineResult,
    RepairFeedback,
)

__all__ = [
    "AttemptRecord",
    "CandidateBundle",
    "ClarificationReport",
    "DraftPSIRProposal",
    "EXTRACTION_PROMPT",
    "GENERATION_PROMPT",
    "MMVEGraphState",
    "ModelGenerationEngine",
    "ModelingPattern",
    "MultiCandidateGenerationResult",
    "PATTERN_LIBRARY",
    "PipelineOutcomeStatus",
    "PipelineResult",
    "REPAIR_PROMPT",
    "RepairFeedback",
    "ScriptedChatModel",
    "build_mmve_langgraph",
    "build_repair_feedback",
    "confirm_psir",
    "extract_draft_psir",
    "format_patterns_for_prompt",
    "generate_candidate_bundle",
    "revise_psir_requirement",
    "run_llm_verification_pipeline",
    "select_relevant_patterns",
]
