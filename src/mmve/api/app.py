"""FastAPI HTTP & SSE service for MMVE (v1).

Thin, strictly typed service layer over `mmve`, `mmve.llm`, and `mmve.solver`:
- Versioned `/api/v1` endpoints for web frontends and external business systems (ERP/WMS).
- CORS configuration ready for SPA/Next.js frontends.
- Synchronous endpoints for fast verification/solving and asynchronous `/api/v1/jobs/*`
  endpoints (`202 Accepted`) with `Idempotency-Key` deduplication, status polling,
  Server-Sent Events (`GET /api/v1/jobs/{job_id}/events`), and optional webhook callbacks.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
import os
from typing import Any, AsyncIterator, Callable

from fastapi import FastAPI, Header, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
import highspy

from mmve.api.jobs import JobManager, WebhookSender
from mmve.api.schemas import (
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
    PSIRReviseRequest,
    PSIRReviseResponse,
    PSIRValidateRequest,
    PSIRValidateResponse,
    SolveRequest,
    VerifyRequest,
)
from mmve.cli import _load_chat_model
from mmve.engine import verify_candidate
from mmve.llm import (
    PATTERN_LIBRARY,
    GuardrailAudit,
    GuardrailConfig,
    GuardrailViolationError,
    ModelGenerationEngine,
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


def create_app(
    *,
    cors_origins: list[str] | None = None,
    max_workers: int = 2,
    chat_model_resolver: ChatModelResolver | None = None,
    webhook_sender: WebhookSender | None = None,
) -> FastAPI:
    """Create and configure a FastAPI instance for MMVE."""
    job_manager = JobManager(max_workers=max_workers, webhook_sender=webhook_sender)
    resolver: ChatModelResolver = chat_model_resolver or _load_chat_model

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            job_manager.shutdown(wait=True)

    app = FastAPI(
        title="MMVE API — Mathematical Model Verification Engine",
        version="1.0.0",
        description=(
            "Verification-first Operations Research & LLM API: PSIR lifecycle, "
            "LLM guardrails & brainstorming, 8-stage formal MMVE gate, LangChain/LangGraph "
            "Model Generation Engine, deterministic HiGHS solver, independent solution verification, and async jobs."
        ),
        lifespan=lifespan,
    )
    app.state.job_manager = job_manager

    origins = cors_origins if cors_origins is not None else _default_cors_origins()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # -----------------------------------------------------------------------
    # Health, Service Metadata & Guardrails Pre-Check
    # -----------------------------------------------------------------------

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    @app.get("/api/v1/meta", response_model=HealthResponse, tags=["system"])
    def health() -> HealthResponse:
        h = highspy.Highs()
        contracts = sorted(set(ORACLE_REGISTRY.keys()) | {"declarative"})
        return HealthResponse(
            solver_version=str(h.version()),
            supported_contracts=contracts,
            modeling_patterns=[p.pattern_id for p in PATTERN_LIBRARY],
        )

    @app.post("/api/v1/guardrails/check", response_model=GuardrailAudit, tags=["guardrails"])
    def api_check_guardrails(req: GuardrailCheckRequest) -> GuardrailAudit:
        return check_input_guardrails(req.text, config=req.config)

    # -----------------------------------------------------------------------
    # PSIR Lifecycle (Brainstorm -> Extract -> Validate/Clarify -> Confirm -> Revise)
    # -----------------------------------------------------------------------

    @app.post("/api/v1/psir/brainstorm", response_model=BrainstormResponse, tags=["psir"])
    def api_brainstorm_psir(req: BrainstormRequest) -> BrainstormResponse:
        model = _resolve_model(resolver, req.provider, req.model_name)
        engine = ModelGenerationEngine(model, guardrail_config=req.guardrail_config)
        try:
            proposal, audit = engine.brainstorm_problem(req.user_input)
        except GuardrailViolationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=exc.violation.model_dump(),
            ) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        return BrainstormResponse(proposal=proposal, guardrail_audit=audit)

    @app.post("/api/v1/psir/validate", response_model=PSIRValidateResponse, tags=["psir"])
    def api_validate_psir(req: PSIRValidateRequest) -> PSIRValidateResponse:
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
    def api_extract_psir(req: PSIRExtractRequest) -> PSIRExtractResponse:
        model = _resolve_model(resolver, req.provider, req.model_name)
        engine = ModelGenerationEngine(model, guardrail_config=req.guardrail_config)
        try:
            proposal = engine.extract_requirements(
                req.user_requirements,
                contract_hint=req.contract_hint,
            )
        except GuardrailViolationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=exc.violation.model_dump(),
            ) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        clar = engine.inspect_clarifications(proposal.psir)
        return PSIRExtractResponse(proposal=proposal, clarification=clar)

    @app.post("/api/v1/psir/confirm", response_model=PSIRConfirmResponse, tags=["psir"])
    def api_confirm_psir(req: PSIRConfirmRequest) -> PSIRConfirmResponse:
        try:
            confirmed, digest = ModelGenerationEngine.apply_clarifications_and_confirm(
                req.draft_psir,
                authority=req.authority,
                question_resolutions=req.question_resolutions,
                confirm_assumption_ids=req.confirm_assumption_ids,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        return PSIRConfirmResponse(
            confirmed_psir=confirmed,
            psir_sha256=digest,
            revision=int(confirmed["revision"]),
        )

    @app.post("/api/v1/psir/revise", response_model=PSIRReviseResponse, tags=["psir"])
    def api_revise_psir(req: PSIRReviseRequest) -> PSIRReviseResponse:
        try:
            revised = revise_psir_requirement(
                req.psir,
                requirement_id=req.requirement_id,
                new_statement=req.new_statement,
                data_updates=req.data_updates,
            )
        except KeyError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        clar = ModelGenerationEngine.inspect_clarifications(revised)
        return PSIRReviseResponse(
            draft_psir=revised,
            revision=int(revised["revision"]),
            clarification=clar,
        )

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

    def _exec_generate_and_solve(req: GenerateAndSolveRequest, model: Any) -> GenerateAndSolveResponse:
        scale = _parse_scale_or_422(req.objective_unit_scale)
        engine = ModelGenerationEngine(model, guardrail_config=req.guardrail_config or GuardrailConfig())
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
            )
            return GenerateAndSolveResponse(generation=gen_res, solve=e2e)
        gen_res = engine.generate_verified_model(
            req.confirmed_psir,
            max_repairs=req.max_repairs,
            num_candidates=req.num_candidates,
            checks=req.checks,
            cases=req.cases,
            preferences=req.preferences,
        )
        return GenerateAndSolveResponse(generation=gen_res, solve=None)

    @app.post("/api/v1/verify", response_model=VerificationReport, tags=["verification"])
    def api_verify(req: VerifyRequest) -> VerificationReport:
        return _exec_verify(req)

    @app.post("/api/v1/solve", response_model=EndToEndSolveResult, tags=["solver"])
    def api_solve(req: SolveRequest) -> EndToEndSolveResult:
        return _exec_solve(req)

    @app.post("/api/v1/generate-and-solve", response_model=GenerateAndSolveResponse, tags=["generation"])
    def api_generate_and_solve(req: GenerateAndSolveRequest) -> GenerateAndSolveResponse:
        _check_psir_lock_or_409(req)
        model = _resolve_model(resolver, req.provider, req.model_name)
        return _exec_generate_and_solve(req, model)

    # -----------------------------------------------------------------------
    # Asynchronous Job Execution (202 Accepted + Polling + SSE + Webhooks)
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
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JobSubmitResponse:
        _parse_scale_or_422(req.objective_unit_scale)
        idem = idempotency_key or req.idempotency_key

        def _work(emit: Callable[[str, str], None]) -> dict[str, Any]:
            emit("verifying", "Running 8-stage MMVE formal verification...")
            rep = _exec_verify(req)
            return rep.model_dump(mode="json")

        rec, dedup = job_manager.submit(
            kind=JobKind.VERIFY,
            fn=_work,
            idempotency_key=idem,
            webhook_url=req.webhook_url,
        )
        return _submit_response(rec, dedup)

    @app.post(
        "/api/v1/jobs/solve",
        response_model=JobSubmitResponse,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["jobs"],
    )
    def api_submit_solve_job(
        req: SolveRequest,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JobSubmitResponse:
        _parse_scale_or_422(req.objective_unit_scale)
        idem = idempotency_key or req.idempotency_key

        def _work(emit: Callable[[str, str], None]) -> dict[str, Any]:
            emit("verifying_and_solving", "Running MMVE gate, compiler, HiGHS, and solution verifier...")
            res = _exec_solve(req)
            return res.model_dump(mode="json")

        rec, dedup = job_manager.submit(
            kind=JobKind.SOLVE,
            fn=_work,
            idempotency_key=idem,
            webhook_url=req.webhook_url,
        )
        return _submit_response(rec, dedup)

    @app.post(
        "/api/v1/jobs/generate-and-solve",
        response_model=JobSubmitResponse,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["jobs"],
    )
    def api_submit_generate_job(
        req: GenerateAndSolveRequest,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JobSubmitResponse:
        _check_psir_lock_or_409(req)
        _parse_scale_or_422(req.objective_unit_scale)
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
            idempotency_key=idem,
            webhook_url=req.webhook_url,
        )
        return _submit_response(rec, dedup)

    @app.get("/api/v1/jobs", response_model=JobListResponse, tags=["jobs"])
    def api_list_jobs(
        job_status: JobStatus | None = Query(default=None, alias="status"),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> JobListResponse:
        items = job_manager.list_jobs(status=job_status, limit=limit)
        return JobListResponse(total=len(items), jobs=items)

    @app.get("/api/v1/jobs/{job_id}", response_model=JobRecord, tags=["jobs"])
    def api_get_job(job_id: str) -> JobRecord:
        rec = job_manager.get(job_id)
        if rec is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown job_id {job_id!r}")
        return rec

    @app.post("/api/v1/jobs/{job_id}/cancel", response_model=JobRecord, tags=["jobs"])
    def api_cancel_job(job_id: str) -> JobRecord:
        rec = job_manager.cancel(job_id)
        if rec is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown job_id {job_id!r}")
        return rec

    @app.get("/api/v1/jobs/{job_id}/events", tags=["jobs"])
    async def api_stream_job_events(job_id: str) -> StreamingResponse:
        if job_manager.get(job_id) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown job_id {job_id!r}")

        async def _event_stream() -> AsyncIterator[str]:
            sent = 0
            while True:
                rec = job_manager.get(job_id)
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

    return app


app = create_app()
