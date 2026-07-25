"""
Token Compression & Semantic Caching Gateway — Application Entry Point.
"""

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import os
from dotenv import load_dotenv

from api.routes import router as api_router

load_dotenv(override=True)

app = FastAPI(
    title="Token Compression & Semantic Caching Gateway",
    version="0.1.0",
    description="Compress LLM prompts via LLMLingua and cache responses with ChromaDB.",
)

@app.on_event("startup")
async def startup_event():
    key = os.getenv("GEMINI_API_KEY", "")
    print(f"Loaded Gemini Key: {key[:15]}...")

# ---------------------------------------------------------------------------
# CORS — fully permissive for local React development
# ---------------------------------------------------------------------------
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*", "ngrok-skip-browser-warning"],
    expose_headers=["*"],
)

# ---------------------------------------------------------------------------
# Mount API routes
#   • /api/v1/generate         — custom gateway format
#   • /v1/chat/completions     — OpenAI-compatible format
# ---------------------------------------------------------------------------
app.include_router(api_router, prefix="/api/v1")
app.include_router(api_router, prefix="/v1")

# Mount frontend-app for static files
app.mount("/static", StaticFiles(directory="frontend-app"), name="static")

@app.get("/", response_class=FileResponse, tags=["frontend"])
async def serve_frontend():
    return "frontend-app/index.html"


@app.get("/health", tags=["meta"])
async def health_check():
    """Simple liveness probe."""
    return {"status": "ok", "service": "token-gateway-backend"}


# ---------------------------------------------------------------------------
# Dev server
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
