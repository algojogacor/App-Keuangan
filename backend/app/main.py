"""
FinTrack FastAPI Application
Production: uvicorn app.main:app --workers 1 --host 0.0.0.0 --port 8000
See ARCHITECTURE.md §10 for the 512MB RAM deployment strategy.
"""
import gc
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from app.config import settings
from app.db.mongodb import get_client, close_connection
from app.routers import sync, rates, ocr


# ─── Rate Limiter ─────────────────────────────────────────────────────────────

limiter = Limiter(key_func=get_remote_address)


# ─── Lifespan ─────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: ping MongoDB to fail fast if connection is broken
    try:
        await get_client().admin.command("ping")
    except Exception as e:
        print(f"⚠️  MongoDB connection failed at startup: {e}")
    yield
    # Shutdown: close MongoDB connections
    await close_connection()


# ─── App ──────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="FinTrack API",
    version="1.0.0",
    docs_url="/api/docs" if settings.DEBUG else None,  # disable Swagger in prod
    redoc_url=None,
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# ─── CORS ─────────────────────────────────────────────────────────────────────

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,  # strict allow-list, no wildcard
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

# ─── Request Size Limit (§10 Rule 6) ─────────────────────────────────────────

@app.middleware("http")
async def limit_request_size(request: Request, call_next):
    content_length = request.headers.get("content-length")
    if content_length and int(content_length) > 500_000:  # 500KB hard limit
        return JSONResponse(
            status_code=413,
            content={"detail": "Request body too large. OCR images must be compressed to ≤200KB."},
        )
    return await call_next(request)

# ─── Routers ──────────────────────────────────────────────────────────────────

API_PREFIX = "/api/v1"

app.include_router(sync.router,  prefix=API_PREFIX)
app.include_router(rates.router, prefix=API_PREFIX)
app.include_router(ocr.router,   prefix=API_PREFIX)


# ─── Health check ─────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {"status": "ok"}
