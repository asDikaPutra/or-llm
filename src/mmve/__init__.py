"""Mathematical Model Verification Engine (MMVE) public package interface."""

from mmve.engine import verify_candidate, verify_mir_only
from mmve.formal.backend import (
    BackendResult,
    ResourceLimits,
    SMTBackend,
    Z3SubprocessBackend,
    get_default_z3_backend,
)
from mmve.formal.smt_encoder import register_psir_smt_encoder
from mmve.formal.verifier import FormalBudgets, run_formal_verification
from mmve.mir.analyzer import AffineExpr, AnalysisResult, CanonicalInstance, analyze_mir
from mmve.mir.evaluator import CandidateEvaluation, evaluate_canonical
from mmve.mir.parser import ParseResult, parse_mir_file, parse_mir_text, validate_mir_schema
from mmve.psir.loader import load_psir_file, validate_psir
from mmve.psir.oracles import (
    OracleEvaluation,
    UnconfirmedSpecificationError,
    UnsupportedContractError,
    compare_objective_preference,
    evaluate_psir_decision,
    register_oracle,
)
from mmve.report import RuleResult, VerificationReport
from mmve.testing.mutations import apply_json_patch
from mmve.types import GateDecision, GatePolicy, ModelClass, RuleStatus, VerificationMethod

__all__ = [
    "AffineExpr",
    "AnalysisResult",
    "BackendResult",
    "CandidateEvaluation",
    "CanonicalInstance",
    "FormalBudgets",
    "GateDecision",
    "GatePolicy",
    "ModelClass",
    "OracleEvaluation",
    "ParseResult",
    "ResourceLimits",
    "RuleResult",
    "RuleStatus",
    "SMTBackend",
    "UnconfirmedSpecificationError",
    "UnsupportedContractError",
    "VerificationMethod",
    "VerificationReport",
    "Z3SubprocessBackend",
    "analyze_mir",
    "apply_json_patch",
    "compare_objective_preference",
    "evaluate_canonical",
    "evaluate_psir_decision",
    "get_default_z3_backend",
    "load_psir_file",
    "parse_mir_file",
    "parse_mir_text",
    "register_oracle",
    "register_psir_smt_encoder",
    "run_formal_verification",
    "validate_mir_schema",
    "validate_psir",
    "verify_candidate",
    "verify_mir_only",
]
