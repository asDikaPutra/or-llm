"""Enterprise-hardened FastAPI HTTP & SSE service for MMVE (v1) with PostgreSQL persistence.

Features:
- Versioned `/api/v1` endpoints for web frontends and external business systems (ERP/WMS).
- SHA-256 hashed API Key authentication (`X-API-Key` or `Authorization: Bearer`), RBAC
  (`viewer < operator < approver < admin`), and strict multi-tenant data isolation.
- Sliding-window rate limiting (`429`), request body size limit (`413`), `X-Request-ID`
  tracing, security response headers, and SSRF protection + HMAC signing on outbound webhooks.
- SQLAlchemy 2.0 PostgreSQL persistence (`MMVE_DATABASE_URL=postgresql+psycopg://...`) for
  async jobs, PSIR revision history, and compliance audit logs (with SQLite fallback for dev/tests).
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
import os
import time
from typing import Any, AsyncIterator, Callable
import uuid

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
import highspy

from mmve.api.jobs import JobManager, WebhookSender
from mmve.api.persistence import DatabaseStore
from mmve.api.schemas import (
    AuditLogListResponse,
    BrainstormRequest,
    BrainstormResponse,
    GenerateAndSolveRequest,
    GenerateAndSolveResponse,
    GuardrailCheckRequest,
    HealthResponse,
    JobKind,
    JobListResponse,
    JobRecord,
    JobStatus,
    JobSubmitResponse,
    PSIRConfirmRequest,
    PSIRConfirmResponse,
    PSIRExtractRequest,
    PSIRExtractResponse,
    PSIRHistoryResponse,
    PSIRReviseRequest,
    PSIRReviseResponse,
    PSIRValidateRequest,
    PSIRValidateResponse,
    PSVEConfirmRequest,
    PSVEConfirmResponse,
    PSVEExtractRequest,
    PSVEVerifyRequest,
    PrivacyPreviewRequest,
    PrivacyPreviewResponse,
    ReadinessResponse,
    SolveRequest,
    VerifyRequest,
    WhatIfRequest,
    WhatIfResponse,
)
from mmve.psve import PSVEConfirmedHandoff, PSVEReport, verify_problem_specification
from mmve.mir.psir_compiler import DirectMIRCompileUnsupported, compile_declarative_psir_to_mir
from mmve.solver.audit_proof import (
    apply_psir_data_overrides,
    build_post_solve_proof_summary,
    build_readable_formulation,
)
from mmve.llm.model_gen_engine import MultiCandidateGenerationResult
from mmve.llm.schemas import (
    AttemptRecord,
    PipelineOutcomeStatus,
    PipelineResult,
)
from mmve.api.security import (
    Principal,
    Role,
    SSRFViolationError,
    SecurityConfig,
    SlidingWindowRateLimiter,
    authenticate_api_key,
    role_at_least,
    validate_webhook_url,
)
from mmve.cli import _load_chat_model
from mmve.engine import verify_candidate
from mmve.llm import (
    PATTERN_LIBRARY,
    GuardrailAudit,
    GuardrailConfig,
    GuardrailViolationError,
    ModelGenerationEngine,
    anonymize_psir,
    check_input_guardrails,
    revise_psir_requirement,
)
from mmve.psir.loader import validate_psir
from mmve.psir.oracles import ORACLE_REGISTRY
from mmve.report import VerificationReport
from mmve.solver import EndToEndSolveResult, verify_and_solve
from mmve.types import GatePolicy, parse_rational, sha256_canonical_json


ChatModelResolver = Callable[[str, str | None], Any]


def _default_cors_origins() -> list[str]:
    env_val = os.getenv("MMVE_CORS_ORIGINS", "").strip()
    if env_val:
        return [o.strip() for o in env_val.split(",") if o.strip()]
    return [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:5173",
    ]


def _parse_scale_or_422(raw: str) -> Any:
    try:
        return parse_rational(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid exact rational objective_unit_scale {raw!r}: {exc}",
        ) from exc


def _resolve_model(
    resolver: ChatModelResolver,
    provider: str,
    model_name: str | None,
) -> Any:
    try:
        return resolver(provider, model_name)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


def _extract_raw_key(x_api_key: str | None, authorization: str | None) -> str | None:
    if x_api_key and x_api_key.strip():
        return x_api_key.strip()
    if authorization and authorization.lower().startswith("bearer "):
        tok = authorization[7:].strip()
        if tok:
            return tok
    return None


def create_app(
    *,
    cors_origins: list[str] | None = None,
    max_workers: int = 2,
    database_url: str | None = None,
    store: DatabaseStore | None = None,
    security_config: SecurityConfig | None = None,
    chat_model_resolver: ChatModelResolver | None = None,
    webhook_sender: WebhookSender | None = None,
) -> FastAPI:
    """Create and configure an enterprise-hardened FastAPI instance for MMVE."""
    sec = security_config if security_config is not None else SecurityConfig.from_env()
    db_store = store or DatabaseStore(database_url=database_url)
    owns_store = store is None
    job_manager = JobManager(
        store=db_store,
        max_workers=max_workers,
        webhook_sender=webhook_sender,
        webhook_signing_secret=sec.webhook_signing_secret,
        webhook_allow_private_ips=sec.webhook_allow_private_ips,
        webhook_allowed_hosts=sec.webhook_allowed_hosts,
    )
    rate_limiter = SlidingWindowRateLimiter(sec.rate_limit_rpm)
    resolver: ChatModelResolver = chat_model_resolver or _load_chat_model

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            job_manager.shutdown(wait=True)
            if owns_store:
                db_store.dispose()

    app = FastAPI(
        title="MMVE API — Mathematical Model Verification Engine",
        version="1.0.0",
        description=(
            "Enterprise verification-first Operations Research & LLM API: AuthN/RBAC, "
            "PostgreSQL persistence & audit trail, LLM guardrails & brainstorming, "
            "8-stage formal MMVE gate, LangChain/LangGraph Model Generation Engine, "
            "deterministic HiGHS solver, independent solution verification, and async jobs."
        ),
        lifespan=lifespan,
    )
    app.state.store = db_store
    app.state.job_manager = job_manager
    app.state.security_config = sec

    origins = cors_origins if cors_origins is not None else _default_cors_origins()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def security_and_tracing_middleware(request: Request, call_next: Callable[..., Any]) -> Response:
        req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        request.state.request_id = req_id

        # Enforce max payload size before reading body into JSON parser
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > sec.max_request_bytes:
                    return JSONResponse(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        content={
                            "detail": {
                                "code": "PAYLOAD_TOO_LARGE",
                                "message": f"Request payload exceeds max_request_bytes ({sec.max_request_bytes}).",
                            }
                        },
                        headers={"X-Request-ID": req_id},
                    )
            except ValueError:
                pass
        else:
            body_bytes = await request.body()
            if len(body_bytes) > sec.max_request_bytes:
                return JSONResponse(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    content={
                        "detail": {
                            "code": "PAYLOAD_TOO_LARGE",
                            "message": f"Request payload exceeds max_request_bytes ({sec.max_request_bytes}).",
                        }
                    },
                    headers={"X-Request-ID": req_id},
                )

        response: Response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = "no-store"
        return response

    def _require_role(minimum: Role) -> Callable[..., Principal]:
        def _dep(
            request: Request,
            x_api_key: str | None = Header(default=None, alias="X-API-Key"),
            authorization: str | None = Header(default=None, alias="Authorization"),
        ) -> Principal:
            if not sec.auth_enabled:
                principal = Principal(
                    subject="local-dev",
                    role=Role.ADMIN,
                    tenant_id="default",
                    auth_method="disabled",
                )
            else:
                raw_key = _extract_raw_key(x_api_key, authorization)
                if not raw_key:
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail={"code": "AUTH_REQUIRED", "message": "Missing X-API-Key or Bearer token."},
                    )
                principal = authenticate_api_key(raw_key, sec.api_keys)
                if principal is None:
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail={"code": "AUTH_INVALID", "message": "Invalid API key."},
                    )
                if not role_at_least(principal.role, minimum):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail={
                            "code": "FORBIDDEN_ROLE",
                            "message": f"Role {principal.role.value!r} cannot perform action requiring {minimum.value!r}.",
                        },
                    )

            rl_key = f"{principal.tenant_id}:{principal.subject}"
            allowed, retry_after = rate_limiter.check(rl_key)
            if not allowed:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail={"code": "RATE_LIMITED", "message": "Rate limit exceeded."},
                    headers={"Retry-After": str(retry_after)},
                )
            request.state.principal = principal
            return principal

        return _dep

    def _tenant_scope(principal: Principal) -> str | None:
        """Admins in local dev/unrestricted admin mode see their tenant; non-admin strictly scoped."""
        return principal.tenant_id

    def _validate_webhook_or_400(webhook_url: str | None) -> str | None:
        if not webhook_url:
            return None
        try:
            return validate_webhook_url(
                webhook_url,
                allow_private_ips=sec.webhook_allow_private_ips,
                allowed_hosts=sec.webhook_allowed_hosts or None,
                resolve_dns=False,
            )
        except SSRFViolationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "SSRF_BLOCKED", "message": str(exc)},
            ) from exc

    def _audit(
        request: Request,
        principal: Principal,
        *,
        action: str,
        decision: str,
        resource_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        db_store.write_audit_log(
            tenant_id=principal.tenant_id,
            request_id=getattr(request.state, "request_id", "unknown"),
            actor=principal.subject,
            role=principal.role.value,
            action=action,
            decision=decision,
            resource_id=resource_id,
            details=details,
        )

    # -----------------------------------------------------------------------
    # Public System Probes (Health & Readiness)
    # -----------------------------------------------------------------------

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    @app.get("/api/v1/meta", response_model=HealthResponse, tags=["system"])
    def health() -> HealthResponse:
        h = highspy.Highs()
        contracts = sorted(set(ORACLE_REGISTRY.keys()) | {"declarative"})
        return HealthResponse(
            solver_version=str(h.version()),
            database_dialect=db_store.dialect_name,
            auth_enabled=sec.auth_enabled,
            supported_contracts=contracts,
            modeling_patterns=[p.pattern_id for p in PATTERN_LIBRARY],
        )

    @app.get("/ready", response_model=ReadinessResponse, tags=["system"])
    def readiness() -> ReadinessResponse:
        db_ok = db_store.ping()
        solver_ok = True
        try:
            highspy.Highs().version()
        except Exception:
            solver_ok = False
        if not (db_ok and solver_ok):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "status": "not_ready",
                    "database_ok": db_ok,
                    "database_dialect": db_store.dialect_name,
                    "solver_ok": solver_ok,
                },
            )
        return ReadinessResponse(
            status="ready",
            database_ok=db_ok,
            database_dialect=db_store.dialect_name,
            solver_ok=solver_ok,
        )

    # -----------------------------------------------------------------------
    # Guardrails Pre-Check
    # -----------------------------------------------------------------------

    @app.post("/api/v1/guardrails/check", response_model=GuardrailAudit, tags=["guardrails"])
    def api_check_guardrails(
        req: GuardrailCheckRequest,
        _principal: Principal = Depends(_require_role(Role.VIEWER)),
    ) -> GuardrailAudit:
        return check_input_guardrails(req.text, config=req.config)

    @app.post("/api/v1/privacy/preview", response_model=PrivacyPreviewResponse, tags=["privacy"])
    def api_privacy_preview(
        req: PrivacyPreviewRequest,
        _principal: Principal = Depends(_require_role(Role.VIEWER)),
    ) -> PrivacyPreviewResponse:
        anon_psir, vault = anonymize_psir(req.psir, config=req.privacy_config)
        return PrivacyPreviewResponse(anonymized_psir=anon_psir, summary=vault.summary())

    # -----------------------------------------------------------------------
    # PSIR Lifecycle (Brainstorm -> Extract -> Validate -> Confirm -> Revise -> History)
    # -----------------------------------------------------------------------

    @app.post("/api/v1/psir/brainstorm", response_model=BrainstormResponse, tags=["psir"])
    def api_brainstorm_psir(
        req: BrainstormRequest,
        request: Request,
        principal: Principal = Depends(_require_role(Role.OPERATOR)),
    ) -> BrainstormResponse:
        model = _resolve_model(resolver, req.provider, req.model_name)
        engine = ModelGenerationEngine(model, guardrail_config=req.guardrail_config)
        try:
            proposal, audit = engine.brainstorm_problem(req.user_input)
        except GuardrailViolationError as exc:
            _audit(request, principal, action="psir.brainstorm", decision=exc.violation.code)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=exc.violation.model_dump(),
            ) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        _audit(
            request,
            principal,
            action="psir.brainstorm",
            decision="ALLOWED",
            details={"intent": audit.intent.value, "model_class": proposal.recommended_model_class},
        )
        return BrainstormResponse(proposal=proposal, guardrail_audit=audit)

    @app.post("/api/v1/psir/validate", response_model=PSIRValidateResponse, tags=["psir"])
    def api_validate_psir(
        req: PSIRValidateRequest,
        _principal: Principal = Depends(_require_role(Role.VIEWER)),
    ) -> PSIRValidateResponse:
        res = validate_psir(req.psir)
        clar = ModelGenerationEngine.inspect_clarifications(req.psir)
        return PSIRValidateResponse(
            sha256=res.sha256,
            pre01_status=res.pre01_status.value,
            pre02_status=res.pre02_status.value,
            pre03_status=res.pre03_status.value,
            clarification=clar,
            issues={k: [i.to_dict() for i in v] for k, v in res.issues.items()},
        )

    @app.post("/api/v1/psir/extract", response_model=PSIRExtractResponse, tags=["psir"])
    def api_extract_psir(
        req: PSIRExtractRequest,
        request: Request,
        principal: Principal = Depends(_require_role(Role.OPERATOR)),
    ) -> PSIRExtractResponse:
        model = _resolve_model(resolver, req.provider, req.model_name)
        engine = ModelGenerationEngine(model, guardrail_config=req.guardrail_config)
        try:
            proposal = engine.extract_requirements(
                req.user_requirements,
                contract_hint=req.contract_hint,
            )
        except GuardrailViolationError as exc:
            _audit(request, principal, action="psir.extract", decision=exc.violation.code)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=exc.violation.model_dump(),
            ) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        clar = engine.inspect_clarifications(proposal.psir)
        _audit(
            request,
            principal,
            action="psir.extract",
            decision="DRAFT_CREATED",
            resource_id=str(proposal.psir.get("problem_id", "")),
            details={"intent": proposal.detected_intent, "ungrounded_count": len(proposal.ungrounded_numbers)},
        )
        return PSIRExtractResponse(proposal=proposal, clarification=clar)

    @app.post("/api/v1/psir/confirm", response_model=PSIRConfirmResponse, tags=["psir"])
    def api_confirm_psir(
        req: PSIRConfirmRequest,
        request: Request,
        principal: Principal = Depends(_require_role(Role.APPROVER)),
    ) -> PSIRConfirmResponse:
        # When auth is enabled, record authenticated approver identity alongside explicit authority
        authority_label = (
            f"{req.authority} ({principal.subject})"
            if sec.auth_enabled and principal.subject not in req.authority
            else req.authority
        )
        try:
            confirmed, digest = ModelGenerationEngine.apply_clarifications_and_confirm(
                req.draft_psir,
                authority=authority_label,
                question_resolutions=req.question_resolutions,
                confirm_assumption_ids=req.confirm_assumption_ids,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        db_store.save_psir_revision(
            tenant_id=principal.tenant_id,
            psir=confirmed,
            psir_sha256=digest,
            authority=authority_label,
        )
        _audit(
            request,
            principal,
            action="psir.confirm",
            decision="CONFIRMED",
            resource_id=str(confirmed.get("problem_id", "")),
            details={"revision": confirmed["revision"], "psir_sha256": digest, "authority": authority_label},
        )
        return PSIRConfirmResponse(
            confirmed_psir=confirmed,
            psir_sha256=digest,
            revision=int(confirmed["revision"]),
        )

    @app.post("/api/v1/psir/revise", response_model=PSIRReviseResponse, tags=["psir"])
    def api_revise_psir(
        req: PSIRReviseRequest,
        request: Request,
        principal: Principal = Depends(_require_role(Role.APPROVER)),
    ) -> PSIRReviseResponse:
        try:
            revised = revise_psir_requirement(
                req.psir,
                requirement_id=req.requirement_id,
                new_statement=req.new_statement,
                data_updates=req.data_updates,
            )
        except KeyError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        digest = sha256_canonical_json(revised)
        db_store.save_psir_revision(
            tenant_id=principal.tenant_id,
            psir=revised,
            psir_sha256=digest,
            authority=None,
        )
        _audit(
            request,
            principal,
            action="psir.revise",
            decision="RESET_TO_DRAFT",
            resource_id=str(revised.get("problem_id", "")),
            details={"revision": revised["revision"], "requirement_id": req.requirement_id},
        )
        clar = ModelGenerationEngine.inspect_clarifications(revised)
        return PSIRReviseResponse(
            draft_psir=revised,
            revision=int(revised["revision"]),
            clarification=clar,
        )

    @app.get("/api/v1/psir/history", response_model=PSIRHistoryResponse, tags=["psir"])
    def api_psir_history(
        problem_id: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        principal: Principal = Depends(_require_role(Role.VIEWER)),
    ) -> PSIRHistoryResponse:
        revs = db_store.list_psir_revisions(
            tenant_id=_tenant_scope(principal),
            problem_id=problem_id,
            limit=limit,
        )
        return PSIRHistoryResponse(total=len(revs), revisions=revs)

    # -----------------------------------------------------------------------
    # Synchronous Verification, Solving & Generation
    # -----------------------------------------------------------------------

    def _exec_verify(req: VerifyRequest) -> VerificationReport:
        scale = _parse_scale_or_422(req.objective_unit_scale)
        policy = GatePolicy.STRICT_FORMAL if req.policy == "strict_formal" else GatePolicy.BEHAVIORAL_DIAGNOSTIC
        return verify_candidate(
            psir=req.psir,
            mir=req.mir,
            decision_mapping=req.decision_mapping,
            checks=req.checks,
            cases=req.cases,
            preferences=req.preferences,
            explicit_candidate_observations=req.explicit_candidate_observations,
            objective_unit_scale=scale,
            objective_regime=req.objective_regime,
            profile_id=req.profile_id,
            run_behavioral=req.run_behavioral,
            run_formal=req.run_formal,
            property_samples=req.property_samples,
            policy=policy,
        )

    def _exec_solve(req: SolveRequest) -> EndToEndSolveResult:
        scale = _parse_scale_or_422(req.objective_unit_scale)
        policy = GatePolicy.STRICT_FORMAL if req.policy == "strict_formal" else GatePolicy.BEHAVIORAL_DIAGNOSTIC
        return verify_and_solve(
            psir=req.psir,
            mir=req.mir,
            decision_mapping=req.decision_mapping,
            checks=req.checks,
            cases=req.cases,
            preferences=req.preferences,
            explicit_candidate_observations=req.explicit_candidate_observations,
            objective_unit_scale=scale,
            objective_regime=req.objective_regime,
            profile_id=req.profile_id,
            run_behavioral=req.run_behavioral,
            run_formal=req.run_formal,
            property_samples=req.property_samples,
            policy=policy,
            solver_options=req.solver_options,
            solution_tolerances=req.solution_tolerances,
        )

    def _check_psir_lock_or_409(req: GenerateAndSolveRequest) -> None:
        if req.psir_sha256:
            actual = sha256_canonical_json(req.confirmed_psir)
            if actual != req.psir_sha256:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="PSIR SHA-256 lock mismatch: confirmed_psir was modified after confirmation.",
                )

    @app.post("/api/v1/psve/extract", tags=["psve"])
    def api_psve_extract(
        req: PSVEExtractRequest,
        request: Request,
        principal: Principal = Depends(_require_role(Role.OPERATOR)),
    ) -> dict[str, Any]:
        model = _resolve_model(resolver, req.provider, req.model_name)
        engine = ModelGenerationEngine(model, guardrail_config=req.guardrail_config)
        try:
            ext = engine.extract_verified_requirements(
                req.user_requirements,
                contract_hint=req.contract_hint,
                language=req.language,
                max_repairs=req.max_repairs,
                z3_timeout_ms=req.z3_timeout_ms,
            )
        except GuardrailViolationError as exc:
            _audit(request, principal, action="psve.extract", decision=exc.violation.code)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=exc.violation.model_dump(),
            ) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        _audit(
            request,
            principal,
            action="psve.extract",
            decision=ext.gate_action,
            resource_id=str((ext.psir or {}).get("problem_id", "")),
            details={
                "spec_validation": ext.specification_validation,
                "attempts_used": ext.attempts_used,
                "total_tokens_used": ext.total_tokens_used,
            },
        )
        payload = ext.model_dump(mode="json")
        if ext.psir is not None:
            payload["readable_formulation"] = build_readable_formulation(ext.psir, ext.trace_bundle)
        return payload

    @app.post("/api/v1/psve/verify", response_model=PSVEReport, tags=["psve"])
    def api_psve_verify(
        req: PSVEVerifyRequest,
        request: Request,
        principal: Principal = Depends(_require_role(Role.VIEWER)),
    ) -> PSVEReport:
        report = verify_problem_specification(
            psir=req.psir,
            trace_bundle=req.trace_bundle,
            z3_timeout_ms=req.z3_timeout_ms,
        )
        _audit(
            request,
            principal,
            action="psve.verify",
            decision=report.gate.gate_action.value,
            resource_id=str(req.psir.get("problem_id", "")),
            details={
                "spec_validation": report.gate.specification_validation.value,
                "feasibility": report.diagnostics.feasibility.value,
                "user_confirmation": report.gate.user_confirmation.value,
                "can_proceed_to_mmve": report.gate.can_proceed_to_mmve,
            },
        )
        return report

    @app.post("/api/v1/psve/confirm", response_model=PSVEConfirmResponse, tags=["psve"])
    def api_psve_confirm(
        req: PSVEConfirmRequest,
        request: Request,
        principal: Principal = Depends(_require_role(Role.APPROVER)),
    ) -> PSVEConfirmResponse:
        confirmer = (
            f"{req.confirmed_by} ({principal.subject})"
            if sec.auth_enabled and principal.subject not in req.confirmed_by
            else req.confirmed_by
        )
        handoff, report = ModelGenerationEngine.confirm_and_lock_psve_specification(
            req.draft_psir,
            req.trace_bundle,
            confirmed_by=confirmer,
            confirmed_assumptions=req.confirmed_assumptions,
            resolved_questions=req.resolved_questions,
            acknowledged_diagnostics=req.acknowledged_diagnostics,
            manual_review_overrides=req.manual_review_overrides,
            z3_timeout_ms=req.z3_timeout_ms,
        )
        if handoff is not None:
            db_store.save_psir_revision(
                tenant_id=principal.tenant_id,
                psir=handoff.psir,
                psir_sha256=handoff.psir_sha256,
                authority=confirmer,
            )
        _audit(
            request,
            principal,
            action="psve.confirm",
            decision=report.gate.gate_action.value,
            resource_id=str(req.draft_psir.get("problem_id", "")),
            details={
                "can_proceed_to_mmve": report.gate.can_proceed_to_mmve,
                "psir_sha256": report.psir_sha256,
                "confirmed_by": confirmer,
            },
        )
        return PSVEConfirmResponse(
            can_proceed_to_mmve=report.gate.can_proceed_to_mmve,
            gate_action=report.gate.gate_action.value,
            psve_report=report.model_dump(mode="json"),
            handoff=handoff.model_dump(mode="json") if handoff is not None else None,
        )

    def _exec_generate_and_solve(req: GenerateAndSolveRequest, model: Any) -> GenerateAndSolveResponse:
        t0 = time.perf_counter()
        scale = _parse_scale_or_422(req.objective_unit_scale)
        handoff_obj = (
            PSVEConfirmedHandoff.model_validate(req.psve_handoff)
            if isinstance(req.psve_handoff, dict)
            else req.psve_handoff
        )
        trace_bundle_dict = handoff_obj.trace_bundle if handoff_obj is not None else None

        # Fast-path: Direct Deterministic PSIR -> MIR compiler (<100ms, 0 second-stage LLM tokens!)
        # Still passes through FULL PSVE 3-hash anti-tamper + 8-stage MMVE (Z3) + HiGHS + Solution Verifier.
        if (
            req.prefer_direct_compile
            and req.provider != "mock"
            and req.solve_after_verify
            and req.confirmed_psir.get("contract") == "declarative"
        ):
            try:
                direct_mir, direct_mapping = compile_declarative_psir_to_mir(req.confirmed_psir)
                e2e_direct = verify_and_solve(
                    psir=req.confirmed_psir,
                    mir=direct_mir,
                    decision_mapping=direct_mapping,
                    checks=req.checks,
                    cases=req.cases,
                    preferences=req.preferences,
                    objective_unit_scale=scale,
                    objective_regime=req.objective_regime,
                    run_behavioral=False,
                    run_formal=True,
                    policy=GatePolicy.STRICT_FORMAL,
                    solver_options=req.solver_options,
                    solution_tolerances=req.solution_tolerances,
                    psve_handoff=handoff_obj,
                    require_psve_handoff=req.require_psve_handoff,
                )
                if not e2e_direct.blocked_by_gate and e2e_direct.solver_result is not None:
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    mir_sha = sha256_canonical_json(direct_mir)
                    psir_sha = sha256_canonical_json(req.confirmed_psir)
                    direct_pipeline = PipelineResult(
                        status=PipelineOutcomeStatus.VERIFIED,
                        psir_sha256=psir_sha,
                        psir_revision=req.confirmed_psir.get("revision"),
                        attempts_used=1,
                        max_repairs=0,
                        total_tokens_used=0,
                        privacy_mode_used=True,
                        privacy_summary={"entities_pseudonymized": 0, "numeric_parameters_substituted": 0},
                        psve_verified=handoff_obj is not None,
                        psve_evidence_level=handoff_obj.evidence_level if handoff_obj else None,
                        psve_confirmation_sha256=handoff_obj.confirmation_record_sha256 if handoff_obj else None,
                        verified_mir=direct_mir,
                        verified_mapping=direct_mapping,
                        final_report=e2e_direct.verification_report,
                        history=[
                            AttemptRecord(
                                attempt=1,
                                mir_sha256=mir_sha,
                                gate_decision=e2e_direct.gate_decision,
                                evidence_level=e2e_direct.verification_report.gate.evidence_level,
                                elapsed_ms=round(elapsed_ms, 2),
                                tokens_used=0,
                            )
                        ],
                    )
                    gen_direct = MultiCandidateGenerationResult(
                        status=PipelineOutcomeStatus.VERIFIED,
                        selected_candidate_index=0,
                        candidates_tried=1,
                        selected_patterns=["DIRECT-DETERMINISTIC-COMPILER"],
                        winning_result=direct_pipeline,
                        all_candidate_results=[direct_pipeline],
                        summary=(
                            f"Compiled deterministically from declarative PSIR to MIR (0 LLM tokens) "
                            f"and formally verified by MMVE (Z3) + HiGHS in {elapsed_ms:.1f} ms."
                        ),
                    )
                    proof_summary = build_post_solve_proof_summary(
                        psir=req.confirmed_psir,
                        primal_values=e2e_direct.solver_result.primal_values,
                        solver_status=e2e_direct.solver_result.status.value,
                        objective_value=e2e_direct.solver_result.objective_value,
                        verification_status=(
                            e2e_direct.solution_verification.status.value
                            if e2e_direct.solution_verification
                            else "UNKNOWN"
                        ),
                        compile_mode="direct_deterministic",
                        total_ms=elapsed_ms,
                        trace_bundle=trace_bundle_dict,
                    )
                    return GenerateAndSolveResponse(
                        generation=gen_direct,
                        solve=e2e_direct,
                        proof_summary=proof_summary,
                    )
            except DirectMIRCompileUnsupported:
                pass  # Transparently fall back to LLM MIR generator for non-elementary MILP reformulations

        resolved_model = model if model is not None else _resolve_model(resolver, req.provider, req.model_name)
        engine = ModelGenerationEngine(
            resolved_model,
            guardrail_config=req.guardrail_config or GuardrailConfig(),
            privacy_config=req.privacy_config,
            require_psve_handoff=req.require_psve_handoff,
        )
        if req.solve_after_verify:
            gen_res, e2e = engine.generate_verify_and_solve(
                req.confirmed_psir,
                max_repairs=req.max_repairs,
                num_candidates=req.num_candidates,
                checks=req.checks,
                cases=req.cases,
                preferences=req.preferences,
                objective_unit_scale=scale,
                objective_regime=req.objective_regime,
                solver_options=req.solver_options,
                solution_tolerances=req.solution_tolerances,
                psve_handoff=handoff_obj,
            )
            proof_summary = None
            if e2e is not None and not e2e.blocked_by_gate and e2e.solver_result is not None:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                proof_summary = build_post_solve_proof_summary(
                    psir=req.confirmed_psir,
                    primal_values=e2e.solver_result.primal_values,
                    solver_status=e2e.solver_result.status.value,
                    objective_value=e2e.solver_result.objective_value,
                    verification_status=(
                        e2e.solution_verification.status.value
                        if e2e.solution_verification
                        else "UNKNOWN"
                    ),
                    compile_mode="llm_verified",
                    total_ms=elapsed_ms,
                    trace_bundle=trace_bundle_dict,
                )
            return GenerateAndSolveResponse(generation=gen_res, solve=e2e, proof_summary=proof_summary)
        gen_res = engine.generate_verified_model(
            req.confirmed_psir,
            max_repairs=req.max_repairs,
            num_candidates=req.num_candidates,
            checks=req.checks,
            cases=req.cases,
            preferences=req.preferences,
            psve_handoff=handoff_obj,
        )
        return GenerateAndSolveResponse(generation=gen_res, solve=None)

    @app.post("/api/v1/verify", response_model=VerificationReport, tags=["verification"])
    def api_verify(
        req: VerifyRequest,
        request: Request,
        principal: Principal = Depends(_require_role(Role.OPERATOR)),
    ) -> VerificationReport:
        rep = _exec_verify(req)
        _audit(
            request,
            principal,
            action="mmve.verify",
            decision=rep.gate.decision.value,
            resource_id=rep.artifacts.mir.id,
            details={"evidence_level": rep.gate.evidence_level, "mir_sha256": rep.artifacts.mir.sha256},
        )
        return rep

    @app.post("/api/v1/solve", response_model=EndToEndSolveResult, tags=["solver"])
    def api_solve(
        req: SolveRequest,
        request: Request,
        principal: Principal = Depends(_require_role(Role.OPERATOR)),
    ) -> EndToEndSolveResult:
        res = _exec_solve(req)
        _audit(
            request,
            principal,
            action="mmve.solve",
            decision=res.gate_decision,
            resource_id=res.verification_report.artifacts.mir.id,
            details={
                "blocked_by_gate": res.blocked_by_gate,
                "solution_status": res.solution_verification.status.value if res.solution_verification else None,
            },
        )
        return res

    @app.post("/api/v1/generate-and-solve", response_model=GenerateAndSolveResponse, tags=["generation"])
    def api_generate_and_solve(
        req: GenerateAndSolveRequest,
        request: Request,
        principal: Principal = Depends(_require_role(Role.OPERATOR)),
    ) -> GenerateAndSolveResponse:
        _check_psir_lock_or_409(req)
        can_direct = (
            req.prefer_direct_compile
            and req.provider != "mock"
            and req.solve_after_verify
            and req.confirmed_psir.get("contract") == "declarative"
        )
        model = None if can_direct else _resolve_model(resolver, req.provider, req.model_name)
        res = _exec_generate_and_solve(req, model)
        _audit(
            request,
            principal,
            action="mmve.generate_and_solve",
            decision=res.generation.status.value,
            resource_id=str(req.confirmed_psir.get("problem_id", "")),
            details={"candidates_tried": res.generation.candidates_tried},
        )
        return res

    @app.post("/api/v1/what-if", response_model=WhatIfResponse, tags=["solver"])
    def api_what_if(
        req: WhatIfRequest,
        request: Request,
        principal: Principal = Depends(_require_role(Role.OPERATOR)),
    ) -> WhatIfResponse:
        """Instant (<100ms, 0 LLM tokens) deterministic What-If sensitivity re-solve via Z3 + HiGHS."""
        t0 = time.perf_counter()
        try:
            mutated_psir = apply_psir_data_overrides(req.base_psir, req.data_overrides)
            mir, mapping = compile_declarative_psir_to_mir(mutated_psir)
        except (ValueError, DirectMIRCompileUnsupported) as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

        e2e = verify_and_solve(
            psir=mutated_psir,
            mir=mir,
            decision_mapping=mapping,
            run_behavioral=False,
            run_formal=True,
            policy=GatePolicy.STRICT_FORMAL,
            solver_options=req.solver_options,
            solution_tolerances=req.solution_tolerances,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        solver_res = e2e.solver_result
        verif_status = e2e.solution_verification.status.value if e2e.solution_verification else None
        proof_summary = (
            build_post_solve_proof_summary(
                psir=mutated_psir,
                primal_values=solver_res.primal_values,
                solver_status=solver_res.status.value,
                objective_value=solver_res.objective_value,
                verification_status=verif_status or "UNKNOWN",
                compile_mode="direct_deterministic",
                total_ms=elapsed_ms,
            )
            if solver_res is not None
            else None
        )
        _audit(
            request,
            principal,
            action="mmve.what_if",
            decision=solver_res.status.value if solver_res else e2e.gate_decision,
            resource_id=str(req.base_psir.get("problem_id", "")),
            details={"overrides": len(req.data_overrides), "elapsed_ms": elapsed_ms},
        )
        return WhatIfResponse(
            elapsed_ms=elapsed_ms,
            blocked_by_gate=e2e.blocked_by_gate,
            gate_decision=e2e.gate_decision,
            solver_status=solver_res.status.value if solver_res else "BLOCKED",
            objective_value=solver_res.objective_value if solver_res else None,
            primal_values=solver_res.primal_values if solver_res else {},
            verification_status=verif_status,
            proof_summary=proof_summary,
            message=e2e.message,
        )

    # -----------------------------------------------------------------------
    # Asynchronous Job Execution (Persistent + Tenant-Isolated + SSE + Webhooks)
    # -----------------------------------------------------------------------

    def _submit_response(rec: JobRecord, deduplicated: bool) -> JobSubmitResponse:
        return JobSubmitResponse(
            job_id=rec.job_id,
            kind=rec.kind,
            status=rec.status,
            status_url=f"/api/v1/jobs/{rec.job_id}",
            events_url=f"/api/v1/jobs/{rec.job_id}/events",
            deduplicated=deduplicated,
        )

    @app.post(
        "/api/v1/jobs/verify",
        response_model=JobSubmitResponse,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["jobs"],
    )
    def api_submit_verify_job(
        req: VerifyRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: Principal = Depends(_require_role(Role.OPERATOR)),
    ) -> JobSubmitResponse:
        _parse_scale_or_422(req.objective_unit_scale)
        safe_wh = _validate_webhook_or_400(req.webhook_url)
        idem = idempotency_key or req.idempotency_key

        def _work(emit: Callable[[str, str], None]) -> dict[str, Any]:
            emit("verifying", "Running 8-stage MMVE formal verification...")
            rep = _exec_verify(req)
            return rep.model_dump(mode="json")

        rec, dedup = job_manager.submit(
            kind=JobKind.VERIFY,
            fn=_work,
            tenant_id=principal.tenant_id,
            created_by=principal.subject,
            idempotency_key=idem,
            webhook_url=safe_wh,
        )
        _audit(request, principal, action="jobs.submit_verify", decision="QUEUED", resource_id=rec.job_id, details={"deduplicated": dedup})
        return _submit_response(rec, dedup)

    @app.post(
        "/api/v1/jobs/solve",
        response_model=JobSubmitResponse,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["jobs"],
    )
    def api_submit_solve_job(
        req: SolveRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: Principal = Depends(_require_role(Role.OPERATOR)),
    ) -> JobSubmitResponse:
        _parse_scale_or_422(req.objective_unit_scale)
        safe_wh = _validate_webhook_or_400(req.webhook_url)
        idem = idempotency_key or req.idempotency_key

        def _work(emit: Callable[[str, str], None]) -> dict[str, Any]:
            emit("verifying_and_solving", "Running MMVE gate, compiler, HiGHS, and solution verifier...")
            res = _exec_solve(req)
            return res.model_dump(mode="json")

        rec, dedup = job_manager.submit(
            kind=JobKind.SOLVE,
            fn=_work,
            tenant_id=principal.tenant_id,
            created_by=principal.subject,
            idempotency_key=idem,
            webhook_url=safe_wh,
        )
        _audit(request, principal, action="jobs.submit_solve", decision="QUEUED", resource_id=rec.job_id, details={"deduplicated": dedup})
        return _submit_response(rec, dedup)

    @app.post(
        "/api/v1/jobs/generate-and-solve",
        response_model=JobSubmitResponse,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["jobs"],
    )
    def api_submit_generate_job(
        req: GenerateAndSolveRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: Principal = Depends(_require_role(Role.OPERATOR)),
    ) -> JobSubmitResponse:
        _check_psir_lock_or_409(req)
        _parse_scale_or_422(req.objective_unit_scale)
        safe_wh = _validate_webhook_or_400(req.webhook_url)
        model = _resolve_model(resolver, req.provider, req.model_name)
        idem = idempotency_key or req.idempotency_key

        def _work(emit: Callable[[str, str], None]) -> dict[str, Any]:
            emit("generating", f"Running LangGraph ModelGenerationEngine (candidates={req.num_candidates}, max_repairs={req.max_repairs})...")
            res = _exec_generate_and_solve(req, model)
            if res.solve is not None and not res.solve.blocked_by_gate:
                emit("verified_and_solved", f"Solution verification: {res.solve.solution_verification.status.value if res.solve.solution_verification else 'N/A'}")
            return res.model_dump(mode="json")

        rec, dedup = job_manager.submit(
            kind=JobKind.GENERATE_AND_SOLVE,
            fn=_work,
            tenant_id=principal.tenant_id,
            created_by=principal.subject,
            idempotency_key=idem,
            webhook_url=safe_wh,
        )
        _audit(request, principal, action="jobs.submit_generate", decision="QUEUED", resource_id=rec.job_id, details={"deduplicated": dedup})
        return _submit_response(rec, dedup)

    @app.get("/api/v1/jobs", response_model=JobListResponse, tags=["jobs"])
    def api_list_jobs(
        job_status: JobStatus | None = Query(default=None, alias="status"),
        limit: int = Query(default=50, ge=1, le=200),
        principal: Principal = Depends(_require_role(Role.VIEWER)),
    ) -> JobListResponse:
        items = job_manager.list_jobs(
            tenant_id=_tenant_scope(principal),
            status=job_status,
            limit=limit,
        )
        return JobListResponse(total=len(items), jobs=items)

    @app.get("/api/v1/jobs/{job_id}", response_model=JobRecord, tags=["jobs"])
    def api_get_job(
        job_id: str,
        principal: Principal = Depends(_require_role(Role.VIEWER)),
    ) -> JobRecord:
        rec = job_manager.get(job_id, tenant_id=_tenant_scope(principal))
        if rec is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown job_id {job_id!r}")
        return rec

    @app.post("/api/v1/jobs/{job_id}/cancel", response_model=JobRecord, tags=["jobs"])
    def api_cancel_job(
        job_id: str,
        request: Request,
        principal: Principal = Depends(_require_role(Role.OPERATOR)),
    ) -> JobRecord:
        rec = job_manager.cancel(job_id, tenant_id=_tenant_scope(principal))
        if rec is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown job_id {job_id!r}")
        _audit(request, principal, action="jobs.cancel", decision=rec.status.value, resource_id=job_id)
        return rec

    @app.get("/api/v1/jobs/{job_id}/events", tags=["jobs"])
    async def api_stream_job_events(
        job_id: str,
        principal: Principal = Depends(_require_role(Role.VIEWER)),
    ) -> StreamingResponse:
        tenant = _tenant_scope(principal)
        if job_manager.get(job_id, tenant_id=tenant) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown job_id {job_id!r}")

        async def _event_stream() -> AsyncIterator[str]:
            sent = 0
            while True:
                rec = job_manager.get(job_id, tenant_id=tenant)
                if rec is None:
                    break
                while sent < len(rec.events):
                    ev = rec.events[sent]
                    sent += 1
                    yield f"event: progress\ndata: {ev.model_dump_json()}\n\n"
                if rec.status in (JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED):
                    yield f"event: done\ndata: {json.dumps({'job_id': rec.job_id, 'status': rec.status.value, 'progress_stage': rec.progress_stage, 'error': rec.error})}\n\n"
                    break
                await asyncio.sleep(0.05)

        return StreamingResponse(_event_stream(), media_type="text/event-stream")

    # -----------------------------------------------------------------------
    # Compliance Audit Trail Query
    # -----------------------------------------------------------------------

    @app.get("/api/v1/audit/logs", response_model=AuditLogListResponse, tags=["audit"])
    def api_audit_logs(
        action: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        principal: Principal = Depends(_require_role(Role.VIEWER)),
    ) -> AuditLogListResponse:
        logs = db_store.list_audit_logs(
            tenant_id=_tenant_scope(principal),
            action=action,
            limit=limit,
        )
        return AuditLogListResponse(total=len(logs), logs=logs)

    return app


app = create_app()
