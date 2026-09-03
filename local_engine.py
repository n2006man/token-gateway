"""
Local Compute Node (Heavy Engine) — runs locally on your laptop / hardware with ample RAM & GPU.
Handles resource-intensive tasks: LLMLingua-2 prompt compression and Qdrant semantic vector caching.

Exposed via Ngrok tunnel or localhost:8001 and called by the lightweight Cloud Gateway on Render.
"""

# ---------------------------------------------------------------------------
# Standard Library
# ---------------------------------------------------------------------------
import logging
from contextlib import asynccontextmanager
from typing import Optional

# ---------------------------------------------------------------------------
# Third-Party
# ---------------------------------------------------------------------------
import uvicorn
from fastapi import FastAPI, APIRouter, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Local Services
# ---------------------------------------------------------------------------
from services.compressor import Compressor, _get_compressor
from services.cache import SemanticCache

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("LocalEngine")


# ---------------------------------------------------------------------------
# Lifespan: Pre-warm ML models on startup to eliminate cold-start latency
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    FastAPI lifespan context manager.
    On startup: eagerly loads the LLMLingua-2 model into VRAM/RAM so the
    first real request is served immediately with zero cold-start delay.
    On shutdown: logs graceful termination.
    """
    logger.info("[STARTUP] Kinetic Gateway Local Compute Node starting...")
    logger.info("[STARTUP] Pre-warming LLMLingua-2 model — loading into VRAM/RAM now...")

    # Eagerly call the lazy singleton to force model load at boot time
    compressor_instance = _get_compressor()
    if compressor_instance is not None:
        logger.info("[STARTUP] LLMLingua-2 Model pre-warmed and loaded into VRAM.")
    else:
        logger.warning("[STARTUP] LLMLingua-2 Model failed to load — will use fallback extractive compressor.")

    logger.info("[STARTUP] Qdrant SemanticCache wrapper initialized.")
    logger.info("[STARTUP] Local Compute Node ready to serve requests on port 8001.")
    yield
    logger.info("[SHUTDOWN] Local Compute Node shutting down gracefully.")


# ---------------------------------------------------------------------------
# App & Router
# ---------------------------------------------------------------------------
router = APIRouter()

app = FastAPI(
    title="Kinetic Gateway – Local Compute Node",
    description="Edge processing unit handling PyTorch LLMLingua-2 compression and FastEmbed Qdrant vector caching.",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*", "ngrok-skip-browser-warning"],
    expose_headers=["*"],
)

# ---------------------------------------------------------------------------
# Service instances (lightweight wrapper objects – actual heavy model is
# loaded via _get_compressor() called during lifespan pre-warm above)
# ---------------------------------------------------------------------------
_compressor = Compressor()
_cache = SemanticCache()


# ---------------------------------------------------------------------------
# Pydantic schemas
# CRITICAL: Do NOT modify field names — Cloud Gateway serializes against these exact keys.
# ---------------------------------------------------------------------------
class CompressRequest(BaseModel):
    prompt: str = Field(..., description="Original raw prompt text to compress")
    target_compression: float = Field(default=0.7, description="Target compression ratio (0.05 to 1.0)")
    min_compression_threshold: int = Field(default=500, description="Minimum tokens required to trigger compression")


class CacheRequest(BaseModel):
    action: str = Field(..., description="Either 'check' to look up a prompt or 'save' to store a completed response")
    prompt: str = Field(..., description="Prompt string used as the vector index key")
    response_text: Optional[str] = Field(default=None, description="Assistant generated reply (required when action='save')")
    strictness: float = Field(default=0.92, description="Score threshold for cache hits")


# ---------------------------------------------------------------------------
# Endpoints
# CRITICAL: Do NOT change endpoint URLs — Cloud Gateway httpx calls target these exact paths.
# ---------------------------------------------------------------------------
@router.get("/health", tags=["system"])
async def health_check():
    """
    Liveness probe for the Local Compute Node.
    Returns basic online status plus model availability.
    """
    return {
        "status": "online",
        "node": "Local Compute Node (LLMLingua-2 & Qdrant Engine)",
        "memory_limit": "Unconstrained (Local Machine Hardware)",
        "model_loaded": _get_compressor() is not None,
    }


@router.post("/compute/compress", tags=["compute"])
async def compute_compress(req: CompressRequest):
    """
    Runs high-accuracy LLMLingua-2 token compression on the incoming prompt.

    Applies the dynamic ``min_compression_threshold`` bypass — if the prompt is
    shorter than the threshold (in words/tokens), it is returned unmodified so
    short, precise texts like medical disclaimers are never degraded.

    Returns compressed text, precise token counts, and financial savings calculations.
    Response structure is identical to what the Cloud Gateway expects.
    """
    try:
        logger.info(
            "[COMPRESS] Processing prompt (%d chars) at target ratio %.2f (bypass threshold: %d tokens)...",
            len(req.prompt),
            req.target_compression,
            req.min_compression_threshold,
        )
        result = await _compressor.compress(req.prompt, req.target_compression, req.min_compression_threshold)

        return {
            "original_prompt": req.prompt,
            "compressed_prompt": result.get("compressed_prompt", req.prompt),
            "original_tokens": result.get("original_tokens", 0),
            "compressed_tokens": result.get("compressed_tokens", 0),
            "dollars_saved_estimate": result.get("dollars_saved_estimate", 0.0),
            "compression_note": result.get("compression_note", "Processed on Local Compute Node."),
        }
    except Exception as exc:
        logger.error("[COMPRESS ERROR] Failed to compress prompt: %s", exc, exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))


@router.post("/compute/cache", tags=["compute"])
async def compute_cache(req: CacheRequest):
    """
    Handles both semantic vector similarity searches ('check') and embedding insertions ('save')
    against the local/cloud Qdrant vector store.

    - action='check': Performs a cosine-similarity lookup against stored embeddings.
      Returns a cache hit if the top result's score meets the dynamic ``strictness`` threshold.
    - action='save':  Embeds and persists a new prompt/response pair into the Qdrant collection.

    Response structure is identical to what the Cloud Gateway expects.
    """
    try:
        if req.action == "check":
            logger.info("[CACHE CHECK] Querying Qdrant for prompt (strictness=%.2f): %s...", req.strictness, req.prompt[:50])
            hit = await _cache.check_cache(req.prompt, strictness=req.strictness)
            if hit is not None and hit.get("response"):
                logger.info("[CACHE HIT] Found semantically similar prompt in vector database!")
                return {
                    "cache_hit": True,
                    "response_text": hit["response"],
                    "distance": hit.get("distance", 0.0),
                }
            logger.info("[CACHE MISS] No matching semantic vectors found above strictness threshold.")
            return {"cache_hit": False, "response_text": None}

        elif req.action == "save":
            if not req.response_text:
                return {"status": "ignored", "reason": "No response_text provided for saving."}
            logger.info(
                "[CACHE SAVE] Storing prompt/response embeddings into Qdrant (%d chars)...",
                len(req.response_text),
            )
            await _cache.save_to_cache(req.prompt, req.response_text)
            return {"status": "saved"}

        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid action. Must be 'check' or 'save'.",
            )

    except HTTPException:
        raise
    except Exception as exc:
        logger.error("[CACHE ERROR] Vector DB operation '%s' failed: %s", req.action, exc, exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))


# ---------------------------------------------------------------------------
# Dev entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    logger.info("Starting Kinetic Gateway Local Compute Node on http://0.0.0.0:8001 ...")
    uvicorn.run("local_engine:app", host="0.0.0.0", port=8001, reload=False)
