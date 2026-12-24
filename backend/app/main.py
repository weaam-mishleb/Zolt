"""Zolt FastAPI application entry point."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

import anyio
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from . import scheduler
from .config import settings
from .db import engine
from .routers import discovery, admin, auth, basket, carts, products, stores

log = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Start the weekly Kaggle-ETL scheduler on boot (registers the cron job;
    # it does not download anything until the trigger fires).
    if settings.scheduler_enabled:
        scheduler.start_scheduler()
    try:
        yield
    finally:
        scheduler.shutdown_scheduler()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Compare supermarket basket prices across Shufersal, Rami Levy and Osher Ad.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_origin_regex=settings.cors_origin_regex,  # e.g. allow Vercel preview URLs
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)



@app.exception_handler(OperationalError)
async def database_unavailable(request: Request, exc: OperationalError):
    """The database cannot be reached: say so, instead of a bare 500.

    An unhandled error is answered outside CORSMiddleware, without CORS headers,
    so the browser reports a network failure. The site took that for a server
    waking up and showed empty placeholders for a minute and a half.

    `code` marks the case where trying again will not help: the hosting plan's
    quota is used up and the database stays closed until it is raised or renewed.
    """
    log.error("database unavailable on %s: %s", request.url.path, exc.orig)
    body = {"detail": "המחירים לא זמינים כרגע. נסו שוב מאוחר יותר."}
    if "usage quota" in str(exc.orig).lower():
        body["code"] = "database_closed"
    return JSONResponse(status_code=503, content=body)


app.include_router(discovery.router)
app.include_router(products.router)
app.include_router(stores.router)
app.include_router(basket.router)
app.include_router(auth.router)
app.include_router(carts.router)
app.include_router(admin.router)


# GET + HEAD: Render's health check (healthCheckPath: /) probes with HEAD,
# which a GET-only route rejects with 405 and the deploy times out.
@app.api_route("/", methods=["GET", "HEAD"], tags=["meta"], summary="Service info")
def root():
    return {"status": "ok", "service": settings.app_name, "version": app.version, "docs": "/docs"}


def _db_ping() -> None:
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))


@app.api_route("/health", methods=["GET", "HEAD"], tags=["meta"],
               summary="Health check (incl. DB connectivity)")
async def health():
    # Hard 5s budget on the DB probe. A hung DB link (e.g. a black-holed
    # Render→Railway connection) must yield a fast 503 — an in-flight request
    # that never completes blocks uvicorn's graceful shutdown ("Waiting for
    # background tasks to complete") and leaves a zombie instance on Render.
    try:
        with anyio.fail_after(5):
            await anyio.to_thread.run_sync(_db_ping, abandon_on_cancel=True)
        return {"status": "ok", "db": "up"}
    except TimeoutError:
        return JSONResponse(status_code=503, content={"status": "degraded", "db": "timeout"})
    except Exception:
        return JSONResponse(status_code=503, content={"status": "degraded", "db": "down"})
