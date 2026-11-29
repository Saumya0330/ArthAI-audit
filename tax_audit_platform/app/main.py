"""FastAPI app factory."""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import __version__
from app.api.router import api_router
from app.db.engine import engine
from app.config import settings
from app.llm.llm_service import LLMBudgetExceeded, LLMDisabled, LLMError, LLMOutputError, LLMRefusal, LLMTimeout
from app.services.errors import ServiceError


log = logging.getLogger(__name__)


async def autoload_rules() -> None:
    """Idempotent rule-pack/law load at start (M3 section 9.1). Never prevents the API from starting."""
    from app.audit.packs import load_rules
    from app.db.engine import async_session_factory

    try:
        async with async_session_factory() as db:
            report = await load_rules(db, settings.rules_path, enable_selftest=settings.enable_selftest)
        log.info("rules loaded: %d new, %d unchanged, %d refused", len(report.loaded), len(report.unchanged), len(report.refused))
        for refused in report.refused:
            log.warning("rule load refused: %s", refused["item"])
    except Exception as exc:  # noqa: BLE001 - e.g. migrations not applied yet
        log.warning("rule load skipped (%s)", type(exc).__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await autoload_rules()
    yield
    await engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(title="Tax Audit Platform", version=__version__, lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=False,
    )

    @app.exception_handler(ServiceError)
    async def _service_error_handler(_request: Request, exc: ServiceError) -> JSONResponse:
        content: dict = {"detail": exc.message}
        errors = getattr(exc, "errors", None)  # ValidationFailedError / GateFailedError
        if errors:
            content["errors"] = errors
        return JSONResponse(status_code=exc.status_code, content=content)

    @app.exception_handler(LLMError)
    async def _llm_error_handler(_request: Request, exc: LLMError) -> JSONResponse:
        status = {LLMDisabled: 403, LLMBudgetExceeded: 429, LLMRefusal: 422, LLMOutputError: 502, LLMTimeout: 504}.get(type(exc), 503)
        return JSONResponse(status_code=status, content={"detail": str(exc), "code": type(exc).__name__})

    @app.get("/health", tags=["health"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(api_router)
    return app


app = create_app()
