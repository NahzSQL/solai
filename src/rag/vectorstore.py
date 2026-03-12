"""
SolAI Vector Store
Handles storing and retrieving document chunks from PostgreSQL + pgvector.

Supports three search modes:
- Vector: pure semantic similarity via pgvector cosine distance
- Keyword: PostgreSQL full-text search (BM25-like ranking via ts_rank)
- Hybrid: combines both with Reciprocal Rank Fusion (RRF) for best recall

Hybrid search is the default and recommended mode — it catches both
semantic matches (vector) and exact terminology matches (keyword) that
pure vector search often misses with DeFi-specific terms.
"""

import json
from typing import Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.rag.chunker import Chunk
from src.rag.embeddings import EmbeddingService
from src.common.config import get_settings
from src.common.logging import get_logger

logger = get_logger("vectorstore")

# Reciprocal Rank Fusion constant (standard value from research)
RRF_K = 60


class VectorStore:
    """
    PostgreSQL + pgvector backed vector store with hybrid search.

    Why pgvector instead of Pinecone/Weaviate?
    - One fewer service to manage
    - SQL for metadata filtering (way more flexible than proprietary query languages)
    - Native full-text search for hybrid retrieval — no separate BM25 service needed
    - Good enough performance for our scale
    - Free
    """

    def __init__(self, embedding_service: EmbeddingService):
        self.embeddings = embedding_service
        self.settings = get_settings()

    async def store_chunks(self, chunks: list[Chunk], db: AsyncSession):
        """
        Embed and store a list of document chunks.
        Batches embedding calls for efficiency.
        The search_text tsvector column is auto-populated by a database trigger.
        """
        if not chunks:
            return

        # Batch embed all chunk contents
        texts = [chunk.content for chunk in chunks]
        embeddings = await self.embeddings.embed_batch(texts)

        # Insert into database
        for chunk, embedding in zip(chunks, embeddings):
            embedding_str = "[" + ",".join(str(x) for x in embedding) + "]"

            await db.execute(
                text("""
                    INSERT INTO document_chunks
                        (content, embedding, metadata, source_file, chunk_index, token_count)
                    VALUES
                        (:content, :embedding::vector, :metadata::jsonb, :source_file, :chunk_index, :token_count)
                """),
                {
                    "content": chunk.content,
                    "embedding": embedding_str,
                    "metadata": json.dumps(chunk.metadata),
                    "source_file": chunk.source_file,
                    "chunk_index": chunk.chunk_index,
                    "token_count": chunk.token_count,
                },
            )

        await db.commit()

        logger.info(
            "chunks_stored",
            count=len(chunks),
            source=chunks[0].source_file if chunks else "unknown",
        )

    # ── Search Methods ──

    async def search(
        self,
        query: str,
        db: AsyncSession,
        top_k: Optional[int] = None,
        protocol_filter: Optional[str] = None,
        concept_filter: Optional[str] = None,
        search_mode: Optional[str] = None,
    ) -> list[dict]:
        """
        Retrieve the most relevant chunks for a query.

        Supports three search modes:
        - "vector": pure semantic similarity (cosine distance via pgvector)
        - "keyword": PostgreSQL full-text search with ts_rank scoring
        - "hybrid": combines both using Reciprocal Rank Fusion (default)

        Args:
            query: The user's question
            db: Database session
            top_k: Number of results to return (default from config)
            protocol_filter: Filter by protocol name (e.g., "Meteora")
            concept_filter: Filter by concept (e.g., "impermanent_loss")
            search_mode: Override search mode ("vector", "keyword", "hybrid")

        Returns:
            List of dicts with content, metadata, score, source_file
        """
        top_k = top_k or self.settings.top_k_results
        mode = search_mode or self.settings.search_mode

        if mode == "vector":
            results = await self._vector_search(
                query, db, top_k, protocol_filter, concept_filter
            )
        elif mode == "keyword":
            results = await self._keyword_search(
                query, db, top_k, protocol_filter, concept_filter
            )
        else:
            results = await self._hybrid_search(
                query, db, top_k, protocol_filter, concept_filter
            )

        logger.info(
            "retrieval_complete",
            query=query[:100],
            mode=mode,
            results=len(results),
            top_score=results[0]["similarity"] if results else 0,
            filters={"protocol": protocol_filter, "concept": concept_filter},
        )

        return results

    async def _vector_search(
        self,
        query: str,
        db: AsyncSession,
        top_k: int,
        protocol_filter: Optional[str] = None,
        concept_filter: Optional[str] = None,
    ) -> list[dict]:
        """Pure vector similarity search using pgvector cosine distance."""
        query_embedding = await self.embeddings.embed_text(query)
        embedding_str = "[" + ",".join(str(x) for x in query_embedding) + "]"

        where_clauses = []
        params = {"embedding": embedding_str, "top_k": top_k}

        if protocol_filter:
            where_clauses.append("metadata->'protocols' ? :protocol")
            params["protocol"] = protocol_filter
        if concept_filter:
            where_clauses.append("metadata->'concepts' ? :concept")
            params["concept"] = concept_filter

        where_sql = ""
        if where_clauses:
            where_sql = "WHERE " + " AND ".join(where_clauses)

        result = await db.execute(
            text(f"""
                SELECT
                    id, content, metadata, source_file, chunk_index, token_count,
                    1 - (embedding <=> :embedding::vector) AS similarity
                FROM document_chunks
                {where_sql}
                ORDER BY embedding <=> :embedding::vector
                LIMIT :top_k
            """),
            params,
        )

        return self._rows_to_dicts(result.fetchall())

    async def _keyword_search(
        self,
        query: str,
        db: AsyncSession,
        top_k: int,
        protocol_filter: Optional[str] = None,
        concept_filter: Optional[str] = None,
    ) -> list[dict]:
        """
        Full-text search using PostgreSQL tsvector/tsquery with ts_rank.

        Uses plainto_tsquery for natural language queries — handles
        DeFi terminology better than raw tsquery since it doesn't
        require boolean operators from the user.
        """
        where_clauses = ["search_text @@ plainto_tsquery('english', :query)"]
        params = {"query": query, "top_k": top_k}

        if protocol_filter:
            where_clauses.append("metadata->'protocols' ? :protocol")
            params["protocol"] = protocol_filter
        if concept_filter:
            where_clauses.append("metadata->'concepts' ? :concept")
            params["concept"] = concept_filter

        where_sql = "WHERE " + " AND ".join(where_clauses)

        result = await db.execute(
            text(f"""
                SELECT
                    id, content, metadata, source_file, chunk_index, token_count,
                    ts_rank(search_text, plainto_tsquery('english', :query)) AS similarity
                FROM document_chunks
                {where_sql}
                ORDER BY similarity DESC
                LIMIT :top_k
            """),
            params,
        )

        return self._rows_to_dicts(result.fetchall())

    async def _hybrid_search(
        self,
        query: str,
        db: AsyncSession,
        top_k: int,
        protocol_filter: Optional[str] = None,
        concept_filter: Optional[str] = None,
    ) -> list[dict]:
        """
        Hybrid search combining vector similarity + full-text search
        using Reciprocal Rank Fusion (RRF).

        RRF formula: score = sum(1 / (k + rank_i)) for each retrieval method
        where k=60 is a standard dampening constant.

        This approach:
        - Catches semantic matches that keyword search misses
        - Catches exact terminology matches that vector search misses
        - Requires no score normalization (works on ranks, not raw scores)
        - Is the standard approach used in production RAG systems
        """
        # Retrieve more candidates from each method, then fuse
        candidate_k = top_k * 3

        # Run both searches
        vector_results = await self._vector_search(
            query, db, candidate_k, protocol_filter, concept_filter
        )
        keyword_results = await self._keyword_search(
            query, db, candidate_k, protocol_filter, concept_filter
        )

        # Build rank maps (chunk_id → rank position)
        vector_ranks = {}
        for rank, result in enumerate(vector_results):
            vector_ranks[result["id"]] = rank + 1  # 1-indexed

        keyword_ranks = {}
        for rank, result in enumerate(keyword_results):
            keyword_ranks[result["id"]] = rank + 1

        # Collect all unique chunk IDs
        all_ids = set(vector_ranks.keys()) | set(keyword_ranks.keys())

        # Build lookup for result data
        result_data = {}
        for r in vector_results:
            result_data[r["id"]] = r
        for r in keyword_results:
            if r["id"] not in result_data:
                result_data[r["id"]] = r

        # Compute RRF scores
        rrf_scores = []
        max_rank = candidate_k + 1  # default rank for items not found by a method

        for chunk_id in all_ids:
            v_rank = vector_ranks.get(chunk_id, max_rank)
            k_rank = keyword_ranks.get(chunk_id, max_rank)

            rrf_score = (1.0 / (RRF_K + v_rank)) + (1.0 / (RRF_K + k_rank))

            result = result_data[chunk_id].copy()
            result["similarity"] = round(rrf_score, 6)
            result["vector_rank"] = v_rank if chunk_id in vector_ranks else None
            result["keyword_rank"] = k_rank if chunk_id in keyword_ranks else None
            rrf_scores.append(result)

        # Sort by RRF score (descending) and take top_k
        rrf_scores.sort(key=lambda x: x["similarity"], reverse=True)

        logger.info(
            "hybrid_search_complete",
            vector_candidates=len(vector_results),
            keyword_candidates=len(keyword_results),
            unique_candidates=len(all_ids),
            returned=min(top_k, len(rrf_scores)),
        )

        return rrf_scores[:top_k]

    # ── Helpers ──

    def _rows_to_dicts(self, rows) -> list[dict]:
        """Convert database rows to standardized result dicts."""
        results = []
        for row in rows:
            results.append({
                "id": row.id,
                "content": row.content,
                "metadata": row.metadata if isinstance(row.metadata, dict) else json.loads(row.metadata),
                "source_file": row.source_file,
                "chunk_index": row.chunk_index,
                "token_count": row.token_count,
                "similarity": round(float(row.similarity), 4),
            })
        return results

    async def get_stats(self, db: AsyncSession) -> dict:
        """Get vector store statistics."""
        result = await db.execute(text("""
            SELECT
                COUNT(*) as total_chunks,
                COUNT(DISTINCT source_file) as total_files,
                AVG(token_count) as avg_tokens,
                SUM(token_count) as total_tokens
            FROM document_chunks
        """))
        row = result.fetchone()

        return {
            "total_chunks": row.total_chunks,
            "total_files": row.total_files,
            "avg_tokens_per_chunk": round(float(row.avg_tokens or 0), 1),
            "total_tokens": row.total_tokens or 0,
        }

    async def delete_by_source(self, source_file: str, db: AsyncSession):
        """Delete all chunks from a specific source file (for re-ingestion)."""
        result = await db.execute(
            text("DELETE FROM document_chunks WHERE source_file = :source_file"),
            {"source_file": source_file},
        )
        await db.commit()
        logger.info("chunks_deleted", source_file=source_file, count=result.rowcount)
