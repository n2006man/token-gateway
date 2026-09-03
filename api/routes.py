"""
API Routes for Cloud Gateway (Render Lightweight Server).
Implements lightweight HTTP orchestration, API key proxy management, persistent SQLite analytics,
and remote async forwarding via httpx to the Local Edge Compute Node (LLMLingua-2 & Qdrant) with fail-open fallback.
"""

import asyncio

_local_cache = None
_local_compressor = None
import json
import logging
import os
import time
import traceback
import uuid
from typing import Optional

import httpx
from fastapi import APIRouter, Header, Request, Depends, Query, status
from fastapi.responses import JSONResponse, StreamingResponse

from api.schemas import (
    GenerateRequest,
    GenerateResponse,
    ErrorResponse,
    CompletionRequest,
)
from db.database import log_usage, get_analytics_summary, get_key_analytics, create_api_key, list_api_keys
from api.auth import verify_kinetic_key

logger = logging.getLogger(__name__)

router = APIRouter()

# ---------------------------------------------------------------------------
# Lazy LiteLLM loader — defers the ~107 MB import to first use so that
# Render boot stays well under the 512 MB OOM threshold.
# ---------------------------------------------------------------------------
_litellm_module = None

def _get_litellm():
    """Import litellm on first call and cache it."""
    global _litellm_module
    if _litellm_module is None:
        import litellm
        _litellm_module = litellm
    return _litellm_module

_DEFAULT_COMPRESSION = 0.7
_TARGET_LLM_MODEL = "gemini/gemini-3.6-flash"

# ── Dynamic Pricing Registry (input cost per 1M tokens) ───────────────────────
MODEL_PRICING_PER_1M_TOKENS = {
    "claude-3-opus-20240229": 15.00,
    "claude-3-5-sonnet-20240620": 3.00,
    "claude-3-haiku-20240307": 0.25,
    "gpt-4o": 2.50,
    "gpt-4o-mini": 0.15,
    "gpt-4-turbo": 10.00,
    "gpt-3.5-turbo": 0.50,
    "gemini-1.5-pro": 3.50,
    "gemini-1.5-flash": 0.075,
    "gemini/gemini-3.6-flash": 0.15,
}
DEFAULT_PRICE_PER_1M = 1.00


def calculate_savings(model_name: str, original_tokens: int, compressed_tokens: int) -> float:
    """Calculate dollar savings using model-aware pricing with normalization."""
    normalized = model_name.lower().strip() if model_name else ""
    price = MODEL_PRICING_PER_1M_TOKENS.get(normalized, DEFAULT_PRICE_PER_1M)
    tokens_saved = max(0, original_tokens - compressed_tokens)
    return round((tokens_saved / 1_000_000) * price, 6)


async def _log_usage_bg(api_key: str, original_tokens: int, compressed_tokens: int,
                        cost_saved_usd: float, cache_hit: bool, compressed: bool = True,
                        model: str = "unknown", latency_ms: float = 0.0) -> None:
    """Fire-and-forget telemetry logging — runs in a thread pool so it never blocks the response."""
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, lambda: log_usage(
        api_key, original_tokens, compressed_tokens, cost_saved_usd,
        cache_hit, compressed, model, latency_ms
    ))


