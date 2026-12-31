"""HTTP API and the two server-rendered pages.

The API is the product: the UI is a thin client over it, and every number the
UI shows comes from one of these endpoints.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from collections import defaultdict, deque
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import preview, service
from .db import Database, get_db
from .ingest import IngestError, parse_all
from .sample import build_dataset

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"
STATIC = PUBLIC / "static"

app = FastAPI(
    title="Mizan reconciliation API",
    version="1.0.0",
    description="Three-way reconciliation of a bank statement, a sales ledger and a payments export.",
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
)

app.mount("/static", StaticFiles(directory=STATIC, check_dir=False), name="static")

_bootstrapped = False


def _bootstrap() -> None:
    global _bootstrapped
    if _bootstrapped:
        return
    db = get_db()
    try:
        service.ensure_sample_run(db)
    except Exception:  # a cold database should never break the read path
        pass
    _bootstrapped = True


# -- middleware --------------------------------------------------------
_WINDOW: dict[str, deque[float]] = defaultdict(deque)


def _rate_limited(bucket: str, limit: int, window_seconds: int) -> bool:
    now = time.time()
    hits = _WINDOW[bucket]
    while hits and now - hits[0] > window_seconds:
        hits.popleft()
    if len(hits) >= limit:
        return True
    hits.append(now)
    return False


@app.middleware("http")
async def platform_middleware(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or f"req-{uuid.uuid4().hex[:12]}"
    request.state.request_id = request_id
    is_write = request.method in {"POST", "PUT", "PATCH", "DELETE"}
    client = request.client.host if request.client else "unknown"
    limit, window = (60, 3600) if is_write else (300, 60)
    if _rate_limited(f"{client}:{'w' if is_write else 'r'}", limit, window):
        return JSONResponse(
            {"error": {"code": "rate_limited",
                       "message": f"Too many {'write' if is_write else 'read'} requests; try again shortly.",
                       "request_id": request_id}},
            status_code=429, headers={"Retry-After": str(window)},
        )
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception as exc:  # never leak a stack trace to a client
        response = JSONResponse(
            {"error": {"code": "internal_error", "message": "Something went wrong on our side.",
                       "request_id": request_id}},
            status_code=500,
        )
        response.headers["x-error"] = type(exc).__name__
    response.headers["x-request-id"] = request_id
    response.headers["x-response-time-ms"] = f"{(time.perf_counter() - started) * 1000:.1f}"
    response.headers["x-content-type-options"] = "nosniff"
    response.headers["referrer-policy"] = "strict-origin-when-cross-origin"
    response.headers["x-frame-options"] = "DENY"
    response.headers["permissions-policy"] = "geolocation=(), microphone=(), camera=()"
    # One JSON line per request: the request id ties it to the response header,
    # and the status and duration make the log usable as an access log.
    print(json.dumps({
        "level": "error" if response.status_code >= 500 else "info",
        "event": "request",
        "request_id": request_id,
        "method": request.method,
        "path": request.url.path,
        "status": response.status_code,
        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        "client": client,
    }, separators=(",", ":")), flush=True)
    response.headers["content-security-policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'"
    )
    return response


def _request_id(request: Request) -> str | None:
    """The id the response carries, so an error body and a log line can be tied together."""
    return getattr(request.state, "request_id", None) or request.headers.get("x-request-id")


@app.exception_handler(IngestError)
async def ingest_error_handler(request: Request, exc: IngestError):
    return JSONResponse(
        {"error": {"code": "invalid_file", "message": exc.message, "details": exc.errors,
                   "request_id": _request_id(request)}},
        status_code=422,
    )


@app.exception_handler(HTTPException)
async def http_error_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        {"error": {"code": exc.status_code, "message": exc.detail,
                   "request_id": _request_id(request)}},
        status_code=exc.status_code,
    )


def _require_write_key(provided: str | None) -> None:
    expected = os.environ.get("RECON_WRITE_KEY", "").strip()
    if expected and provided != expected:
        raise HTTPException(status_code=401, detail="A valid X-API-Key header is required to change data.")


def _db_for(run_id: str) -> Database:
    """Reads for the preview id go to the throwaway preview database."""
    return preview.preview_db() if run_id == preview.PREVIEW_RUN_ID else get_db()


def _run_or_404(run_id: str) -> dict:
    run = service.get_run(_db_for(run_id), run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found.")
    return run


# -- pages -------------------------------------------------------------
def _page(name: str) -> HTMLResponse:
    return HTMLResponse((PUBLIC / name).read_text(encoding="utf-8"))


@app.get("/dashboard", response_class=HTMLResponse, include_in_schema=False)
def dashboard():
    """The dashboard built from the star export: one self-contained file, no CDN."""
    return (Path(__file__).resolve().parent.parent / "dashboard" / "dashboard.html").read_text(encoding="utf-8")


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index() -> HTMLResponse:
    """Local convenience: in production the static file in public/ is served first."""
    _bootstrap()
    return _page("index.html")


@app.get("/case-study", response_class=HTMLResponse, include_in_schema=False)
def case_study() -> HTMLResponse:
    _bootstrap()
    return _page("case-study.html")


@app.get("/metrics.json", include_in_schema=False)
def metrics_file() -> Response:
    path = ROOT / "metrics.json"
    if not path.exists():
        return JSONResponse({"available": False}, status_code=404)
    return Response(path.read_text(encoding="utf-8"), media_type="application/json")


# -- API ---------------------------------------------------------------
def _writes_locked() -> bool:
    """True when a write key is configured, so the API refuses anonymous writes."""
    return bool(os.environ.get("RECON_WRITE_KEY", "").strip())


@app.get("/api/health")
def health() -> Response:
    """Liveness plus a real database check, so an uptime probe means something."""
    checks = {"database": "ok"}
    code = 200
    try:
        get_db().query_one("SELECT 1 AS ok")
    except Exception:
        checks["database"] = "error"
        code = 503
    body = {"status": "ok" if code == 200 else "error",
            "time": date.today().isoformat(),
            "writes_locked": _writes_locked(),
            "checks": checks}
    return JSONResponse(body, status_code=code)


@app.get("/status.json", include_in_schema=False)
def status_file() -> dict:
    """The shape the portfolio site reads: tests, coverage, load, ci run."""
    path = ROOT / "metrics.json"
    if not path.exists():
        return {"available": False}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {
        "available": True,
        "generated_at": data.get("generated_at"),
        "ci": {"runId": data.get("ci", {}).get("run_id"),
               "commit": data.get("ci", {}).get("commit"),
               "url": data.get("ci", {}).get("url")},
        "tests": {"total": data.get("tests", {}).get("total"),
                  "passed": data.get("tests", {}).get("passed")},
        "coverage": {"lines": data.get("coverage", {}).get("percent")},
        "load": data.get("load", {}),
        "reconciliation": data.get("reconciliation", {}),
        "performance": data.get("performance", {}),
        "writes_locked": _writes_locked(),
    }


@app.get("/api/metrics")
def metrics() -> dict:
    """Numbers produced by CI, never typed by hand."""
    path = ROOT / "metrics.json"
    if not path.exists():
        return {"available": False}
    return json.loads(path.read_text(encoding="utf-8"))


@app.get("/api/runs")
def list_runs(limit: int = Query(20, ge=1, le=50)) -> dict:
    _bootstrap()
    runs = service.list_runs(get_db(), limit)
    return {"count": len(runs), "runs": runs}


@app.post("/api/runs", status_code=201)
def create_sample_run(request: Request, label: str | None = None,
                      x_api_key: str | None = Header(default=None)) -> dict:
    _require_write_key(x_api_key)
    dataset = build_dataset()
    label = (label or "Sample re-run").strip()[:120]
    run_id = service.create_run(get_db(), dataset.invoices, dataset.payments, dataset.bank,
                                label=label, source="sample", statement_end=dataset.statement_end)
    return service.get_run(get_db(), run_id)


@app.post("/api/runs/preview", status_code=201)
def create_preview_run() -> dict:
    """Reconcile the seeded sample in a throwaway database.

    The public demo stays interactive without an open write path: this endpoint
    writes nothing to the shared database, and a decision recorded on a preview
    run lasts only as long as that preview.
    """
    db = preview.reset_preview()
    return service.get_run(db, preview.PREVIEW_RUN_ID)


@app.post("/api/runs/upload", status_code=201)
async def create_uploaded_run(
    bank: UploadFile = File(...),
    ledger: UploadFile = File(...),
    payments: UploadFile = File(...),
    label: str = Form("Uploaded period"),
    x_api_key: str | None = Header(default=None),
) -> dict:
    _require_write_key(x_api_key)
    invoices, payment_rows, bank_rows, statement_end = parse_all(
        await bank.read(), await ledger.read(), await payments.read())
    run_id = service.create_run(get_db(), invoices, payment_rows, bank_rows,
                                label=label.strip()[:120] or "Uploaded period",
                                source="upload", statement_end=statement_end)
    return service.get_run(get_db(), run_id)


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict:
    return _run_or_404(run_id)


@app.get("/api/runs/{run_id}/discrepancies")
def list_discrepancies(run_id: str, type: str | None = None, severity: str | None = None,
                       status: str | None = None, q: str | None = None,
                       limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)) -> dict:
    _run_or_404(run_id)
    return service.list_discrepancies(_db_for(run_id), run_id, type_=type, severity=severity,
                                      status=status, query=q, limit=limit, offset=offset)


@app.get("/api/runs/{run_id}/discrepancies/{disc_id}")
def get_discrepancy(run_id: str, disc_id: str) -> dict:
    _run_or_404(run_id)
    detail = service.get_discrepancy(_db_for(run_id), run_id, disc_id)
    if not detail:
        raise HTTPException(status_code=404, detail=f"Discrepancy {disc_id} not found in this run.")
    return detail


class Resolution(BaseModel):
    status: Literal["open", "resolved", "accepted"]
    note: str = Field(default="", max_length=500)


@app.post("/api/runs/{run_id}/discrepancies/{disc_id}/resolve")
def resolve(run_id: str, disc_id: str, body: Resolution,
            x_api_key: str | None = Header(default=None)) -> dict:
    _require_write_key(x_api_key)
    _run_or_404(run_id)
    updated = service.resolve_discrepancy(_db_for(run_id), run_id, disc_id, body.status, body.note)
    if not updated:
        raise HTTPException(status_code=404, detail=f"Discrepancy {disc_id} not found in this run.")
    return updated


@app.get("/api/runs/{run_id}/matches")
def list_matches(run_id: str, limit: int = Query(100, ge=1, le=500)) -> dict:
    _run_or_404(run_id)
    rows = service.list_matches(_db_for(run_id), run_id, limit)
    return {"count": len(rows), "matches": rows}


@app.get("/api/runs/{run_id}/sources/{kind}")
def list_sources(run_id: str, kind: str, limit: int = Query(100, ge=1, le=500)) -> dict:
    _run_or_404(run_id)
    try:
        rows = service.list_source_rows(_db_for(run_id), run_id, kind, limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"kind": kind, "count": len(rows), "rows": rows}


@app.get("/api/runs/{run_id}/export.csv", response_class=PlainTextResponse)
def export_csv(run_id: str) -> PlainTextResponse:
    _run_or_404(run_id)
    body = service.export_csv(_db_for(run_id), run_id)
    return PlainTextResponse(body, media_type="text/csv",
                             headers={"content-disposition": f'attachment; filename="{run_id}-discrepancies.csv"'})
