"""
Semantic cache service — backed by a cloud-hosted Qdrant vector database.
"""

from __future__ import annotations

import logging
import uuid
import os
from typing import Optional

from qdrant_client import AsyncQdrantClient
from qdrant_client.http import models

logger = logging.getLogger(__name__)

# Distance threshold — embeddings closer than this are treated as a cache hit.
_SIMILARITY_THRESHOLD = 0.35

_COLLECTION_NAME = "kinetic_cache"
_EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"


class SemanticCache:
    """Thin wrapper around Qdrant for prompt-level caching.

    Initialization is deferred to first use so that import-time model
    downloads don't crash the server on startup.
    """

    def __init__(self) -> None:
        self._client: AsyncQdrantClient | None = None
        self._init_error: str | None = None

    async def _ensure_ready(self) -> None:
        """Initialise Qdrant on first use (downloads embedding model if needed)."""
        if self._client is not None:
            return

        if self._init_error is not None:
            raise RuntimeError(self._init_error)

        try:
            logger.info("Initialising Async Qdrant client…")
            self._client = AsyncQdrantClient(
                url=os.getenv("QDRANT_URL", ":memory:"),
                api_key=os.getenv("QDRANT_API_KEY", None),
            )
            self._client.set_model(_EMBEDDING_MODEL, threads=1)

            if not await self._client.collection_exists(collection_name=_COLLECTION_NAME):
                await self._client.create_collection(
                    collection_name=_COLLECTION_NAME,
                    vectors_config=self._client.get_fastembed_vector_params()
                )
                logger.info(f"Created Qdrant collection: {_COLLECTION_NAME}")
            else:
                logger.info(f"Qdrant collection ready: {_COLLECTION_NAME}")

        except Exception as exc:
            self._init_error = f"Qdrant init failed: {exc}"
            logger.error(self._init_error, exc_info=True)
            raise RuntimeError(self._init_error) from exc

    async def check_cache(self, prompt: str) -> Optional[dict]:
        """
        Query the collection for a semantically similar prompt.

        Returns ``{"prompt": ..., "response": ...}`` on hit, else ``None``.
        """
        await self._ensure_ready()

        results = await self._client.query(
            collection_name=_COLLECTION_NAME,
            query_text=prompt,
            limit=1
        )

        if not results:
            return None

        hit = results[0]
        # Qdrant cosine score is similarity (1.0 = exact match).
        # Convert to distance (0.0 = exact match) to maintain compatibility with ChromaDB thresholds.
        distance = 1.0 - hit.score
        
        if distance > _SIMILARITY_THRESHOLD:
            return None

        return {
            "prompt": hit.document,
            "response": hit.metadata.get("response", ""),
            "distance": distance,
        }

    async def save_to_cache(self, prompt: str, response: str) -> None:
        """Persist a prompt/response pair for future look-ups."""
        await self._ensure_ready()

        await self._client.add(
            collection_name=_COLLECTION_NAME,
            documents=[prompt],
            metadata=[{"response": response}],
            ids=[uuid.uuid4().hex]
        )
