"""
Prompt compressor service — wraps Microsoft LLMLingua.

Uses the lighter bert-base-multilingual-cased model. Falls back to a simple
extractive compressor if the ML model fails to load, so the API
endpoint never returns a 500 due to model issues.

Run ``python prefetch_model.py`` once before starting the server to
ensure the model is cached locally.
"""

from __future__ import annotations

import asyncio
import logging
import traceback
from typing import Any

logger = logging.getLogger(__name__)

# Running locally with ample RAM; standard multi-threading allowed.

# ---------------------------------------------------------------------------
# Model configuration
# ---------------------------------------------------------------------------
_MODEL_NAME = "microsoft/llmlingua-2-xlm-roberta-large-meetingbank"

# ---------------------------------------------------------------------------
# Lazy singleton — model is loaded on first call, not at import time.
# ---------------------------------------------------------------------------
_compressor_instance: Any = None
_load_attempted: bool = False
_using_fallback: bool = False


def _get_compressor():
    """Lazily initialise the LLMLingua model once and cache it."""
    global _compressor_instance, _load_attempted, _using_fallback

    if _compressor_instance is not None:
        return _compressor_instance

    if _load_attempted:
        # Already tried and failed — use fallback
        return None

    _load_attempted = True

    try:
        import gc
        import torch
        from llmlingua import PromptCompressor

        device = "cuda" if (hasattr(torch, "cuda") and torch.cuda.is_available()) else "cpu"
        if device == "cuda":
            logger.info("Using GPU Acceleration. Active Device: %s", torch.cuda.get_device_name(0))
        else:
            logger.info("Using CPU Compute. CUDA not available.")

        logger.info("Loading LLMLingua model: %s …", _MODEL_NAME)
        _compressor_instance = PromptCompressor(
            model_name=_MODEL_NAME,
            device_map=device,
            use_llmlingua2=True,
        )
        logger.info("LLMLingua model loaded successfully: %s", _MODEL_NAME)
        return _compressor_instance
    except TypeError:
        # Older API — retry without specific parameters
        try:
            from llmlingua import PromptCompressor

            _compressor_instance = PromptCompressor(
                model_name=_MODEL_NAME,
                device_map="cpu",  # Fallback gracefully
                use_llmlingua2=True,
            )
            logger.info("LLMLingua model loaded (fallback API): %s", _MODEL_NAME)
            return _compressor_instance
        except Exception as exc:
            logger.error("Model %s failed to load: %s", _MODEL_NAME, exc)
    except Exception as exc:
        logger.error(
            "Model %s failed to load: %s\n%s",
            _MODEL_NAME,
            exc,
            traceback.format_exc(),
        )

    # Model failed — flag fallback mode
    _using_fallback = True
    logger.warning(
        "LLMLingua model failed to load. Using simple extractive fallback. "
        "Run 'python prefetch_model.py' to download the model."
    )
    return None


def _count_tokens(text: str) -> int:
    """Rough word-level token estimate."""
    return len(text.split())


def _fallback_compress(text: str, target_ratio: float) -> str:
    """
    Simple extractive compression fallback — keeps sentences proportionally.
    Not as good as LLMLingua but ensures the endpoint always works.
    """
    import re

    sentences = re.split(r'(?<=[.!?])\s+', text.strip())
    if not sentences:
        return text

    keep_count = max(1, int(len(sentences) * target_ratio))
    return " ".join(sentences[:keep_count])


class Compressor:
    """Async-friendly wrapper around LLMLingua prompt compression."""

    COST_PER_1K_INPUT_TOKENS = 0.003  # placeholder $/1K tokens

    async def compress(self, text: str, target_ratio: float = 0.7, min_compression_threshold: int = 500) -> dict:
        """
        Compress *text* aiming for *target_ratio* (0-1, lower = more aggressive).

        Returns a dict with compression artefacts useful for the API response.
        """
        original_tokens = _count_tokens(text)

        # Minimum Token Threshold check
        if original_tokens < min_compression_threshold:
            logger.info("Prompt length (%d) < %d tokens; skipping compression.", original_tokens, min_compression_threshold)
            return {
                "compressed_prompt": text,
                "original_tokens": original_tokens,
                "compressed_tokens": original_tokens,
                "tokens_saved": 0,
                "dollars_saved_estimate": 0.0,
                "compression_note": "Bypassed compression (prompt < 500 token minimum threshold).",
            }

        loop = asyncio.get_running_loop()

        def _do_compress():
            compressor = _get_compressor()
            if compressor is not None:
                try:
                    if hasattr(compressor, "compress_prompt_llmlingua2"):
                        result = compressor.compress_prompt_llmlingua2(
                            text,
                            rate=target_ratio,
                            force_tokens=['\n', '.', '!', '?', ','],
                        )
                    else:
                        result = compressor.compress_prompt(
                            text,
                            rate=target_ratio,
                            force_tokens=['\n', '.', '!', '?', ','],
                        )
                    return result["compressed_prompt"], False
                finally:
                    # Aggressively collect garbage to free tensors
                    import gc
                    import torch
                    gc.collect()
                    if hasattr(torch, "cuda") and torch.cuda.is_available():
                        torch.cuda.empty_cache()
            else:
                # Fallback mode
                return _fallback_compress(text, target_ratio), True

        compressed_text, used_fallback = await loop.run_in_executor(
            None, _do_compress
        )

        compressed_tokens = _count_tokens(compressed_text)

        # Safety guard: if compression expanded the text, discard and use original
        if compressed_tokens >= original_tokens:
            compressed_text = text
            compressed_tokens = original_tokens

        tokens_saved = original_tokens - compressed_tokens  # guaranteed >= 0
        dollars_saved = round(tokens_saved / 1000 * self.COST_PER_1K_INPUT_TOKENS, 6)

        result = {
            "compressed_prompt": compressed_text,
            "original_tokens": original_tokens,
            "compressed_tokens": compressed_tokens,
            "tokens_saved": tokens_saved,
            "dollars_saved_estimate": dollars_saved,
        }

        if used_fallback:
            result["compression_note"] = (
                "Used simple extractive fallback — LLMLingua model not available. "
                "Run 'python prefetch_model.py' to download the model."
            )

        return result
