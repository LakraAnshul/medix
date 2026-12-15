"""FastAPI entry point.

Run from the repository root:   npm run backend:dev     (uvicorn on http://172.16.115.63:3000)
The Vite dev server proxies /api to it, so the browser only ever talks to its own origin.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import Settings, get_settings
from .health_discussion import rank_demo_discussion
from .journal_assistant import HISTORY_DAYS, JournalRequest, explain_journal, generate_facts, generate_presentation_facts, plain_summary
from .llm import LLMExtractor
from .repository import AuthError, UpstreamError, VocabularyCache
from .schemas import RecommendRequest, RecommendResponse
from .security import RequestContext, SlidingWindowLimiter, authenticate
from .service import recommend

log = logging.getLogger("medix.medicine")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings
        app.state.http = httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=8.0),
            limits=httpx.Limits(max_connections=40, max_keepalive_connections=20),
        )
        app.state.cache = VocabularyCache(settings.vocabulary_ttl_s)
        app.state.llm = LLMExtractor(settings, app.state.http)
        app.state.limiter = SlidingWindowLimiter(settings.rate_limit_per_minute)
        try:
            yield
        finally:
            await app.state.http.aclose()

    app = FastAPI(
        title="MedPulse Medicine Recommendation API",
        version="0.1.0",
        description=(
            "Deterministic ingredient + strength + dosage-form matching against the Phase 1 medicine "
            "master data. LLMs only read the user's text; they never decide equivalence."
        ),
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
        max_age=600,
    )

    @app.middleware("http")
    async def no_store(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(UpstreamError)
    async def upstream_error(_: Request, exc: UpstreamError):
        log.warning("upstream error: %s", exc)
        return JSONResponse(status_code=502, content={"detail": "The medicine database is temporarily unavailable."})

    @app.exception_handler(AuthError)
    async def auth_error(_: Request, __: AuthError):
        return JSONResponse(status_code=401, content={"detail": "Your session is not valid. Please sign in again."})

    @app.exception_handler(Exception)
    async def unexpected(_: Request, exc: Exception):
        log.exception("unexpected error: %s", type(exc).__name__)
        return JSONResponse(status_code=500, content={"detail": "Something went wrong. Please try again."})

    @app.get("/api/health")
    async def health():
        return {"status": "ok"}

    @app.post("/api/health/demo-discussion")
    async def demo_discussion(request: Request, ctx: RequestContext = Depends(authenticate)):
        days = await ctx.repo.dashboard_demo_days()
        if not days:
            raise HTTPException(status_code=404, detail="No dashboard demo is available for this account.")
        return await rank_demo_discussion(days, request.app.state.llm)

    @app.post("/api/health/journal-report")
    async def journal_report(body: JournalRequest, request: Request, ctx: RequestContext = Depends(authenticate)):
        try:
            zone = ZoneInfo(body.time_zone)
        except (ZoneInfoNotFoundError, ValueError):
            raise HTTPException(status_code=422, detail="Choose a valid time zone.") from None
        if body.source == "presentation":
            try:
                days = await ctx.repo.journal_presentation_days()
            except UpstreamError:
                raise HTTPException(status_code=502, detail="Presentation data is temporarily unavailable.") from None
            if not days:
                raise HTTPException(status_code=404, detail="This account has no presentation data.")
            try:
                facts = generate_presentation_facts(days, zone, body.change_date, body)
            except ValueError:
                raise HTTPException(status_code=422, detail="Choose a date within the presentation sample.") from None
            answer = await explain_journal(facts, body.focus, body.use_ai, request.app.state.llm)
            return {"report": facts, "answer": answer}
        now = datetime.now(zone)
        today = now.date()
        first = today - timedelta(days=HISTORY_DAYS)
        lower_limit = date(1900, 1, 8) if body.all_history else first
        if body.change_date and not lower_limit <= body.change_date <= today:
            raise HTTPException(status_code=422, detail="Choose a medication-change date within the selected history range.")
        start = datetime.combine(date(1900, 1, 1) if body.all_history else first, time.min, zone)
        try:
            readings, events = await ctx.repo.journal_report_records(start.isoformat(), now.isoformat())
        except UpstreamError:
            raise HTTPException(status_code=502, detail="The journal report is temporarily unavailable.") from None
        facts = generate_facts(readings, events, today, zone, body.change_date, body.all_history)
        facts["summary"] = plain_summary(readings, events, today, zone, body)
        explanation = await explain_journal(facts, body.focus, body.use_ai, request.app.state.llm)
        return {"report": facts, "answer": explanation}

    @app.post("/api/medicine/recommend", response_model=RecommendResponse)
    async def recommend_endpoint(
        body: RecommendRequest, request: Request, ctx: RequestContext = Depends(authenticate)
    ) -> RecommendResponse:
        state = request.app.state
        return await recommend(
            body.query,
            str(body.medicine_id) if body.medicine_id else None,
            ctx.repo,
            state.cache,
            state.llm,
            state.settings.max_query_chars,
        )

    return app