def estimate_token_count(text: str) -> int:
    """
    Lightweight approximation of token count (~4 chars or ~0.75 words per token).
    Runs with zero memory overhead without importing heavy PyTorch/tiktoken bindings onto Render.
    """
    if not text:
        return 0
    char_est = max(1, len(text) // 4)
    word_est = max(1, int(len(text.split()) * 1.33))
    return int((char_est + word_est) / 2)


async def _save_to_edge_cache(prompt: str, response_text: str) -> None:
    """Asynchronously forwards a completed LLM reply to the Local Compute Node for Qdrant embedding storage."""
    compute_url = os.getenv("COMPUTE_NODE_URL", "").strip().rstrip("/")
    if compute_url in ("http://localhost:8001", "http://127.0.0.1:8001"):
        compute_url = ""
        
    if not response_text:
        return

    if not compute_url:
        # IN-PROCESS execution for local monolithic deployments
        try:
            global _local_cache
            if _local_cache is None:
                from services.cache import SemanticCache
                _local_cache = SemanticCache()
            await _local_cache.save_to_cache(prompt, response_text)

            logger.info("Successfully saved response to in-process Semantic Cache.")
        except Exception as exc:
            logger.warning("Failed to save response to in-process Semantic Cache (non-fatal): %s", exc)
        return

    # HTTP Proxy execution for split Render deployments
    try:
        async with httpx.AsyncClient(timeout=5.0, headers={"ngrok-skip-browser-warning": "true"}) as client:
            await client.post(
                f"{compute_url}/compute/cache",
                json={"action": "save", "prompt": prompt, "response_text": response_text},
            )
            logger.info("Successfully forwarded response to Edge Compute Node for Qdrant storage.")
    except Exception as exc:
        logger.warning("Failed to save response to Edge Compute Node (non-fatal): %s", exc)


@router.post("/keys", tags=["auth"], status_code=status.HTTP_201_CREATED)
@router.post("/keys/generate", tags=["auth"], status_code=status.HTTP_201_CREATED)
async def generate_proxy_key():
    """Generates and returns a new persistent sk-kinetic-... API proxy key in SQLite."""
    return create_api_key()


@router.get("/keys", tags=["auth"])
async def get_proxy_keys():
    """Returns a list of all created API proxy keys (useful for dashboard selector)."""
    return {"keys": list_api_keys()}


@router.get("/analytics", tags=["analytics"])
async def get_scoped_analytics(
    api_key: Optional[str] = Query(None, description="Filter usage logs by specific API key"),
    authorization: Optional[str] = Header(None)
):
    """
    Returns real-time aggregated stats (Total Tokens Saved, Dollars Saved, Request Count, Recent Logs)
    filtered by the provided API key (checked via query parameter or Authorization Bearer header).
    """
    target_key = api_key
    if not target_key and authorization and authorization.lower().startswith("bearer "):
        target_key = authorization.split(" ", 1)[1].strip()

    return get_key_analytics(api_key=target_key)


@router.get("/analytics/summary", tags=["analytics"])
async def get_analytics_legacy_summary():
    """Legacy alias returning overall dashboard summary across all usage logs in SQLite."""
    return get_analytics_summary()


async def _run_pipeline(
    prompt: str,
    target_compression: float = _DEFAULT_COMPRESSION,
    skip_llm_call: bool = False,
    use_cache: bool = True,
    cache_strictness: float = 0.92,
    min_compression_threshold: int = 500,
    model_name: str = "unknown",
) -> dict | JSONResponse:
    original_tokens = estimate_token_count(prompt)
    compute_url = os.getenv("COMPUTE_NODE_URL", "").strip().rstrip("/")
    
    # Never attempt an HTTP loopback to 8001; force in-process local execution
    if compute_url in ("http://localhost:8001", "http://127.0.0.1:8001"):
        compute_url = ""

    # ===== IN-PROCESS LOCAL COMPUTATION =====
    if not compute_url:
        logger.info("COMPUTE_NODE_URL not configured. Running pipeline IN-PROCESS.")
        response_text = None
        cache_hit = False
        compressed_prompt = prompt
        compressed_tokens = original_tokens
        note = "Processed in-process locally."

        # 1. Edge Semantic Cache Check
        if use_cache:
            try:
                global _local_cache
                if _local_cache is None:
                    from services.cache import SemanticCache
                    _local_cache = SemanticCache()
                hit_data = await _local_cache.check_cache(prompt, strictness=cache_strictness)

                if hit_data:
                    logger.info("In-process semantic cache HIT for prompt.")
                    dollars_saved = calculate_savings(model_name, original_tokens, 0)
                    return {
                        "original_prompt": prompt,
                        "compressed_prompt": prompt,
                        "response_text": hit_data["response"],
                        "original_tokens": original_tokens,
                        "compressed_tokens": 0,
                        "dollars_saved_estimate": dollars_saved,
                        "cache_hit": True,
                        "compression_note": "Served from in-process Qdrant Cache — zero tokens sent to upstream LLM.",
                    }
                else:
                    logger.info("In-process semantic cache MISS.")
            except Exception as exc:
                logger.warning("In-process cache check failed: %s", exc)

        # 2. Edge Prompt Compression
        try:
            global _local_compressor
            if _local_compressor is None:
                from services.compressor import Compressor
                _local_compressor = Compressor()
            comp_data = await _local_compressor.compress(

                prompt, 
                target_ratio=target_compression, 
                min_compression_threshold=min_compression_threshold
            )
            return {
                "original_prompt": prompt,
                "compressed_prompt": comp_data.get("compressed_prompt", prompt),
                "response_text": None,
                "original_tokens": original_tokens,
                "compressed_tokens": comp_data.get("compressed_tokens", original_tokens),
                "dollars_saved_estimate": comp_data.get("dollars_saved_estimate", 0.0),
                "cache_hit": False,
                "compression_note": comp_data.get("compression_note", "In-process compressed via LLMLingua-2"),
            }
        except Exception as exc:
            logger.warning("In-process compression failed (non-fatal fail-open): %s", exc)
            return {
                "original_prompt": prompt,
                "compressed_prompt": prompt,
                "response_text": None,
                "original_tokens": original_tokens,
                "compressed_tokens": original_tokens,
                "dollars_saved_estimate": 0.0,
                "cache_hit": False,
                "compression_note": f"Fail-Open: In-process compression error: {exc}",
            }

    # ===== HTTP PROXY COMPUTATION (RENDER DEPLOYMENT) =====
    # Strict connect timeout (5.0s) guarantees the Render server never stalls if Ngrok / laptop goes offline
    client_timeout = httpx.Timeout(30.0, connect=5.0)
    async with httpx.AsyncClient(timeout=client_timeout, headers={"ngrok-skip-browser-warning": "true"}) as client:
        # 1. Edge Semantic Cache Check
        if use_cache:
            try:
                logger.info("Querying Edge Compute Node cache at %s/compute/cache...", compute_url)
                cache_res = await client.post(
                    f"{compute_url}/compute/cache",
                    json={"action": "check", "prompt": prompt, "strictness": cache_strictness},
                    timeout=5.0,
                )
                if cache_res.status_code == 200:
                    hit_data = cache_res.json()
                    if hit_data.get("cache_hit") and hit_data.get("response_text"):
                        logger.info("Edge semantic cache HIT for prompt.")
                        dollars_saved = calculate_savings(model_name, original_tokens, 0)
                        return {
                            "original_prompt": prompt,
                            "compressed_prompt": prompt,
                            "response_text": hit_data["response_text"],
                            "original_tokens": original_tokens,
                            "compressed_tokens": 0,
                            "dollars_saved_estimate": dollars_saved,
                            "cache_hit": True,
                            "compression_note": "Served from Edge Qdrant Cache — zero tokens sent to upstream LLM.",
                        }
                    logger.info("Edge semantic cache MISS — proceeding to edge compression.")
                else:
                    logger.warning("Edge cache check returned HTTP %d: %s", cache_res.status_code, cache_res.text)
            except (httpx.ConnectError, httpx.TimeoutException, Exception) as exc:
                logger.warning("Edge Compute Node unreachable or timed out during cache check (non-fatal fail-open): %s", exc)

        # 2. Edge Prompt Compression
        try:
            logger.info("Requesting Edge LLMLingua-2 compression from %s/compute/compress...", compute_url)
            comp_res = await client.post(
                f"{compute_url}/compute/compress",
                json={
                    "prompt": prompt, 
                    "target_compression": target_compression,
                    "min_compression_threshold": min_compression_threshold
                },
            )
            if comp_res.status_code == 200:
                comp_data = comp_res.json()
                return {
                    "original_prompt": prompt,
                    "compressed_prompt": comp_data.get("compressed_prompt", prompt),
                    "response_text": None,
                    "original_tokens": original_tokens,
                    "compressed_tokens": comp_data.get("compressed_tokens", original_tokens),
                    "dollars_saved_estimate": comp_data.get("dollars_saved_estimate", 0.0),
                    "cache_hit": False,
                    "compression_note": comp_data.get("compression_note", "Compressed via LLMLingua-2"),
                }
            else:
                logger.warning("Edge compression returned HTTP %d: %s", comp_res.status_code, comp_res.text)
        except (httpx.ConnectError, httpx.TimeoutException, Exception) as exc:
            logger.warning("Edge Compute Node unreachable or timed out (non-fatal fail-open): %s", exc)

    return {
        "original_prompt": prompt,
        "compressed_prompt": prompt,
        "response_text": None,
        "original_tokens": original_tokens,
        "compressed_tokens": original_tokens,
        "dollars_saved_estimate": 0.0,
        "cache_hit": False,
        "compression_note": "Fail-Open: Bypassed edge compute node; uncompressed prompt forwarded directly to LLM.",
    }


@router.post("/generate", response_model=GenerateResponse, tags=["custom"])
async def generate_custom(body: GenerateRequest):
    """Custom gateway endpoint for compressing prompts and testing edge pipeline stats without Bearer auth."""
    res = await _run_pipeline(
        body.prompt, 
        body.target_compression,
        use_cache=body.use_cache,
        cache_strictness=body.cache_strictness,
        min_compression_threshold=body.min_compression_threshold,
        model_name="gateway-test",
    )
    if isinstance(res, JSONResponse):
        return res

    original_tokens = res["original_tokens"]
    compressed_tokens = res["compressed_tokens"]
    dollars_saved = res["dollars_saved_estimate"]
    cache_hit = res["cache_hit"]

    # Fire-and-forget telemetry logging
    asyncio.create_task(_log_usage_bg("anonymous", original_tokens, compressed_tokens, dollars_saved, cache_hit, compressed=True, model="gateway-test"))

    response_text = res["response_text"] or f"[GATEWAY SIMULATED REPLY] Compressed ({len(res['compressed_prompt'])} chars) sent cleanly."

    if not res["cache_hit"]:
        try:
            await _save_to_edge_cache(body.prompt, response_text)
        except Exception as e:
            logger.warning("Failed to save to edge cache: %s", e)

    return GenerateResponse(
        original_prompt=res["original_prompt"],
        compressed_prompt=res["compressed_prompt"],
        simulated_response=response_text,
        original_tokens=original_tokens,
        compressed_tokens=compressed_tokens,
        dollars_saved_estimate=dollars_saved,
        cache_hit=cache_hit,
        compression_note=res["compression_note"],
    )


@router.post("/chat/completions", tags=["openai"])
async def chat_completions(
    body: CompletionRequest,
    api_key: str = Depends(verify_kinetic_key),
    x_compress_prompt: Optional[str] = Header(default="true"),
    x_compress_ratio: Optional[float] = Header(default=None),
    # ── BYOK (Bring Your Own Key) Header Overrides ──
    x_upstream_key: Optional[str] = Header(default=None),
    x_kinetic_cache_strictness: Optional[float] = Header(default=None),
    x_kinetic_bypass_threshold: Optional[int] = Header(default=None),
    x_kinetic_precision: Optional[str] = Header(default=None),
):
    """
    OpenAI-compatible chat completions endpoint requiring valid Bearer API key authentication.
    Forwards high-RAM compression and vector searching to the Local Compute Node over HTTP (COMPUTE_NODE_URL).
    Supports BYOK header overrides for per-request configuration.
    """
    request_start = time.time()

    user_messages = [m for m in body.messages if m.role == "user"]
    if not user_messages:
        return JSONResponse(
            status_code=400,
            content={"error": {"message": "No user message found.", "type": "invalid_request_error"}},
        )

    prompt = user_messages[-1].content
    if not prompt or not prompt.strip():
        return JSONResponse(
            status_code=400,
            content={"error": {"message": "User message content cannot be empty.", "type": "invalid_request_error"}},
        )

    compress_enabled = (x_compress_prompt or "true").strip().lower() != "false"

    # Resolve the upstream model name (for pricing + LiteLLM routing)
    resolved_model = body.model if body.model and body.model != "gateway-llmlingua" else _TARGET_LLM_MODEL

    # Apply BYOK header overrides (headers take precedence over body fields)
    effective_cache_strictness = x_kinetic_cache_strictness if x_kinetic_cache_strictness is not None else (body.cache_strictness or 0.92)
    effective_bypass_threshold = x_kinetic_bypass_threshold if x_kinetic_bypass_threshold is not None else (body.min_compression_threshold or 500)
    effective_precision = float(x_kinetic_precision) if x_kinetic_precision is not None else None

    # BYOK: Store per-request key override (never mutate global litellm.api_key)
    _byok_key = x_upstream_key or None
    if _byok_key:
        logger.info("BYOK: Using client-provided upstream API key for this request.")

    if compress_enabled:
        target_ratio = effective_precision if effective_precision is not None else (
            x_compress_ratio if x_compress_ratio is not None else (body.target_compression or _DEFAULT_COMPRESSION)
        )
        pipe_result = await _run_pipeline(
            prompt, 
            target_ratio,
            use_cache=body.use_cache,
            cache_strictness=effective_cache_strictness,
            min_compression_threshold=effective_bypass_threshold,
            model_name=resolved_model,
        )
        if isinstance(pipe_result, JSONResponse):
            return pipe_result
        
        original_tokens = pipe_result["original_tokens"]
        compressed_tokens = pipe_result["compressed_tokens"]
        cache_hit = pipe_result["cache_hit"]
        note = pipe_result["compression_note"]
        compressed_prompt = pipe_result["compressed_prompt"]
        # Recalculate savings with dynamic model-aware pricing
        dollars_saved = calculate_savings(resolved_model, original_tokens, compressed_tokens)
    else:
        original_tokens = estimate_token_count(prompt)
        compressed_tokens = original_tokens
        dollars_saved = 0.0
        cache_hit = False
        note = "Compression bypassed by client header."
        compressed_prompt = prompt
        pipe_result = {"response_text": None}

    tokens_saved = max(0, original_tokens - compressed_tokens)
    ratio_val = round(compressed_tokens / max(1, original_tokens), 2)
    safe_note = (note or "").encode("ascii", "ignore").decode("ascii")

    # Custom telemetry headers for streaming/frontend receipt
    telemetry_headers = {
        "x-gateway-original-tokens": str(original_tokens),
        "x-gateway-compressed-tokens": str(compressed_tokens),
        "x-gateway-tokens-saved": str(tokens_saved),
        "x-gateway-dollars-saved": f"{dollars_saved:.6f}",
        "x-gateway-cache-hit": "true" if cache_hit else "false",
        "x-gateway-compression-ratio": str(ratio_val),
        "x-gateway-compression-note": safe_note,
    }

    # Fire-and-forget telemetry logging (non-blocking)
    latency_ms = round((time.time() - request_start) * 1000, 2)
    asyncio.create_task(_log_usage_bg(
        api_key, original_tokens, compressed_tokens, dollars_saved,
        cache_hit, compressed=compress_enabled, model=resolved_model, latency_ms=latency_ms
    ))

    # 1. STREAMING RESPONSE
    if body.stream:
        async def stream_generator():
            try:
                # If cache hit from edge node, stream the cached text in SSE chunks
                if cache_hit and pipe_result["response_text"]:
                    words = pipe_result["response_text"].split(" ")
                    chunk_id = f"chatcmpl-{uuid.uuid4().hex[:8]}"
                    for i, word in enumerate(words):
                        token_text = word if i == 0 else " " + word
                        data = {
                            "id": chunk_id,
                            "object": "chat.completion.chunk",
                            "created": int(time.time()),
                            "model": _TARGET_LLM_MODEL,
                            "choices": [{"delta": {"content": token_text}, "index": 0, "finish_reason": None}],
                        }
                        yield f"data: {json.dumps(data)}\n\n"
                        await asyncio.sleep(0.02)
                    yield "data: [DONE]\n\n"
                    return

                # Otherwise call LiteLLM with Google Gemini async stream
                messages = [{"role": "user", "content": compressed_prompt}]
                stream_res = await _get_litellm().acompletion(
                    model=_TARGET_LLM_MODEL,
                    messages=messages,
                    stream=True,
                    api_key=_byok_key,
                )

                collected_text = ""
                async for chunk in stream_res:
                    content = chunk.choices[0].delta.content or ""
                    collected_text += content
                    yield f"data: {json.dumps(chunk.model_dump())}\n\n"

                yield "data: [DONE]\n\n"

                # Forward completed streaming response to edge compute node for Qdrant embedding storage
                if collected_text and not cache_hit:
                    await _save_to_edge_cache(prompt, collected_text)

            except Exception as exc:
                logger.error("Streaming error: %s", exc, exc_info=True)
                err_data = {"error": str(exc), "detail": "LiteLLM upstream streaming failure."}
                yield f"data: {json.dumps(err_data)}\n\n"
                yield "data: [DONE]\n\n"

        return StreamingResponse(stream_generator(), media_type="text/event-stream", headers=telemetry_headers)

    # 2. NON-STREAMING RESPONSE
    try:
        if cache_hit and pipe_result["response_text"]:
            reply = pipe_result["response_text"]
        else:
            messages = [{"role": "user", "content": compressed_prompt}]
            completion = await _get_litellm().acompletion(
                model=_TARGET_LLM_MODEL,
                messages=messages,
                stream=False,
                api_key=_byok_key,
            )
            reply = completion.choices[0].message.content or ""
            if reply and not cache_hit:
                await _save_to_edge_cache(prompt, reply)

        resp_body = {
            "id": f"chatcmpl-{uuid.uuid4().hex[:8]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": _TARGET_LLM_MODEL,
            "choices": [
                {
                    "message": {"role": "assistant", "content": reply},
                    "finish_reason": "stop",
                    "index": 0,
                }
            ],
            "gateway_telemetry": {
                "original_tokens": original_tokens,
                "compressed_tokens": compressed_tokens,
                "compression_ratio": ratio_val,
                "dollars_saved_estimate": dollars_saved,
                "cache_hit": cache_hit,
                "compression_note": note,
            },
        }
        return JSONResponse(content=resp_body, headers=telemetry_headers)

    except Exception as exc:
        logger.error("Non-streaming generation error: %s", exc, exc_info=True)
        return JSONResponse(
            status_code=500,
            content={"error": "LLAGenerationError", "detail": str(exc), "stage": "litellm_call"},
            headers=telemetry_headers,
        )
