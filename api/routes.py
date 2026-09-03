"""
API route definitions for the Token Compression & Caching Gateway.

Provides two interfaces to the same cache → compress → LLM pipeline:
  • POST /api/v1/generate          — custom gateway format
  • POST /v1/chat/completions      — OpenAI-compatible format
  • GET  /v1/analytics/summary     — dashboard analytics
"""

from __future__ import annotations

import asyncio
import logging
import traceback

from fastapi import APIRouter, Header
from fastapi.responses import JSONResponse, StreamingResponse
import json
from pydantic import BaseModel, Field
from typing import Optional

from services.cache import SemanticCache
from services.compressor import Compressor
from db.database import log_usage, get_summary
from api.schemas import (
    ChatCompletionRequest,
    ChatCompletionResponse,
    Choice,
    ChoiceMessage,
    GatewayTelemetry,
    Usage,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["generation"])

# ---------------------------------------------------------------------------
# Lazy LiteLLM loader — defers the ~107 MB import to first use so that
# Render boot stays well under the 512 MB OOM threshold.
# ---------------------------------------------------------------------------
_litellm_module = None

def _get_litellm():
    global _litellm_module
    if _litellm_module is None:
        import litellm
        _litellm_module = litellm
    return _litellm_module

# ---------------------------------------------------------------------------
# Singleton service instances (lazy — heavy init happens on first request)
# ---------------------------------------------------------------------------
_cache = SemanticCache()
_compressor = Compressor()

# Max time (seconds) to wait for compression before timing out.
# First request may take longer due to model loading from disk cache.
_COMPRESS_TIMEOUT = 60

# Default compression ratio when the caller doesn't specify one.
_DEFAULT_COMPRESSION = 0.7


# ---------------------------------------------------------------------------
# Request / Response schemas  (custom gateway format)
# ---------------------------------------------------------------------------

class GenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=1, description="The raw user prompt.")
    target_compression: float = Field(
        default=0.7,
        ge=0.05,
        le=1.0,
        description="Target compression ratio (0.05–1.0). Lower = more aggressive.",
    )


class GenerateResponse(BaseModel):
    original_prompt: str
    compressed_prompt: str
    simulated_response: str
    original_tokens: int
    compressed_tokens: int
    dollars_saved_estimate: float
    cache_hit: bool
    compression_note: Optional[str] = None


class ErrorResponse(BaseModel):
    error: str
    detail: str
    stage: str


# ---------------------------------------------------------------------------
# Mock LLM call — swap for real client later
# ---------------------------------------------------------------------------

async def _mock_llm_call(compressed_prompt: str) -> str:
    """
    Placeholder that simulates an LLM API response.
    Replace this with a real httpx call once API keys are configured.
    """
    return (
        f"[SIMULATED RESPONSE] — This is a mock reply to the compressed prompt. "
        f"The gateway successfully compressed your input and would forward it to "
        f"the LLM provider. Compressed prompt length: {len(compressed_prompt)} chars."
    )


# ===================================================================
#  SHARED PIPELINE — used by both the custom and OpenAI endpoints
# ===================================================================

