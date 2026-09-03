"""
Token Compression & Semantic Caching Gateway — Lightweight Cloud Gateway Entry Point.
Designed for low-RAM cloud deployment (e.g. Render Free Tier 512MB limit).
Forwards heavy LLMLingua-2 & Qdrant ML computation to an external edge node (COMPUTE_NODE_URL).
"""

import os
import uvicorn
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from dotenv import load_dotenv

from api.routes import router as api_router
from local_engine import router as compute_router
from db.database import init_db, create_api_key, get_key_analytics

load_dotenv(override=True)


# ---------------------------------------------------------------------------
# Lifespan — replaces deprecated @app.on_event("startup")
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan: initialize DB and log config on startup."""
    print("[STARTUP] Initializing SQLite database schema pre-flight...")
    init_db()

    gemini_key = os.getenv("GEMINI_API_KEY", "")
    compute_node = os.getenv("COMPUTE_NODE_URL", "").strip().rstrip("/")
    print(f"[STARTUP] Loaded Gemini Key: {gemini_key[:15]}...")
    if compute_node:
        print(f"[STARTUP] Hybrid Edge Architecture Active — Forwarding heavy compute to: {compute_node}")
    else:
        print("[STARTUP] COMPUTE_NODE_URL not configured — Running in fail-open mode (direct uncompressed LLM forwarding).")
    print("[STARTUP] Kinetic Gateway Cloud Router v2.0.0 ready.")
    yield
    print("[SHUTDOWN] Kinetic Gateway Cloud Router shutting down.")


app = FastAPI(
    title="Kinetic Gateway — Cloud Gateway Node",
    version="2.0.0",
    description="Lightweight Gateway Server handling React Dashboard UI, SQLite Auth Telemetry, LiteLLM orchestration, and Edge compute routing.",
    lifespan=lifespan,
)

# ---------------------------------------------------------------------------
# CORS — explicitly permissive for external integrations and frontend dev
# ---------------------------------------------------------------------------
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

# ---------------------------------------------------------------------------
# Mount API routes
#   • /api/v1/keys             — proxy key management & generation
#   • /api/v1/analytics        — scoped real-time SQLite analytics
#   • /v1/chat/completions     — OpenAI-compatible proxy format
# ---------------------------------------------------------------------------
app.include_router(api_router, prefix="/api/v1")
app.include_router(api_router, prefix="/v1")
app.include_router(compute_router)

# Mount frontend-app for static files
app.mount("/static", StaticFiles(directory="frontend-app"), name="static")

@app.get("/", response_class=FileResponse, tags=["frontend"])
async def serve_frontend():
    return "frontend-app/index.html"


@app.get("/health", tags=["meta"])
async def health_check():
    """Simple liveness probe returning edge connection status."""
    compute_node = os.getenv("COMPUTE_NODE_URL", "").strip().rstrip("/")
    return {
        "status": "ok", 
        "node_type": "Cloud Gateway (Render Lightweight Server)",
        "edge_compute_configured": bool(compute_node),
        "compute_node_url": compute_node or "None (Fail-Open Mode)"
    }


# ---------------------------------------------------------------------------
# Week 2: Additional alias endpoints for multi-tenancy & telemetry
# ---------------------------------------------------------------------------
@app.post("/auth/generate-key", tags=["auth"])
async def auth_generate_key():
    """Alias endpoint for API key generation (POST /auth/generate-key)."""
    return create_api_key()


@app.get("/telemetry/stats", tags=["telemetry"])
async def telemetry_stats(api_key: Optional[str] = Query(None, description="Filter stats by API key")):
    """Returns ROI stats (total dollars saved, tokens saved, cache hit rate) for dashboard display."""
    return get_key_analytics(api_key=api_key)


# ---------------------------------------------------------------------------
# Dev server
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
