"""
Pydantic schemas for request validation and response formatting.
"""

from pydantic import BaseModel, Field
from typing import Optional, List


class GenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=1, description="The raw user prompt.")
    target_compression: float = Field(
        default=0.7,
        ge=0.05,
        le=1.0,
        description="Target compression ratio (0.05–1.0). Lower = more aggressive.",
    )
    use_cache: Optional[bool] = Field(default=True, description="Whether to use the semantic cache.")
    cache_strictness: Optional[float] = Field(default=0.92, description="Score threshold for cache hits.")
    min_compression_threshold: Optional[int] = Field(default=500, description="Minimum tokens required to trigger compression.")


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


class ChatMessage(BaseModel):
    role: str
    content: str


class CompletionRequest(BaseModel):
    model: str = Field(default="gateway-llmlingua", description="Target gateway or fallback LLM model.")
    messages: List[ChatMessage] = Field(..., description="List of chat conversation messages.")
    stream: Optional[bool] = Field(default=False, description="Whether to stream token responses via SSE.")
    target_compression: Optional[float] = Field(
        default=None,
        ge=0.05,
        le=1.0,
        description="Optional override for target compression ratio.",
    )
    use_cache: Optional[bool] = Field(default=True, description="Whether to use the semantic cache.")
    cache_strictness: Optional[float] = Field(default=0.92, description="Score threshold for cache hits.")
    min_compression_threshold: Optional[int] = Field(default=500, description="Minimum tokens required to trigger compression.")