async def _run_pipeline(
    prompt: str,
    target_compression: float = _DEFAULT_COMPRESSION,
    skip_llm_call: bool = False,
) -> dict | JSONResponse:
    """
    Execute the full cache → compress → mock-LLM → cache-save pipeline.

    Returns a *dict* with all telemetry on success, or a ``JSONResponse``
    error on failure (caller can check with ``isinstance``).
    """

    cache_hit = False

    # ---- 1. Cache look-up -------------------------------------------------
    try:
        hit = await _cache.check_cache(prompt)
        if hit:
            logger.info("Cache HIT (distance=%.4f)", hit["distance"])
            original_tokens = len(prompt.split())
            # Cache hit = zero tokens sent to the LLM provider
            dollars_saved = round(
                original_tokens / 1000 * 0.003, 6  # full cost saved
            )
            return {
                "original_prompt": prompt,
                "compressed_prompt": prompt,
                "response_text": hit["response"],
                "original_tokens": original_tokens,
                "compressed_tokens": 0,
                "dollars_saved_estimate": dollars_saved,
                "cache_hit": True,
                "compression_note": "Served from semantic cache — zero tokens sent to LLM.",
            }
        logger.info("Cache MISS — proceeding to compression.")
    except Exception as exc:
        logger.warning("Cache check failed (non-fatal): %s", exc)

    # ---- 2. Compress ------------------------------------------------------
    try:
        comp = await asyncio.wait_for(
            _compressor.compress(prompt, target_compression),
            timeout=_COMPRESS_TIMEOUT,
        )
    except asyncio.TimeoutError:
        logger.error("Compression timed out after %ds", _COMPRESS_TIMEOUT)
        return JSONResponse(
            status_code=504,
            content={
                "error": "CompressionTimeout",
                "detail": (
                    f"Compression took longer than {_COMPRESS_TIMEOUT}s. "
                    f"The LLMLingua model may still be downloading. "
                    f"Please retry in a few minutes."
                ),
                "stage": "llmlingua_compress",
            },
        )
    except Exception as exc:
        logger.error("Compression failed:\n%s", traceback.format_exc())
        return JSONResponse(
            status_code=500,
            content={
                "error": "CompressionError",
                "detail": str(exc),
                "stage": "llmlingua_compress",
            },
        )

    compressed_prompt: str = comp["compressed_prompt"]
    
    if skip_llm_call:
        return {
            "original_prompt": prompt,
            "compressed_prompt": compressed_prompt,
            "response_text": None,
            "original_tokens": comp["original_tokens"],
            "compressed_tokens": comp["compressed_tokens"],
            "dollars_saved_estimate": comp["dollars_saved_estimate"],
            "cache_hit": False,
            "compression_note": comp.get("compression_note"),
        }

    # ---- 3. Mock LLM call -------------------------------------------------
    try:
        response_text = await _mock_llm_call(compressed_prompt)
    except Exception as exc:
        logger.error("LLM call failed: %s", exc)
        return JSONResponse(
            status_code=500,
            content={
                "error": "LLMCallError",
                "detail": str(exc),
                "stage": "llm_call",
            },
        )

    # ---- 4. Persist to cache ----------------------------------------------
    try:
        _cache.save_to_cache(prompt, response_text)
    except Exception as exc:
        logger.warning("Cache save failed (non-fatal): %s", exc)

    # ---- 5. Return result dict --------------------------------------------
    return {
        "original_prompt": prompt,
        "compressed_prompt": compressed_prompt,
        "response_text": response_text,
        "original_tokens": comp["original_tokens"],
        "compressed_tokens": comp["compressed_tokens"],
        "dollars_saved_estimate": comp["dollars_saved_estimate"],
        "cache_hit": False,
        "compression_note": comp.get("compression_note"),
    }


# ===================================================================
#  POST /api/v1/generate   — custom gateway format
# ===================================================================

@router.post(
    "/generate",
    response_model=GenerateResponse,
    responses={
        500: {"model": ErrorResponse, "description": "Internal processing error"},
    },
)
async def generate(body: GenerateRequest):
    """
    Custom gateway endpoint.

    1. Check semantic cache → return immediately on hit.
    2. Compress the prompt via LLMLingua.
    3. Call the (mock) LLM API.
    4. Cache the result.
    5. Return full telemetry to the caller.
    """
    result = await _run_pipeline(body.prompt, body.target_compression)

    # Pipeline returned an error response
    if isinstance(result, JSONResponse):
        return result

    return GenerateResponse(
        original_prompt=result["original_prompt"],
        compressed_prompt=result["compressed_prompt"],
        simulated_response=result["response_text"],
        original_tokens=result["original_tokens"],
        compressed_tokens=result["compressed_tokens"],
        dollars_saved_estimate=result["dollars_saved_estimate"],
        cache_hit=result["cache_hit"],
        compression_note=result["compression_note"],
    )


# ===================================================================
#  POST /v1/chat/completions   — OpenAI-compatible format
# ===================================================================

