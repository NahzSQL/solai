"""
SolAI Document Ingestion Script

Usage:
    python -m scripts.ingest_docs --source docs/protocols/
    python -m scripts.ingest_docs --source docs/protocols/meteora.md --protocol Meteora
    python -m scripts.ingest_docs --clear  # Remove all chunks and re-ingest

Reads .md and .txt files, chunks them, generates embeddings,
and stores everything in pgvector.
"""

import argparse
import asyncio
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker

from src.common.config import get_settings
from src.common.logging import setup_logging, get_logger
from src.rag.chunker import DocumentChunker
from src.rag.embeddings import EmbeddingService
from src.rag.vectorstore import VectorStore

logger = get_logger("ingest")


async def ingest_file(
    file_path: Path,
    vector_store: VectorStore,
    chunker: DocumentChunker,
    db: AsyncSession,
    protocol: str = None,
):
    """Ingest a single file into the vector store."""
    logger.info("ingesting_file", file=str(file_path))

    # Build metadata
    base_metadata = {}
    if protocol:
        base_metadata["protocol"] = protocol

    # Check if file is already ingested
    result = await db.execute(
        text("SELECT COUNT(*) FROM document_chunks WHERE source_file = :source"),
        {"source": file_path.name},
    )
    existing = result.scalar()

    if existing > 0:
        logger.info("re_ingesting", file=file_path.name, existing_chunks=existing)
        await vector_store.delete_by_source(file_path.name, db)

    # Read and chunk the file
    if file_path.suffix.lower() == ".pdf":
        # PDF extraction
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(file_path))
            text_content = "\n\n".join(
                page.extract_text() or "" for page in reader.pages
            )
        except Exception as e:
            logger.error("pdf_extraction_failed", file=str(file_path), error=str(e))
            return 0
    elif file_path.suffix.lower() in (".md", ".txt"):
        text_content = file_path.read_text(encoding="utf-8")
    else:
        logger.warning("unsupported_format", file=str(file_path), suffix=file_path.suffix)
        return 0

    if not text_content.strip():
        logger.warning("empty_file", file=str(file_path))
        return 0

    # Chunk the text
    chunks = chunker.chunk_text(
        text=text_content,
        source_file=file_path.name,
        base_metadata=base_metadata,
    )

    # Store chunks with embeddings
    await vector_store.store_chunks(chunks, db)

    logger.info(
        "file_ingested",
        file=file_path.name,
        chunks=len(chunks),
        total_tokens=sum(c.token_count for c in chunks),
    )

    return len(chunks)


async def main():
    parser = argparse.ArgumentParser(description="Ingest documents into SolAI vector store")
    parser.add_argument("--source", type=str, help="Path to file or directory to ingest")
    parser.add_argument("--protocol", type=str, help="Protocol name for metadata (e.g., Meteora)")
    parser.add_argument("--clear", action="store_true", help="Clear all existing chunks before ingesting")
    parser.add_argument("--chunk-size", type=int, default=None, help="Override chunk size (tokens)")
    parser.add_argument("--chunk-overlap", type=int, default=None, help="Override chunk overlap (tokens)")
    args = parser.parse_args()

    setup_logging()
    settings = get_settings()

    # Create database connection
    engine = create_async_engine(settings.database_url)
    session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    # Initialize services
    chunker = DocumentChunker(
        chunk_size=args.chunk_size,
        chunk_overlap=args.chunk_overlap,
    )
    embedding_service = EmbeddingService()
    vector_store = VectorStore(embedding_service)

    async with session_maker() as db:
        # Clear if requested
        if args.clear:
            logger.info("clearing_all_chunks")
            await db.execute(text("DELETE FROM document_chunks"))
            await db.commit()
            logger.info("chunks_cleared")

        if not args.source:
            if not args.clear:
                print("Usage: python -m scripts.ingest_docs --source <path>")
            return

        source_path = Path(args.source)

        if not source_path.exists():
            logger.error("source_not_found", path=str(source_path))
            return

        total_chunks = 0

        if source_path.is_file():
            total_chunks = await ingest_file(
                source_path, vector_store, chunker, db, args.protocol,
            )
        elif source_path.is_dir():
            files = sorted(
                f for f in source_path.iterdir()
                if f.suffix.lower() in (".md", ".txt", ".pdf")
            )

            if not files:
                logger.warning("no_files_found", path=str(source_path))
                return

            logger.info("ingesting_directory", path=str(source_path), files=len(files))

            for file_path in files:
                chunks = await ingest_file(
                    file_path, vector_store, chunker, db, args.protocol,
                )
                total_chunks += chunks

        # Print summary
        stats = await vector_store.get_stats(db)
        emb_stats = embedding_service.get_usage_stats()

        print(f"\n{'='*50}")
        print(f"  Ingestion Complete")
        print(f"{'='*50}")
        print(f"  Chunks added:      {total_chunks}")
        print(f"  Total chunks in DB: {stats['total_chunks']}")
        print(f"  Total files:       {stats['total_files']}")
        print(f"  Avg tokens/chunk:  {stats['avg_tokens_per_chunk']}")
        print(f"  Embedding API calls: {emb_stats['api_calls']}")
        print(f"  Cache hits:        {emb_stats['cache_hits']}")
        print(f"  Est. embed cost:   ${emb_stats['estimated_cost_usd']}")
        print(f"{'='*50}\n")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
