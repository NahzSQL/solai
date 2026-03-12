"""
SolAI Embedding Service
Generates embeddings via OpenAI API with local caching to minimize costs.

Cost-saving strategy:
- Cache all embeddings locally (same text = same embedding, always)
- Batch requests to reduce API round-trips
- Track token usage for cost monitoring
"""

import hashlib
import json
from pathlib import Path
from typing import Optional

from openai import AsyncOpenAI

from src.common.config import get_settings
from src.common.logging import get_logger

logger = get_logger("embeddings")


class EmbeddingService:
    """
    Generates and caches text embeddings.

    Uses OpenAI's text-embedding-3-small by default.
    All embeddings are cached to disk so you never pay twice
    for the same text.
    """

    def __init__(self, cache_dir: Optional[str] = None):
        settings = get_settings()
        self.client = AsyncOpenAI(api_key=settings.openai_api_key)
        self.model = settings.embedding_model
        self.dimensions = settings.embedding_dimensions

        # File-based cache — simple and effective
        self.cache_dir = Path(cache_dir or "llm_cache/embeddings")
        self.cache_dir.mkdir(parents=True, exist_ok=True)

        # In-memory cache for hot lookups during a session
        self._memory_cache: dict[str, list[float]] = {}

        # Track usage
        self.total_tokens_used = 0
        self.cache_hits = 0
        self.api_calls = 0

    def _cache_key(self, text: str) -> str:
        """Generate a deterministic cache key for a text input."""
        return hashlib.sha256(
            f"{self.model}:{text}".encode()
        ).hexdigest()

    def _get_cached(self, text: str) -> Optional[list[float]]:
        """Check memory cache, then disk cache."""
        key = self._cache_key(text)

        # Memory cache (fastest)
        if key in self._memory_cache:
            self.cache_hits += 1
            return self._memory_cache[key]

        # Disk cache
        cache_file = self.cache_dir / f"{key}.json"
        if cache_file.exists():
            embedding = json.loads(cache_file.read_text())
            self._memory_cache[key] = embedding  # promote to memory
            self.cache_hits += 1
            return embedding

        return None

    def _save_to_cache(self, text: str, embedding: list[float]):
        """Save embedding to both memory and disk cache."""
        key = self._cache_key(text)
        self._memory_cache[key] = embedding
        cache_file = self.cache_dir / f"{key}.json"
        cache_file.write_text(json.dumps(embedding))

    async def embed_text(self, text: str) -> list[float]:
        """
        Get embedding for a single text. Uses cache if available.
        """
        # Check cache first
        cached = self._get_cached(text)
        if cached is not None:
            return cached

        # Call API
        response = await self.client.embeddings.create(
            model=self.model,
            input=text,
            dimensions=self.dimensions,
        )

        embedding = response.data[0].embedding
        tokens_used = response.usage.total_tokens

        # Update tracking
        self.total_tokens_used += tokens_used
        self.api_calls += 1

        # Cache it
        self._save_to_cache(text, embedding)

        logger.info(
            "embedding_generated",
            tokens=tokens_used,
            total_tokens=self.total_tokens_used,
            cache_hits=self.cache_hits,
            api_calls=self.api_calls,
        )

        return embedding

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """
        Embed multiple texts efficiently.
        Checks cache for each, only sends uncached texts to the API.
        """
        results: list[Optional[list[float]]] = [None] * len(texts)
        uncached_indices: list[int] = []
        uncached_texts: list[str] = []

        # Check cache for each text
        for i, text in enumerate(texts):
            cached = self._get_cached(text)
            if cached is not None:
                results[i] = cached
            else:
                uncached_indices.append(i)
                uncached_texts.append(text)

        # Batch API call for uncached texts
        if uncached_texts:
            # OpenAI supports batches up to 2048 inputs
            # Process in chunks of 100 to be safe
            batch_size = 100
            for batch_start in range(0, len(uncached_texts), batch_size):
                batch = uncached_texts[batch_start : batch_start + batch_size]
                batch_indices = uncached_indices[batch_start : batch_start + batch_size]

                response = await self.client.embeddings.create(
                    model=self.model,
                    input=batch,
                    dimensions=self.dimensions,
                )

                self.total_tokens_used += response.usage.total_tokens
                self.api_calls += 1

                for j, embedding_data in enumerate(response.data):
                    idx = batch_indices[j]
                    embedding = embedding_data.embedding
                    results[idx] = embedding
                    self._save_to_cache(uncached_texts[batch_start + j], embedding)

            logger.info(
                "batch_embedding_complete",
                total_texts=len(texts),
                cached=len(texts) - len(uncached_texts),
                api_calls=len(range(0, len(uncached_texts), batch_size)),
                total_tokens=self.total_tokens_used,
            )

        return results

    def get_usage_stats(self) -> dict:
        """Return current usage statistics for cost monitoring."""
        # text-embedding-3-small costs $0.02 per 1M tokens
        estimated_cost = (self.total_tokens_used / 1_000_000) * 0.02
        return {
            "total_tokens": self.total_tokens_used,
            "api_calls": self.api_calls,
            "cache_hits": self.cache_hits,
            "cache_hit_rate": (
                self.cache_hits / (self.cache_hits + self.api_calls)
                if (self.cache_hits + self.api_calls) > 0
                else 0
            ),
            "estimated_cost_usd": round(estimated_cost, 6),
        }
