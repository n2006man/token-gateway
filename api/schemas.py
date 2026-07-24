"""
Pydantic schemas for the OpenAI-compatible chat completions API.

These models mirror the standard OpenAI request/response format so
any SDK that speaks the OpenAI protocol (openai-python, Vercel AI SDK,
LangChain, etc.) can use this gateway as a drop-in base_url.
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Request schemas
# ---------------------------------------------------------------------------

class ChatMessage(BaseModel):
    """A single message in the conversation."""
    role: Literal["system", "user", "assistant", "tool"] = Field(
        ..., description="The role of the message author."
    )
    content: str = Field(..., description="The content of the message.")
    name: Optional[str] = Field(default=None, description="Optional author name.")


class ChatCompletionRequest(BaseModel):
    """
    Mirrors ``POST /v1/chat/completions`` from the OpenAI API spec.

    Only the fields we actually consume are required; everything else
    is accepted-and-ignored so callers don't have to strip extra keys.
    """
    model: str = Field(
        default="gateway-llmlingua",
        description="Model identifier (accepted but not used for routing yet).",
    )
    messages: List[ChatMessage] = Field(
        ..., min_length=1, description="Conversation messages."
    )
    temperature: Optional[float] = Field(default=0.7)
    max_tokens: Optional[int] = Field(default=None)
    top_p: Optional[float] = Field(default=1.0)
    stream: Optional[bool] = Field(default=False)

    # Gateway-specific extension — ignored by standard SDKs
    target_compression: Optional[float] = Field(
        default=0.3,
        ge=0.05,
        le=1.0,
        description="LLMLingua compression ratio (gateway extension).",
    )

    class Config:
        extra = "allow"  # silently accept any extra OpenAI params


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------

class ChoiceMessage(BaseModel):
    role: str = "assistant"
    content: str


class Choice(BaseModel):
    index: int = 0
    message: ChoiceMessage
    finish_reason: str = "stop"


class Usage(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class GatewayTelemetry(BaseModel):
    """Custom extension — standard SDKs safely ignore this key."""
    original_tokens: int
    compressed_tokens: int
    compression_ratio: float
    dollars_saved_estimate: float
    cache_hit: bool
    compression_note: Optional[str] = None


class ChatCompletionResponse(BaseModel):
    """
    Mirrors the OpenAI ``ChatCompletion`` response object, plus a
    ``gateway_telemetry`` extension for our React dashboard.
    """
    id: str = Field(default_factory=lambda: f"chatcmpl-{uuid.uuid4().hex[:12]}")
    object: str = "chat.completion"
    created: int = Field(default_factory=lambda: int(time.time()))
    model: str = "gateway-llmlingua"
    choices: List[Choice]
    usage: Usage
    gateway_telemetry: GatewayTelemetry
