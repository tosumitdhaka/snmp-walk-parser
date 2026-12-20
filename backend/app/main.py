from __future__ import annotations

import html as html_lib
import logging
import os
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from sqlalchemy import text

from app.api.router import router as api_router
from app.core.config import get_settings
from app.core.deps import AppContainer
from app.core.events import get_event_bus
from app.core.logging import configure_logging, emit_backend_log
from app.db.migrations import upgrade_database
from app.db.session import get_engine
from app.services.bundle_state import set_bundle
from app.services.bundles import BundleService, BundleServiceError
from app.services.realtime import ws_manager
from app.services.state_store import init_state_store
from app.services.runtime import shutdown_runtime_service


class SPAStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):  # type: ignore[override]
        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code == 404 and scope["method"] == "GET":
                return await super().get_response("index.html", scope)
            raise
        if response.status_code == 404 and scope["method"] == "GET":
            return await super().get_response("index.html", scope)
        return response


logger = logging.getLogger(__name__)

_QUIET_GET_API_PATHS = {
    "/api/simulator/logs",
    "/api/simulator/status",
    "/api/traps/",
    "/api/traps/status",
}


def _request_debug_logging_enabled(settings) -> bool:
    return getattr(logging, str(settings.log_level).upper(), logging.INFO) <= logging.DEBUG


def _ensure_internal_packages_on_path() -> None:
    packages_dir = Path(__file__).resolve().parents[1] / "packages"
    for pkg_name in ("trishul_mib_manager", "trishul_snmp_lab"):
        pkg_path = packages_dir / pkg_name
        if pkg_path.is_dir() and str(pkg_path) not in sys.path:
            sys.path.insert(0, str(pkg_path))