@router.post(
    "/chat/completions",
    response_model=ChatCompletionResponse,
    tags=["openai-compat"],
    responses={
        500: {"model": ErrorResponse, "description": "Internal processing error"},
    },
)
async def chat_completions(
    body: ChatCompletionRequest,
    x_compress_prompt: Optional[str] = Header(
        default=None,
        description=(
            "Toggle compression on/off. "
            "'true' (default) = run through LLMLingua + cache. "
            "'false' = bypass compression and caching entirely."
        ),
    ),
    x_compress_ratio: Optional[float] = Header(
        default=None,
        description=(
            "Override the compression ratio (0.05–1.0). "
            "Falls back to 0.7 if omitted."
        ),
    ),
):
    """
    OpenAI-compatible chat completions endpoint.

    Extracts the last user message, optionally compresses it via
    LLMLingua, and returns a standard OpenAI response with an
    extra ``gateway_telemetry`` key for the React dashboard.

    **Headers (optional):**

    - ``x-compress-prompt``: ``"true"`` (default) or ``"false"``.
      When ``"false"``, compression and caching are bypassed.
    - ``x-compress-ratio``: float override for the compression
      ratio slider (e.g. ``0.3``). Ignored when compression is off.
    """

    # ---- Extract the last user message ------------------------------------
    user_messages = [m for m in body.messages if m.role == "user"]
    if not user_messages:
        return JSONResponse(
            status_code=400,
            content={
                "error": {
                    "message": "No user message found in the messages array.",
                    "type": "invalid_request_error",
                    "param": "messages",
                    "code": None,
                }
            },
        )

    prompt = user_messages[-1].content
    original_tokens = len(prompt.split())

    # ---- Decide whether compression is enabled ----------------------------
    compress_enabled = (x_compress_prompt or "true").strip().lower() != "false"

    if compress_enabled:
        # Resolve the compression ratio: header > body > default
        target_compression = (
            x_compress_ratio
            if x_compress_ratio is not None
            else (body.target_compression or _DEFAULT_COMPRESSION)
        )
        # Clamp to valid range
        target_compression = max(0.05, min(1.0, target_compression))

        # ---- Run the full pipeline (skip mock LLM) -------------------------
        result = await _run_pipeline(prompt, target_compression, skip_llm_call=True)

        if isinstance(result, JSONResponse):
            return result

        compressed_prompt = result["compressed_prompt"]
        response_text = result["response_text"]
        compressed_tokens = result["compressed_tokens"]
        dollars_saved = result["dollars_saved_estimate"]
        cache_hit = result["cache_hit"]
        compression_note = result["compression_note"]
    else:
        # ---- Bypass: no compression, no caching ---------------------------
        logger.info("Compression BYPASSED via x-compress-prompt: false")
        compressed_prompt = prompt
        response_text = None
        compressed_tokens = original_tokens
        dollars_saved = 0.0
        cache_hit = False
        compression_note = "Compression bypassed (x-compress-prompt: false)."

    # Clamp ratio to [0.0, 1.0] — ensures frontend never shows negative savings
    compression_ratio = (
        min(1.0, max(0.0, round(compressed_tokens / original_tokens, 3)))
        if original_tokens > 0
        else 1.0
    )

    # Simulate premium enterprise agent pricing ($10.00 per 1M input tokens)
    tokens_saved = original_tokens - compressed_tokens
    dollars_saved = round(tokens_saved * (10.0 / 1_000_000), 6)

    # ---- Log to SQLite for analytics -------------------------------------
    try:
        log_usage(
            original_tokens=original_tokens,
            compressed_tokens=compressed_tokens,
            dollars_saved=dollars_saved,
            cache_hit=cache_hit,
            compression_ratio=compression_ratio,
            compressed=compress_enabled,
        )
    except Exception as exc:
        logger.warning("Usage logging failed (non-fatal): %s", exc)

    # Telemetry dict
    gateway_telemetry = {
        "original_tokens": original_tokens,
        "compressed_tokens": compressed_tokens,
        "compression_ratio": compression_ratio,
        "dollars_saved_estimate": dollars_saved,
        "cache_hit": cache_hit,
        "compression_note": compression_note,
    }

    if body.stream:
        headers = {
            "x-gateway-original-tokens": str(original_tokens),
            "x-gateway-compressed-tokens": str(compressed_tokens),
            "x-gateway-compression-ratio": str(compression_ratio),
            "x-gateway-dollars-saved": str(dollars_saved),
            "x-gateway-cache-hit": str(cache_hit).lower(),
            "x-gateway-compression-note": str(compression_note).encode('ascii', 'ignore').decode('ascii'),
        }

        async def stream_generator():
            if cache_hit:
                # Simulate streamed response from cache
                chunk_size = 5
                for i in range(0, len(response_text), chunk_size):
                    chunk = response_text[i:i+chunk_size]
                    yield f'data: {json.dumps({"id": "chatcmpl-cached", "choices": [{"delta": {"content": chunk}}]})}\n\n'
                    await asyncio.sleep(0.02)
                yield "data: [DONE]\n\n"
            else:
                target_model = body.model if (body.model and body.model != "gateway-llmlingua") else "gemini/gemini-3.6-flash"
                messages = [m.model_dump() if hasattr(m, "model_dump") else dict(m) for m in body.messages]
                messages[-1]["content"] = compressed_prompt

                accumulated_response = []
                try:
                    response = await _get_litellm().acompletion(model=target_model, messages=messages, stream=True)
                    async for chunk in response:
                        chunk_dict = chunk.model_dump() if hasattr(chunk, "model_dump") else dict(chunk)
                        content = chunk_dict.get("choices", [{}])[0].get("delta", {}).get("content", "")
                        if content:
                            accumulated_response.append(content)
                        yield f'data: {json.dumps(chunk_dict)}\n\n'
                    
                    if compress_enabled:
                        try:
                            await _cache.save_to_cache(prompt, "".join(accumulated_response))
                        except Exception as exc:
                            logger.warning("Cache save failed (non-fatal): %s", exc)

                except Exception as exc:
                    logger.error("LiteLLM stream failed: %s", traceback.format_exc())
                    yield f'data: {json.dumps({"error": str(exc)})}\n\n'
                
                yield "data: [DONE]\n\n"

        return StreamingResponse(stream_generator(), media_type="text/event-stream", headers=headers)

    else:
        # ---- Call LiteLLM if no cache hit (Non-Streamed) -------------------------------------
        if not cache_hit:
            target_model = body.model if (body.model and body.model != "gateway-llmlingua") else "gemini/gemini-3.6-flash"
            
            # Replace the last message content with our compressed text (or original text if bypassed)
            messages = [m.model_dump() if hasattr(m, "model_dump") else dict(m) for m in body.messages]
            messages[-1]["content"] = compressed_prompt

            try:
                # Call the real LLM (we run it in a threadpool so we don't block asyncio)
                loop = asyncio.get_running_loop()
                real_response = await loop.run_in_executor(
                    None, 
                    lambda: _get_litellm().completion(model=target_model, messages=messages)
                )
                response_dict = real_response.model_dump()
                response_text = response_dict["choices"][0]["message"]["content"]
                
                # Save the real LLM response to cache
                if compress_enabled:
                    try:
                        await _cache.save_to_cache(prompt, response_text)
                    except Exception as exc:
                        logger.warning("Cache save failed (non-fatal): %s", exc)
                        
            except Exception as exc:
                logger.error("LiteLLM call failed: %s", traceback.format_exc())
                return JSONResponse(
                    status_code=500,
                    content={
                        "error": "LLMCallError",
                        "detail": str(exc),
                        "stage": "litellm_call",
                    },
                )
        else:
            # If cache hit, fake a LiteLLM response structure
            completion_tokens = len(response_text.split())
            response_dict = {
                "id": "chatcmpl-cached",
                "object": "chat.completion",
                "created": 0,
                "model": "cached",
                "choices": [{
                    "index": 0,
                    "message": {"role": "assistant", "content": response_text},
                    "finish_reason": "stop"
                }],
                "usage": {
                    "prompt_tokens": original_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": original_tokens + completion_tokens
                }
            }

        response_dict["gateway_telemetry"] = gateway_telemetry
        return response_dict


# ===================================================================
#  GET /v1/analytics/summary   — dashboard analytics
# ===================================================================

@router.get("/analytics/summary", tags=["analytics"])
async def analytics_summary():
    """
    Aggregated usage analytics for the React dashboard.

    Returns total requests, token counts, dollar savings,
    cache hit rate, and the 10 most recent log entries.
    """
    try:
        return get_summary()
    except Exception as exc:
        logger.error("Analytics query failed: %s", exc)
        return JSONResponse(
            status_code=500,
            content={
                "error": "AnalyticsError",
                "detail": str(exc),
                "stage": "analytics_query",
            },
        )
