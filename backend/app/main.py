"""FastAPI application entry point."""

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.conversations import router as conversations_router
from app.api.routes import router as api_router
from app.core.conversation_lock import ConversationLockRegistry
from app.core.config import Settings, get_settings
from app.core.rate_limit import InMemoryRateLimiter

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
PUBLIC_ASSET_DIRECTORIES = ("css", "js", "vendor", "assets", "images")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the API using the supplied settings or the cached app settings."""

    app_settings = settings or get_settings()
    application = FastAPI(
        title=app_settings.app_name,
        description="MediSphere AI healthcare information assistant API.",
        version="0.1.0",
    )
    application.state.settings = app_settings
    application.state.rate_limiter = InMemoryRateLimiter()
    application.state.conversation_locks = ConversationLockRegistry()

    @application.middleware("http")
    async def apply_security_headers(request: Request, call_next):
        """Add browser hardening headers to application responses.

        Swagger's development HTML uses inline and CDN assets, so the API CSP
        is omitted only for the interactive documentation routes.
        """

        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        if request.url.path not in {"/docs", "/redoc", "/openapi.json"}:
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; base-uri 'self'; object-src 'none'; "
                "frame-ancestors 'none'; form-action 'self'; script-src 'self'; "
                "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                "font-src 'self'; connect-src 'self'",
            )
        if app_settings.app_environment == "production":
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000"
            )
        return response

    allowed_origins = app_settings.cors_allowed_origins
    if allowed_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=allowed_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["*"],
        )
    application.include_router(api_router)
    application.include_router(conversations_router)

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        """Return validation details without echoing submitted field values."""

        del request
        safe_errors = [
            {"loc": error["loc"], "msg": error["msg"], "type": error["type"]}
            for error in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={"detail": safe_errors},
        )

    @application.get("/", include_in_schema=False)
    def landing_page() -> FileResponse:
        return FileResponse(FRONTEND_DIR / "index.html", media_type="text/html")

    @application.get("/auth.html", include_in_schema=False)
    def authentication_page() -> FileResponse:
        return FileResponse(FRONTEND_DIR / "auth.html", media_type="text/html")

    @application.get("/chat.html", include_in_schema=False)
    def chat_page() -> FileResponse:
        return FileResponse(FRONTEND_DIR / "chat.html", media_type="text/html")

    @application.get("/favicon.svg", include_in_schema=False)
    def favicon() -> FileResponse:
        return FileResponse(FRONTEND_DIR / "favicon.svg", media_type="image/svg+xml")

    for directory_name in PUBLIC_ASSET_DIRECTORIES:
        directory = FRONTEND_DIR / directory_name
        if directory.is_dir():
            application.mount(
                f"/{directory_name}",
                StaticFiles(directory=directory, html=False),
                name=f"frontend-{directory_name}",
            )

    return application


app = create_app()
