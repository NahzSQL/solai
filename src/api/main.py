"""
SolAI API
FastAPI application serving the RAG engine, intent routing,
and future analytics/agent modules.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from src.common.config import get_settings
from src.common.database import get_db, init_db
from src.common.logging import setup_logging, get_logger
from src.rag.embeddings import EmbeddingService
from src.rag.vectorstore import VectorStore
from src.rag.engine import RAGEngine
from src.api.router import IntentRouter

logger = get_logger("api")

# ── Global service instances ──
embedding_service: EmbeddingService = None
vector_store: VectorStore = None
rag_engine: RAGEngine = None
intent_router: IntentRouter = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize services on startup, cleanup on shutdown."""
    global embedding_service, vector_store, rag_engine, intent_router

    setup_logging()
    logger.info("starting_solai")

    # Initialize database connection
    await init_db()
    logger.info("database_connected")

    # Initialize RAG pipeline
    embedding_service = EmbeddingService()
    vector_store = VectorStore(embedding_service)
    rag_engine = RAGEngine(vector_store)
    logger.info("rag_pipeline_initialized")

    # Initialize intent router
    intent_router = IntentRouter()
    logger.info("intent_router_initialized")

    yield

    logger.info("shutting_down_solai")


# ── App ──
app = FastAPI(
    title="SolAI",
    description="DeFi Intelligence Agent for Solana LPs",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Tighten in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Request / Response models ──
class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000, description="User question")
    protocol_filter: Optional[str] = Field(None, description="Filter by protocol (e.g., 'Meteora')")
    top_k: Optional[int] = Field(None, ge=1, le=20, description="Number of chunks to retrieve")
    search_mode: Optional[str] = Field(None, description="Search mode: 'vector', 'keyword', or 'hybrid'")


class ChatResponse(BaseModel):
    answer: str
    sources: list[dict]
    intent: Optional[dict] = None
    cached: bool = False
    latency_ms: int
    token_usage: Optional[dict] = None


class StatsResponse(BaseModel):
    vectorstore: dict
    embeddings: dict


# ── Routes ──
@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "solai", "version": "0.2.0"}


@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest, db: AsyncSession = Depends(get_db)):
    """
    Ask SolAI a question about Solana DeFi.

    The system first classifies the intent (rag, analytics, or agent),
    then routes to the appropriate handler. Currently, only the RAG
    handler is implemented — analytics and agent return helpful messages.
    """
    try:
        # Step 1: Classify intent
        classification = await intent_router.classify(request.message)
        intent = classification["intent"]

        # Step 2: Route to handler
        if intent == "analytics":
            return ChatResponse(
                answer=(
                    "🔧 **Analytics Engine — Coming Soon**\n\n"
                    "I detected this as an analytics question that requires on-chain data. "
                    "The analytics engine (protocol adapters, metrics computation, and "
                    "visualization) is currently in development.\n\n"
                    "In the meantime, I can answer knowledge questions about DeFi protocols, "
                    "impermanent loss concepts, and LP strategies using my RAG engine. "
                    "Try rephrasing as a 'how does X work?' question!"
                ),
                sources=[],
                intent=classification,
                latency_ms=0,
            )

        elif intent == "agent":
            return ChatResponse(
                answer=(
                    "🤖 **Agent Layer — Coming Soon**\n\n"
                    "I detected this as an action request (monitoring, alerts, or rebalancing). "
                    "The autonomous agent layer is currently in development.\n\n"
                    "Once ready, I'll be able to monitor your LP positions, alert you when "
                    "impermanent loss exceeds thresholds, and suggest rebalancing actions.\n\n"
                    "For now, I can answer knowledge questions about how to manage LP positions. "
                    "Ask me something like 'When should I rebalance my CLMM position?'"
                ),
                sources=[],
                intent=classification,
                latency_ms=0,
            )

        # Default: RAG handler
        result = await rag_engine.query(
            question=request.message,
            db=db,
            protocol_filter=request.protocol_filter,
            top_k=request.top_k,
            search_mode=request.search_mode,
        )
        return ChatResponse(**result, intent=classification)

    except Exception as e:
        logger.error("chat_error", error=str(e), question=request.message[:100])
        raise HTTPException(status_code=500, detail=f"Error processing query: {str(e)}")


@app.get("/api/stats", response_model=StatsResponse)
async def get_stats(db: AsyncSession = Depends(get_db)):
    """Get system statistics — vectorstore size, embedding usage, etc."""
    vs_stats = await vector_store.get_stats(db)
    emb_stats = embedding_service.get_usage_stats()
    return StatsResponse(vectorstore=vs_stats, embeddings=emb_stats)


@app.get("/api/sources")
async def list_sources(db: AsyncSession = Depends(get_db)):
    """List all ingested document sources."""
    from sqlalchemy import text as sql_text
    result = await db.execute(sql_text("""
        SELECT source_file, COUNT(*) as chunks, SUM(token_count) as total_tokens
        FROM document_chunks
        GROUP BY source_file
        ORDER BY source_file
    """))
    rows = result.fetchall()
    return {
        "sources": [
            {"file": row.source_file, "chunks": row.chunks, "total_tokens": row.total_tokens}
            for row in rows
        ]
    }
