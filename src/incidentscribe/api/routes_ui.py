"""The dashboard page.

The template (`templates/index.html`) talks to the JSON routes itself, so this
route only has to hand the file over. Keeping the mount here
means the template can be reworked without touching any Python.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from incidentscribe.config import PROJECT_ROOT

router = APIRouter(tags=["ui"])
templates = Jinja2Templates(directory=PROJECT_ROOT / "src" / "incidentscribe" / "templates")


@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request=request, name="index.html")
