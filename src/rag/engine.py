"""
SolAI RAG Engine
The core retrieval-augmented generation pipeline.

Flow: User question → Retrieve relevant chunks → Build prompt → LLM generates answer
"""

import hashlib
import json
import time
from typing import Optional
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.rag.vectorstore import VectorStore
from src.common.config import get_settings
from src.common.logging import get_logger

logger = get_logger("rag_engine")


# ── System prompt for RAG responses ──
RAG_SYSTEM_PROMPT = """You are SolAI, an expert assistant for Solana DeFi liquidity providers.

You answer questions using ONLY the provided context from protocol documentation and DeFi research.
If the context doesn't contain enough information to answer the question, say so clearly.

Rules:
1. Only use information from the provided context chunks
2. Cite which source document supports each claim (use the source filename)
3. If you're not sure about something, say so rather than guessing
4. Use clear, specific language — LPs need accurate information to make financial decisions
5. When discussing protocol-specific mechanics, specify which protocol you're referring to
6. Format responses clearly with paragraphs — avoid unnecessary bullet lists

You are knowledgeable about:
- Solana DeFi protocols (Meteora DLMM, Raydium CLMM, Orca Whirlpools)
- Liquidity provision concepts (impermanent loss, fee APR, concentrated liquidity)
- AMM mechanics (CPMM, CLMM, DLMM)
- On-chain analytics for LP positions
"""