@asynccontextmanager
async def lifespan(application: FastAPI):
    settings = get_settings()
    configure_logging(settings, announce=False)
    from app.db.session import create_session_factory
    init_state_store(create_session_factory(settings.database_url))
    logger.info("Applying database migrations for %s", settings.database_url)
    upgrade_database()
    if settings.file_logging_enabled:
        logger.info("Backend log file is available at %s", settings.log_file)
    else:
        logger.info("Backend logging is routed to stdout/stderr.")

    from app.services.runtime import get_runtime_service
    from app.services.state_store import get_state_store

    state = get_state_store()
    runtime_service = get_runtime_service()
    event_bus = get_event_bus()
    _ensure_internal_packages_on_path()
    from trishul_mib_manager import InProcessMibProvider, MIB_BUNDLE_ACTIVATED_TOPIC

    mib_provider = InProcessMibProvider()
    if hasattr(runtime_service, "set_mib_provider"):
        runtime_service.set_mib_provider(mib_provider)
    unsubscribe_bundle_activated = (
        event_bus.subscribe(
            MIB_BUNDLE_ACTIVATED_TOPIC,
            runtime_service.on_bundle_activated,
        )
        if hasattr(runtime_service, "on_bundle_activated")
        else None
    )
    application.state.mib_provider = mib_provider
    application.state.container = AppContainer(
        settings=settings,
        runtime_service=runtime_service,
        state_store=state,
        ws_manager=ws_manager,
        event_bus=event_bus,
    )

    bundle_service = BundleService(settings)
    try:
        bootstrap_bundle = bundle_service.ensure_bootstrap_bundle()
        if bootstrap_bundle is not None:
            logger.info(
                "Effective bundle ready: %s (%s)",
                bootstrap_bundle["bundle_key"],
                bootstrap_bundle["status"],
            )
    except BundleServiceError:
        logger.exception("Failed to prepare the bundled starter MIB set")

    # Load the active bundle into memory for catalog/browser queries
    try:
        from trishul_snmp import load_bundle as _load_bundle
        summary = bundle_service.get_effective_bundle_summary()
        if summary:
            set_bundle(_load_bundle(summary["storage_path"]), summary.get("id"))
            logger.info("Loaded MIB bundle into memory: %s", summary["bundle_key"])
    except Exception:
        logger.exception("Failed to load active bundle into memory")
    engine = get_engine()
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))

    # Auto-start simulator and trap receiver if configured
    try:
        from app.services import simulator_service, traps_service
        from app.services.state_store import (
            _AUTO_START_SIMULATOR_KEY, _AUTO_START_TRAP_RECEIVER_KEY,
            _SIMULATOR_PORT_KEY, _SIMULATOR_COMMUNITY_KEY,
            _LISTENER_PORT_KEY, _LISTENER_COMMUNITY_KEY, _TRAP_RESOLVE_MIBS_KEY,
        )
        snap = state.snapshot()
        if snap.get(_AUTO_START_SIMULATOR_KEY):
            port = state.coerce_port(snap.get(_SIMULATOR_PORT_KEY), default=1061)
            community = state.coerce_community(snap.get(_SIMULATOR_COMMUNITY_KEY), default="public")
            try:
                await simulator_service.start(port=port, community=community, settings=settings, state=state, runtime_service=runtime_service)
            except Exception as exc:
                logger.error("Simulator auto-start failed: %s", exc)
        if snap.get(_AUTO_START_TRAP_RECEIVER_KEY):
            port = state.coerce_port(snap.get(_LISTENER_PORT_KEY), default=1162)
            community = state.coerce_community(snap.get(_LISTENER_COMMUNITY_KEY), default="public")
            resolve_mibs = bool(snap.get(_TRAP_RESOLVE_MIBS_KEY, True))
            try:
                await traps_service.start_listener(port=port, community=community, resolve_mibs=resolve_mibs, settings=settings, state=state, runtime_service=runtime_service)
            except Exception as exc:
                logger.error("Trap receiver auto-start failed: %s", exc)
    except Exception as exc:
        logger.exception("Failed to check autostart settings: %s", exc)

    try:
        yield
    finally:
        logger.info("Application shutdown requested.")
        if unsubscribe_bundle_activated is not None:
            unsubscribe_bundle_activated()
        shutdown_failed = False
        try:
            await ws_manager.shutdown()
        except Exception:
            logger.exception("WebSocket shutdown failed during application shutdown")
        try:
            await shutdown_runtime_service()
        except Exception:
            shutdown_failed = True
            logger.exception("Runtime shutdown failed during application shutdown")
            raise
        finally:
            engine.dispose()
        if not shutdown_failed:
            logger.info("Application shutdown complete.")


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
    )

    allowed_origins = [
        origin.strip()
        for origin in os.getenv(
            "ALLOWED_ORIGINS",
            "http://localhost:8980,http://localhost:8000,http://localhost:5173",
        ).split(",")
        if origin.strip()
    ]

    application.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def security_headers_middleware(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @application.middleware("http")
    async def request_logging_middleware(request: Request, call_next):
        started_at = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            elapsed_ms = (time.perf_counter() - started_at) * 1000
            message = (
                f"HTTP {request.method} {request.url.path} failed after {elapsed_ms:.2f}ms "
                f"from {request.client.host if request.client is not None else '-'}"
            )
            logger.exception(message)
            raise

        elapsed_ms = (time.perf_counter() - started_at) * 1000
        quiet_poll = request.method == "GET" and request.url.path in _QUIET_GET_API_PATHS
        level: int | None = None
        if response.status_code >= 500:
            level = logging.ERROR
        elif response.status_code >= 400:
            level = logging.WARNING
        elif (
            request.url.path.startswith("/api")
            and not quiet_poll
            and _request_debug_logging_enabled(settings)
        ):
            level = logging.DEBUG

        if level is not None:
            message = (
                f"HTTP {request.method} {request.url.path} -> {response.status_code} "
                f"in {elapsed_ms:.2f}ms from {request.client.host if request.client is not None else '-'}"
            )
            emit_backend_log(
                message,
                level=level,
                logger_name="app.http",
                settings=settings,
            )
        return response

    application.include_router(api_router)

    if settings.frontend_dist_dir.exists():
        application.mount(
            "/",
            SPAStaticFiles(directory=str(settings.frontend_dist_dir), html=True),
            name="frontend",
        )
    else:
        @application.get("/", include_in_schema=False)
        def frontend_placeholder() -> HTMLResponse:
            version = settings.app_version
            html = """
                <!doctype html>
                <html lang="en">
                  <head>
                    <meta charset="utf-8" />
                    <meta name="viewport" content="width=device-width, initial-scale=1" />
                    <title>Trishul SNMP Suite __VERSION__</title>
                    <style>
                      body {
                        font-family: "Trebuchet MS", "Segoe UI", sans-serif;
                        margin: 0;
                        min-height: 100vh;
                        display: grid;
                        place-items: center;
                        background: linear-gradient(135deg, #f7f2e8, #edf6f3);
                        color: #123239;
                      }
                      main {
                        max-width: 42rem;
                        padding: 2rem 2.25rem;
                        border-radius: 1.25rem;
                        background: rgba(255, 255, 255, 0.88);
                        box-shadow: 0 1.5rem 3rem rgba(18, 50, 57, 0.08);
                      }
                      code {
                        background: rgba(18, 50, 57, 0.08);
                        padding: 0.2rem 0.4rem;
                        border-radius: 0.4rem;
                      }
                    </style>
                  </head>
                  <body>
                    <main>
                      <p>Trishul SNMP Suite __VERSION__ backend is running.</p>
                      <h1>Frontend build not found.</h1>
                      <p>
                        Run <code>npm install</code> and <code>npm run build</code>
                        inside <code>frontend/</code> to generate the UI artifact.
                      </p>
                    </main>
                  </body>
                </html>
                """
            return HTMLResponse(html.replace("__VERSION__", html_lib.escape(str(version))))

    return application


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8000")),
    )
