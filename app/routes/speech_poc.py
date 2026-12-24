"""Throwaway proof-of-concept page for browser speech recognition (issue #166, for #130).

One word per study language on a mock board, to learn what works on the website
and inside the Play TWA. Every file is served only by these routes and both 404
unless SPEECH_POC_ENABLED is true. The files live in app/poc, not app/static,
because /static is public. Delete after the decision.
"""

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from core.settings import load_settings

router = APIRouter()

_POC_DIR = Path(__file__).resolve().parent.parent / "poc"
_HEADERS = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"}


def _serve(filename: str, media_type: str) -> FileResponse:
    if not load_settings().speech_poc_enabled:
        raise HTTPException(status_code=404)
    return FileResponse(_POC_DIR / filename, media_type=media_type, headers=_HEADERS)


@router.get("/poc/speech", include_in_schema=False)
async def speech_poc() -> FileResponse:
    return _serve("speech_poc.html", "text/html")


@router.get("/poc/speech.js", include_in_schema=False)
async def speech_poc_js() -> FileResponse:
    return _serve("speech_poc.js", "text/javascript")
