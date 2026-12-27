"""Build the API without opening connections or writing to the filesystem."""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.core.config import settings
from app.modules.ai.limits import create_limiter
from app.modules.feed.snapshots import FeedOrders
from app.core.exceptions import register_exception_handlers
from app.core.lifespan import lifespan
from app.core.middleware import RequestIdMiddleware
from app.core.schemas import HealthResponse, RootResponse
from app.api.v1.router import router as api_router
from app.api.openapi import configure_openapi
from app.modules.media.router import serve_upload


async def health_check():
    """Liveness: the process answers. Render and Compose restart the API when this fails."""
    return {"status": "healthy", "message": "Student Forum API is running"}


async def dependency_status(request: Request) -> dict[str, str]:
    """Report optional services. An outage is still HTTP 200, because the API keeps working."""
    client, health = request.app.state.redis_async, request.app.state.redis_health
    if client is None:
        return {"redis": "disabled"}
    if not health.available():
        return {"redis": "degraded"}
    try:
        await client.ping()
    except Exception as error:  # Any reason means the same to the caller; only its type is logged.
        health.failure(error)
        return {"redis": "degraded"}
    health.success()
    return {"redis": "ok"}


async def root():
    """Point a visitor of the API address to its documentation."""
    return {
        "message": "Welcome to Student Forum API",
        "version": "1.0.0",
        "docs": "/docs",
        "openapi_schema": "/openapi.json",
    }


def register_middleware(app: FastAPI) -> None:
    """Add request IDs and allow the configured frontend origins (CORS)."""
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=['X-Request-ID', 'Location', 'Retry-After'],
    )


def register_routers(app: FastAPI) -> None:
    """Mount /api/v1 and the system routes outside it."""
    app.include_router(api_router)
    app.add_api_route('/health', health_check, methods=['GET'], response_model=HealthResponse, operation_id='system_health')
    # For operators, not API consumers, so it is left out of the public OpenAPI contract.
    app.add_api_route('/health/dependencies', dependency_status, methods=['GET'], include_in_schema=False,
                      operation_id='system_dependencies')
    # Registered before the /uploads mount. Not part of the contract: clients only follow the returned URL.
    app.add_api_route('/uploads/{filename}', serve_upload, methods=['GET', 'HEAD'], include_in_schema=False,
                      operation_id='media_serve_upload')
    app.add_api_route('/', root, methods=['GET'], response_model=RootResponse, operation_id='system_root')


def create_app() -> FastAPI:
    """Create an independent app; lifespan opens its resources when the server starts."""
    app = FastAPI(
        title="UITConnect V2 REST API",
        description="REST API v1; authoritative reference: docs/API_CONTRACT.md",
        version="1.0.0",
        debug=False,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.feed_orders = FeedOrders()
    app.state.ai_limiter = create_limiter(settings, app.state)
    register_middleware(app)
    register_exception_handlers(app)
    register_routers(app)
    # Lifespan creates the directory before requests are accepted.
    app.mount("/uploads", StaticFiles(directory=settings.upload_dir, check_dir=False), name="uploads")
    configure_openapi(app)
    return app
