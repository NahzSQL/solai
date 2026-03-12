"""
SolAI Vector Store
Handles storing and retrieving document chunks from PostgreSQL + pgvector.

Supports both vector similarity search and metadata filtering
for hybrid retrieval.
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


class VectorStore:
    """
    PostgreSQL + pgvector backed vector store.

    Why pgvector instead of Pinecone/Weaviate?
    - One fewer service to manage
    - SQL for metadata filtering (way more flexible than proprietary query languages)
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

    async def search(
        self,
        query: str,
        db: AsyncSession,
        top_k: Optional[int] = None,
        protocol_filter: Optional[str] = None,
        concept_filter: Optional[str] = None,
    ) -> list[dict]:
        """
        Retrieve the most relevant chunks for a query.

        Uses cosine similarity search with optional metadata filtering.
        Returns chunks with their similarity scores.

        Args:
            query: The user's question
            db: Database session
            top_k: Number of results to return (default from config)
            protocol_filter: Filter by protocol name (e.g., "Meteora")
            concept_filter: Filter by concept (e.g., "impermanent_loss")

        Returns:
            List of dicts with content, metadata, score, source_file
        """
        top_k = top_k or self.settings.top_k_results

        # Embed the query
        query_embedding = await self.embeddings.embed_text(query)
        embedding_str = "[" + ",".join(str(x) for x in query_embedding) + "]"

        # Build query with optional filters
        where_clauses = []
        params = {
            "embedding": embedding_str,
            "top_k": top_k,
        }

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
                    content,
                    metadata,
                    source_file,
                    chunk_index,
                    token_count,
                    1 - (embedding <=> :embedding::vector) AS similarity
                FROM document_chunks
                {where_sql}
                ORDER BY embedding <=> :embedding::vector
                LIMIT :top_k
            """),
            params,
        )

        rows = result.fetchall()

        retrieved = []
        for row in rows:
            retrieved.append({
                "content": row.content,
                "metadata": row.metadata if isinstance(row.metadata, dict) else json.loads(row.metadata),
                "source_file": row.source_file,
                "chunk_index": row.chunk_index,
                "token_count": row.token_count,
                "similarity": round(float(row.similarity), 4),
            })

        logger.info(
            "retrieval_complete",
            query=query[:100],
            results=len(retrieved),
            top_score=retrieved[0]["similarity"] if retrieved else 0,
            filters={"protocol": protocol_filter, "concept": concept_filter},
        )

        return retrieved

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
