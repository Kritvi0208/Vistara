import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import PRODUCT_NAME, PRODUCT_TAGLINE, get_settings
from app.database import Base, SessionLocal, engine, run_additive_migrations
from app.routes import ai as ai_routes
from app.routes import analytics as analytics_routes
from app.routes import workspace as workspace_routes
from app.services.ingestion import ensure_source_data_ingested, seed_mutable_workspace

STATIC_DIR = Path(__file__).resolve().parent / "static"
log = logging.getLogger("vistara")

_INIT_LOCK = threading.Lock()
_DB_READY = False


def ensure_initialized() -> None:
    global _DB_READY
    if _DB_READY:
        return
    with _INIT_LOCK:
        if _DB_READY:
            return
        Base.metadata.create_all(bind=engine)
        run_additive_migrations()
        db = SessionLocal()
        try:
            ensure_source_data_ingested(db)
            seed_mutable_workspace(db, reset=False)
        finally:
            db.close()
        _DB_READY = True


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_initialized()
    yield


app = FastAPI(
    title=f"{PRODUCT_NAME} — {PRODUCT_TAGLINE}",
    description="Vistara Command Center for CampusFest 2025: analytics, campaigns, growth simulator, execution and the Vistara AI Analyst.",
    version="2.0.0",
    lifespan=lifespan,
)

_settings = get_settings()
if _settings.cors_origin_list:
    # The bundled UI is same-origin; CORS is only opened for explicitly configured origins.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Content-Type"],
    )


@app.middleware("http")
async def security_headers(request: Request, call_next):
    ensure_initialized()
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.exception_handler(ValueError)
async def value_error_handler(request: Request, exc: ValueError):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    log.exception("Unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal error — the request was not applied. See server logs."})


app.include_router(analytics_routes.router)
app.include_router(workspace_routes.router)
app.include_router(ai_routes.router)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/health")
def health():
    s = get_settings()
    return {
        "status": "ok",
        "service": PRODUCT_NAME,
        "tagline": PRODUCT_TAGLINE,
        "city": s.city,
        "ai_configured": s.ai_configured,
    }


@app.get("/")
def serve_index():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return {"message": f"{PRODUCT_NAME} API is running."}
