"""
SolAI Document Chunker
Splits documents into semantically meaningful chunks for embedding.

Uses a sentence-aware chunking strategy rather than fixed-size splitting,
which preserves meaning boundaries and produces better retrieval results.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import tiktoken

from src.common.config import get_settings
from src.common.logging import get_logger

logger = get_logger("chunker")


@dataclass
class Chunk:
    content: str
    metadata: dict
    source_file: str
    chunk_index: int
    token_count: int


class DocumentChunker:
    """
    Chunks documents using sentence-aware splitting.

    Strategy:
    1. Split text into sentences
    2. Group sentences until we hit the token limit
    3. Overlap by including the last N tokens from the previous chunk

    This preserves sentence boundaries (unlike fixed-size splitting)
    and handles DeFi-specific terminology better.
    """

    def __init__(
        self,
        chunk_size: Optional[int] = None,
        chunk_overlap: Optional[int] = None,
    ):
        settings = get_settings()
        self.chunk_size = chunk_size or settings.chunk_size
        self.chunk_overlap = chunk_overlap or settings.chunk_overlap
        self.tokenizer = tiktoken.get_encoding("cl100k_base")

    def count_tokens(self, text: str) -> int:
        return len(self.tokenizer.encode(text))

    def split_into_sentences(self, text: str) -> list[str]:
        """
        Split text into sentences, handling common edge cases
        like abbreviations, URLs, and decimal numbers.
        """
        # Normalize whitespace
        text = re.sub(r"\s+", " ", text.strip())

        # Split on sentence boundaries
        # Handles: periods, question marks, exclamation marks
        # Avoids splitting on: abbreviations (e.g., i.e., etc.), decimals, URLs
        sentences = re.split(
            r"(?<=[.!?])\s+(?=[A-Z])",
            text,
        )

        # Filter empty strings and strip
        return [s.strip() for s in sentences if s.strip()]

    def extract_section_metadata(self, text: str) -> dict:
        """
        Extract section headers and protocol references from text.
        Helps with filtered retrieval later.
        """
        metadata = {}

        # Detect protocol references
        protocols = []
        protocol_patterns = [
            r"\b(Meteora|DLMM)\b",
            r"\b(Raydium|CLMM)\b",
            r"\b(Orca|Whirlpool)\b",
            r"\b(Jupiter)\b",
            r"\b(Solana|SOL)\b",
        ]
        for pattern in protocol_patterns:
            if re.search(pattern, text, re.IGNORECASE):
                match = re.search(pattern, text, re.IGNORECASE)
                protocols.append(match.group(1))

        if protocols:
            metadata["protocols"] = list(set(protocols))

        # Detect if chunk discusses specific DeFi concepts
        concepts = []
        concept_keywords = {
            "impermanent_loss": r"\b(impermanent loss|IL|divergence loss)\b",
            "liquidity": r"\b(liquidity provision|LP|liquidity pool)\b",
            "fees": r"\b(fee|fees|fee tier|swap fee|trading fee)\b",
            "concentrated_liquidity": r"\b(concentrated liquidity|price range|tick|bin)\b",
            "amm": r"\b(AMM|automated market maker|CPMM|CLMM)\b",
        }
        for concept, pattern in concept_keywords.items():
            if re.search(pattern, text, re.IGNORECASE):
                concepts.append(concept)

        if concepts:
            metadata["concepts"] = concepts

        return metadata

    def chunk_text(self, text: str, source_file: str, base_metadata: Optional[dict] = None) -> list[Chunk]:
        """
        Chunk a document into overlapping, sentence-aware pieces.

        Args:
            text: The full document text
            source_file: Path or identifier for the source document
            base_metadata: Additional metadata to attach to all chunks (e.g., protocol name)

        Returns:
            List of Chunk objects ready for embedding
        """
        sentences = self.split_into_sentences(text)
        chunks = []
        current_sentences = []
        current_tokens = 0

        for sentence in sentences:
            sentence_tokens = self.count_tokens(sentence)

            # If a single sentence exceeds chunk_size, include it as its own chunk
            if sentence_tokens > self.chunk_size:
                # Flush current buffer first
                if current_sentences:
                    chunk_text = " ".join(current_sentences)
                    metadata = self.extract_section_metadata(chunk_text)
                    if base_metadata:
                        metadata.update(base_metadata)

                    chunks.append(Chunk(
                        content=chunk_text,
                        metadata=metadata,
                        source_file=source_file,
                        chunk_index=len(chunks),
                        token_count=current_tokens,
                    ))
                    current_sentences = []
                    current_tokens = 0

                # Add oversized sentence as its own chunk
                metadata = self.extract_section_metadata(sentence)
                if base_metadata:
                    metadata.update(base_metadata)

                chunks.append(Chunk(
                    content=sentence,
                    metadata=metadata,
                    source_file=source_file,
                    chunk_index=len(chunks),
                    token_count=sentence_tokens,
                ))
                continue

            # Check if adding this sentence would exceed the limit
            if current_tokens + sentence_tokens > self.chunk_size:
                # Save current chunk
                chunk_text = " ".join(current_sentences)
                metadata = self.extract_section_metadata(chunk_text)
                if base_metadata:
                    metadata.update(base_metadata)

                chunks.append(Chunk(
                    content=chunk_text,
                    metadata=metadata,
                    source_file=source_file,
                    chunk_index=len(chunks),
                    token_count=current_tokens,
                ))

                # Start new chunk with overlap
                # Keep last few sentences for context continuity
                overlap_sentences = []
                overlap_tokens = 0
                for s in reversed(current_sentences):
                    s_tokens = self.count_tokens(s)
                    if overlap_tokens + s_tokens > self.chunk_overlap:
                        break
                    overlap_sentences.insert(0, s)
                    overlap_tokens += s_tokens

                current_sentences = overlap_sentences
                current_tokens = overlap_tokens

            current_sentences.append(sentence)
            current_tokens += sentence_tokens

        # Don't forget the last chunk
        if current_sentences:
            chunk_text = " ".join(current_sentences)
            metadata = self.extract_section_metadata(chunk_text)
            if base_metadata:
                metadata.update(base_metadata)

            chunks.append(Chunk(
                content=chunk_text,
                metadata=metadata,
                source_file=source_file,
                chunk_index=len(chunks),
                token_count=current_tokens,
            ))

        logger.info(
            "chunking_complete",
            source_file=source_file,
            total_chunks=len(chunks),
            avg_tokens=sum(c.token_count for c in chunks) // max(len(chunks), 1),
        )

        return chunks

    def chunk_file(self, file_path: str, base_metadata: Optional[dict] = None) -> list[Chunk]:
        """
        Read and chunk a file. Supports .txt and .md files.
        PDF support is handled by the ingestion script.
        """
        path = Path(file_path)

        if path.suffix.lower() in (".txt", ".md"):
            text = path.read_text(encoding="utf-8")
        else:
            raise ValueError(f"Unsupported file type: {path.suffix}. Use the ingestion script for PDFs.")

        # Add file info to metadata
        file_metadata = {
            "source_type": path.suffix.lower().lstrip("."),
            "filename": path.name,
        }
        if base_metadata:
            file_metadata.update(base_metadata)

        return self.chunk_text(text, source_file=str(path.name), base_metadata=file_metadata)