class RAGEngine:
    """
    Orchestrates the full RAG pipeline:
    1. Takes a user question
    2. Retrieves relevant document chunks from the vector store
    3. Constructs a grounded prompt with the retrieved context
    4. Calls the LLM to generate an answer
    5. Returns the answer with source citations

    Also handles:
    - LLM response caching (same question = cached answer during development)
    - Token usage tracking
    - Query logging for evaluation
    """

    def __init__(self, vector_store: VectorStore):
        settings = get_settings()
        self.vector_store = vector_store
        self.provider = settings.llm_provider
        self.model = settings.llm_model
        self.max_tokens = settings.llm_max_tokens
        self.temperature = settings.llm_temperature
        self.enable_cache = settings.enable_llm_cache
        self.cache_ttl = settings.cache_ttl_seconds

        # Initialize the appropriate LLM client based on provider
        if self.provider == "anthropic":
            from anthropic import AsyncAnthropic
            self.anthropic_client = AsyncAnthropic(api_key=settings.anthropic_api_key)
        else:
            from openai import AsyncOpenAI
            self.openai_client = AsyncOpenAI(api_key=settings.openai_api_key)

    def _build_context_block(self, chunks: list[dict]) -> str:
        """
        Format retrieved chunks into a context block for the prompt.
        Each chunk includes its source and similarity score for transparency.
        """
        if not chunks:
            return "No relevant documents found."

        context_parts = []
        for i, chunk in enumerate(chunks, 1):
            source = chunk["source_file"]
            score = chunk["similarity"]
            content = chunk["content"]

            context_parts.append(
                f"[Source {i}: {source} (relevance: {score})]"
                f"\n{content}"
            )

        return "\n\n---\n\n".join(context_parts)

    def _build_prompt(self, question: str, context: str) -> str:
        """Construct the user prompt with context and question."""
        return f"""Here is the relevant context from Solana DeFi documentation:

<context>
{context}
</context>

Based on the context above, please answer this question:

{question}

Remember to cite which source documents support your answer."""

    async def _check_cache(self, cache_key: str, db: AsyncSession) -> Optional[str]:
        """Check if we have a cached response for this query."""
        if not self.enable_cache:
            return None

        result = await db.execute(
            text("""
                SELECT response FROM llm_cache
                WHERE cache_key = :key
                AND (expires_at IS NULL OR expires_at > NOW())
            """),
            {"key": cache_key},
        )
        row = result.fetchone()
        if row:
            logger.info("cache_hit", cache_key=cache_key[:16])
            return row.response
        return None

    async def _save_cache(
        self, cache_key: str, model: str, prompt_hash: str,
        response: str, token_usage: dict, db: AsyncSession
    ):
        """Save LLM response to cache."""
        if not self.enable_cache:
            return

        await db.execute(
            text("""
                INSERT INTO llm_cache (cache_key, model, prompt_hash, response, token_usage, expires_at)
                VALUES (:key, :model, :prompt_hash, :response, :usage::jsonb,
                        NOW() + INTERVAL ':ttl seconds')
                ON CONFLICT (cache_key)
                DO UPDATE SET response = :response, token_usage = :usage::jsonb,
                             expires_at = NOW() + INTERVAL ':ttl seconds'
            """),
            {
                "key": cache_key,
                "model": model,
                "prompt_hash": prompt_hash,
                "response": response,
                "usage": json.dumps(token_usage),
                "ttl": self.cache_ttl,
            },
        )
        await db.commit()

    async def _log_query(
        self, query: str, response: str, chunks: list[dict],
        model: str, latency_ms: int, token_usage: dict, db: AsyncSession
    ):
        """Log the query for evaluation and monitoring."""
        await db.execute(
            text("""
                INSERT INTO query_log
                    (query, query_type, response, retrieved_chunks, model_used, latency_ms, token_usage)
                VALUES
                    (:query, 'rag', :response, :chunks::jsonb, :model, :latency, :usage::jsonb)
            """),
            {
                "query": query,
                "response": response,
                "chunks": json.dumps([
                    {"source": c["source_file"], "score": c["similarity"], "preview": c["content"][:200]}
                    for c in chunks
                ]),
                "model": model,
                "latency": latency_ms,
                "usage": json.dumps(token_usage),
            },
        )
        await db.commit()

    async def _call_llm(self, system_prompt: str, user_prompt: str) -> tuple[str, dict]:
        """
        Call the configured LLM provider and return (answer, token_usage).
        Supports both Anthropic and OpenAI APIs.
        """
        if self.provider == "anthropic":
            response = await self.anthropic_client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                temperature=self.temperature,
                system=system_prompt,
                messages=[{"role": "user", "content": user_prompt}],
            )
            answer = response.content[0].text
            token_usage = {
                "input_tokens": response.usage.input_tokens,
                "output_tokens": response.usage.output_tokens,
            }
        else:
            response = await self.openai_client.chat.completions.create(
                model=self.model,
                max_tokens=self.max_tokens,
                temperature=self.temperature,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            )
            answer = response.choices[0].message.content
            token_usage = {
                "input_tokens": response.usage.prompt_tokens,
                "output_tokens": response.usage.completion_tokens,
            }

        return answer, token_usage

    async def query(
        self,
        question: str,
        db: AsyncSession,
        protocol_filter: Optional[str] = None,
        top_k: Optional[int] = None,
        search_mode: Optional[str] = None,
    ) -> dict:
        """
        Execute the full RAG pipeline.

        Args:
            question: The user's natural language question
            db: Database session
            protocol_filter: Optional filter by protocol name
            top_k: Optional override for number of chunks to retrieve
            search_mode: Optional search mode override ("vector", "keyword", "hybrid")

        Returns:
            dict with: answer, sources, retrieval_scores, token_usage, latency_ms
        """
        start_time = time.time()

        # ── Step 1: Retrieve relevant chunks ──
        chunks = await self.vector_store.search(
            query=question,
            db=db,
            top_k=top_k,
            protocol_filter=protocol_filter,
            search_mode=search_mode,
        )

        # ── Step 2: Build the prompt ──
        context = self._build_context_block(chunks)
        user_prompt = self._build_prompt(question, context)

        # ── Step 3: Check cache ──
        cache_key = hashlib.sha256(
            f"{self.model}:{user_prompt}".encode()
        ).hexdigest()

        cached_response = await self._check_cache(cache_key, db)
        if cached_response:
            latency_ms = int((time.time() - start_time) * 1000)
            return {
                "answer": cached_response,
                "sources": [
                    {"file": c["source_file"], "similarity": c["similarity"]}
                    for c in chunks
                ],
                "cached": True,
                "latency_ms": latency_ms,
            }

        # ── Step 4: Call LLM ──
        answer, token_usage = await self._call_llm(RAG_SYSTEM_PROMPT, user_prompt)

        latency_ms = int((time.time() - start_time) * 1000)

        # ── Step 5: Cache and log ──
        await self._save_cache(
            cache_key, self.model,
            hashlib.sha256(user_prompt.encode()).hexdigest(),
            answer, token_usage, db,
        )

        await self._log_query(
            question, answer, chunks, self.model, latency_ms, token_usage, db,
        )

        logger.info(
            "rag_query_complete",
            question=question[:100],
            chunks_retrieved=len(chunks),
            top_similarity=chunks[0]["similarity"] if chunks else 0,
            latency_ms=latency_ms,
            tokens=token_usage,
        )

        return {
            "answer": answer,
            "sources": [
                {"file": c["source_file"], "similarity": c["similarity"]}
                for c in chunks
            ],
            "token_usage": token_usage,
            "cached": False,
            "latency_ms": latency_ms,
        }
