"""FastAPI application entrypoint."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from agenttrust import __version__
from agenttrust.app.api.routes_agents import router as agents_router
from agenttrust.app.api.routes_security import router as security_router
from agenttrust.app.api.routes_tasks import audit_router, reputation_router, tasks_router
from agenttrust.app.config import Settings, get_settings
from agenttrust.app.database.session import database_status, init_db, make_engine, make_session_factory

from fastapi.staticfiles import StaticFiles



def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = make_engine(settings.database_url)
        init_db(engine)
        app.state.settings = settings
        app.state.engine = engine
        app.state.session_factory = make_session_factory(engine)
        yield
        engine.dispose()

    app = FastAPI(
        title="AgentTrust",
        version=__version__,
        summary="Trusted local network for registered AI agents.",
        lifespan=lifespan,
    )
    app.mount("/ui", StaticFiles(directory="agenttrust/dashboard", html=True), name="ui")

    app.include_router(agents_router)
    app.include_router(tasks_router)
    app.include_router(reputation_router)
    app.include_router(audit_router)
    app.include_router(security_router)

    @app.get("/health")
    def health() -> dict[str, object]:
        status = database_status(app.state.engine)
        return {
            "status": "ok" if status["database"] == "ok" else "degraded",
            "version": __version__,
            "mode": "mock" if settings.mock_mode else "live",
            **status,
        }

    return app


app = create_app()
