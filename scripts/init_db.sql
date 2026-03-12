-- SolAI Database Initialization
-- This runs automatically when the PostgreSQL container starts for the first time

-- Enable pgvector extension
CREATE EXTENSION IF NOT EXISTS vector;

-- ══════════════════════════════════════
-- Document chunks + embeddings table
-- ══════════════════════════════════════
CREATE TABLE IF NOT EXISTS document_chunks (
    id SERIAL PRIMARY KEY,
    content TEXT NOT NULL,
    embedding vector(1536),           -- matches text-embedding-3-small dimensions
    search_text tsvector,             -- full-text search index (auto-populated by trigger)
    metadata JSONB DEFAULT '{}',       -- source file, section, protocol, etc.
    source_file VARCHAR(500),
    chunk_index INTEGER,
    token_count INTEGER,
    created_at TIMESTAMP DEFAULT NOW()
);

-- Auto-populate search_text on insert/update
CREATE OR REPLACE FUNCTION update_search_text()
RETURNS TRIGGER AS $$
BEGIN
    NEW.search_text = to_tsvector('english', NEW.content);
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_update_search_text
    BEFORE INSERT OR UPDATE OF content ON document_chunks
    FOR EACH ROW
    EXECUTE FUNCTION update_search_text();

-- HNSW index for fast vector similarity search
CREATE INDEX IF NOT EXISTS idx_chunks_embedding
    ON document_chunks
    USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- GIN index for fast full-text search
CREATE INDEX IF NOT EXISTS idx_chunks_search_text
    ON document_chunks
    USING gin (search_text);

-- Index for metadata filtering
CREATE INDEX IF NOT EXISTS idx_chunks_metadata
    ON document_chunks
    USING gin (metadata);

-- Index for source file lookups
CREATE INDEX IF NOT EXISTS idx_chunks_source
    ON document_chunks (source_file);

-- ══════════════════════════════════════
-- LLM response cache
-- ══════════════════════════════════════
CREATE TABLE IF NOT EXISTS llm_cache (
    id SERIAL PRIMARY KEY,
    cache_key VARCHAR(64) UNIQUE NOT NULL,   -- SHA256 hash of (model + prompt)
    model VARCHAR(100) NOT NULL,
    prompt_hash VARCHAR(64) NOT NULL,
    response TEXT NOT NULL,
    token_usage JSONB DEFAULT '{}',
    created_at TIMESTAMP DEFAULT NOW(),
    expires_at TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_cache_key
    ON llm_cache (cache_key);

CREATE INDEX IF NOT EXISTS idx_cache_expires
    ON llm_cache (expires_at);

-- ══════════════════════════════════════
-- Query / interaction log
-- ══════════════════════════════════════
CREATE TABLE IF NOT EXISTS query_log (
    id SERIAL PRIMARY KEY,
    query TEXT NOT NULL,
    query_type VARCHAR(50),              -- 'rag', 'analytics', 'agent'
    response TEXT,
    retrieved_chunks JSONB DEFAULT '[]',
    model_used VARCHAR(100),
    latency_ms INTEGER,
    token_usage JSONB DEFAULT '{}',
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_query_log_type
    ON query_log (query_type);

CREATE INDEX IF NOT EXISTS idx_query_log_created
    ON query_log (created_at DESC);
