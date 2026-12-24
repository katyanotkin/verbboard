from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send

# Import plugins so they self-register on module import.
import core.languages.en.plugin  # noqa: F401
import core.languages.es.plugin  # noqa: F401
import core.languages.fr.plugin  # noqa: F401
import core.languages.he.plugin  # noqa: F401
import core.languages.it.plugin  # noqa: F401
import core.languages.pt.plugin  # noqa: F401
import core.languages.ru.plugin  # noqa: F401
import core.languages.tr.plugin  # noqa: F401
from app.routes.about import router as about_router
from app.routes.admin import router as admin_router
from app.routes.api_account import router as api_account_router
from app.routes.api_analytics import router as api_analytics_router
from app.routes.api_audio_report import router as api_audio_report_router
from app.routes.api_plus import router as api_plus_router
from app.routes.api_preferences import router as api_preferences_router
from app.routes.api_progress import router as api_progress_router
from app.routes.audio import router as audio_router
from app.routes.auth_pages import router as auth_pages_router
from app.routes.feedback import router as feedback_router
from app.routes.health import router as health_router
from app.routes.home import router as home_router
from app.routes.internal_persona_review import router as internal_persona_review_router
from app.routes.learn import router as learn_router
from app.routes.practice_fill import router as practice_fill_router
from app.routes.privacy import router as privacy_router
from app.routes.seo import router as seo_router
from app.routes.speech_poc import router as speech_poc_router
from app.routes.terms import router as terms_router
from app.routes.verbs import router as verbs_router
from app.routes.well_known import router as well_known_router
from core.audio_backend.factory import create_audio_backend
from core.settings import _resolve_environment, load_settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = load_settings()
    audio_backend = create_audio_backend(settings)

    app.state.settings = settings
    app.state.audio_backend = audio_backend

    yield


class _CachedStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


_SECURITY_HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"SAMEORIGIN"),
    (b"content-security-policy", b"frame-ancestors 'self'"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
)


class _SecurityHeadersMiddleware:
    """Adds baseline hardening headers to every HTTP response.

    Deliberately no Cross-Origin-Opener-Policy (breaks Firebase popup sign-in)
    and no full CSP (inline scripts are used); frame-ancestors only blocks
    third-party framing. Existing headers set by a route are left alone.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                headers.extend(h for h in _SECURITY_HEADERS if h[0] not in present)
                message = {**message, "headers": headers}
            await send(message)

        await self._app(scope, receive, send_with_headers)


class _PageViewMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        request = Request(scope, receive)

        if request.method != "GET":
            await self._app(scope, receive, send)
            return

        from datetime import UTC, datetime

        from core.analytics.client_context import detect_device_type
        from core.analytics.session_tracker import get_fingerprint_sid, start_session
        from core.i18n import resolve_ui_language
        from core.share_service import is_share_landing

        if request.url.path not in {"/", "/verbs", "/learn", "/feedback"}:
            await self._app(scope, receive, send)
            return

        language = request.query_params.get("language", "")
        ui_lang = resolve_ui_language(request)
        user_agent = request.headers.get("user-agent")
        # Header name is "Referer" (the historical HTTP spec misspelling), not "Referrer".
        referrer = request.headers.get("referer", "")
        # A Play Store TWA launch reports an android-app:// package URL as referrer.
        twa = referrer.lower().startswith("android-app://")
        date = datetime.now(UTC).strftime("%Y-%m-%d")
        verb_viewed = request.url.path == "/learn" and bool(request.query_params.get("verb_id"))

        home_viewed = request.url.path == "/"

        fingerprint = get_fingerprint_sid(request, date)
        await start_session(
            fingerprint,
            date,
            detect_device_type(user_agent),
            language,
            ui_lang,
            verb_viewed,
            referrer,
            home_viewed,
            twa,
            share_landed=is_share_landing(request.query_params),
        )

        await self._app(scope, receive, send)


# Interactive API docs and the OpenAPI schema are local-development only.
_DOCS_ENABLED = _resolve_environment() == "local"
app = FastAPI(
    lifespan=lifespan,
    title="VerbBoard",
    docs_url="/docs" if _DOCS_ENABLED else None,
    redoc_url="/redoc" if _DOCS_ENABLED else None,
    openapi_url="/openapi.json" if _DOCS_ENABLED else None,
)
app.add_middleware(_SecurityHeadersMiddleware)
app.add_middleware(_PageViewMiddleware)  # pure ASGI — preserves all route-handler headers
app.mount("/static", _CachedStaticFiles(directory="app/static"), name="static")

app.include_router(about_router)
app.include_router(auth_pages_router)
app.include_router(privacy_router)
app.include_router(terms_router)
app.include_router(well_known_router)
app.include_router(seo_router)
app.include_router(admin_router)
app.include_router(api_account_router)
app.include_router(api_analytics_router)
app.include_router(audio_router)
app.include_router(api_audio_report_router)
app.include_router(feedback_router)
app.include_router(health_router)
app.include_router(internal_persona_review_router)
app.include_router(home_router)
app.include_router(learn_router)
app.include_router(practice_fill_router)
app.include_router(speech_poc_router)
app.include_router(verbs_router)
app.include_router(api_preferences_router)
app.include_router(api_plus_router)
app.include_router(api_progress_router)
