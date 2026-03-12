"""
SolAI Intent Router
Classifies user queries into one of three categories:
- "rag"       → Knowledge questions answered from protocol documentation
- "analytics" → Data/metrics questions requiring on-chain computation
- "agent"     → Action requests (monitoring, alerts, rebalancing)

Uses a lightweight LLM call with the cheap model for fast classification.
Falls back to RAG if classification is uncertain — safe default since
RAG can handle any question, just with less specificity.

This router is the bridge between Phase 1 (RAG) and Phases 2–3 (Analytics & Agent).
Currently, only RAG is implemented. Analytics and agent intents are detected
but return a helpful message explaining they're coming soon.
"""

from typing import Optional

from src.common.config import get_settings
from src.common.logging import get_logger

logger = get_logger("router")

# ── Classification prompt ──
ROUTER_SYSTEM_PROMPT = """You are an intent classifier for SolAI, a DeFi intelligence assistant for Solana liquidity providers.

Classify the user's message into exactly ONE of these categories:

1. "rag" — Knowledge questions about DeFi concepts, protocol mechanics, terminology, how things work.
   Examples: "What is impermanent loss?", "How do DLMM bins work?", "What fee tiers does Orca offer?"

2. "analytics" — Questions requesting specific data, metrics, calculations, or comparisons that require fetching on-chain data.
   Examples: "What's my IL on the SOL-USDC pool?", "Compare fee APR across my positions", "Show top pools by volume"

3. "agent" — Requests to take action, set up monitoring, create alerts, or get rebalancing suggestions.
   Examples: "Monitor my position and alert me if IL exceeds 5%", "Rebalance my Meteora position", "Set up daily reports"

Rules:
- Respond with ONLY the category name: "rag", "analytics", or "agent"
- If uncertain, default to "rag"
- General DeFi education questions are always "rag"
- Questions containing "my position", "my portfolio", specific dollar amounts, or "show me data" are likely "analytics"
- Questions containing "monitor", "alert", "notify", "rebalance", or "schedule" are likely "agent"
"""

# ── Keyword heuristics for fast classification (no LLM needed) ──
ANALYTICS_KEYWORDS = {
    "my position", "my portfolio", "my liquidity", "my pool",
    "calculate", "compute", "compare", "show me", "what's my",
    "fee apr", "how much", "total fees", "total pnl", "net pnl",
    "top pools", "best pools", "highest volume", "tvl ratio",
    "performance", "last 7 days", "last 24 hours", "this week",
}

AGENT_KEYWORDS = {
    "monitor", "alert", "notify", "watch", "track",
    "rebalance", "schedule", "daily report", "weekly report",
    "set up", "automate", "when price", "threshold",
    "remind me", "keep an eye",
}


class IntentRouter:
    """
    Routes user queries to the appropriate handler.

    Uses a two-stage approach:
    1. Fast keyword heuristic — catches obvious intents without an LLM call
    2. LLM classification — for ambiguous queries, uses the cheap model

    This keeps latency low for clear-cut questions while handling
    edge cases accurately.
    """

    def __init__(self):
        settings = get_settings()
        self.provider = settings.llm_provider
        self.model = settings.llm_model_cheap  # use cheap model for routing
        self.temperature = 0.0  # deterministic classification

        # Initialize LLM client (same pattern as RAGEngine)
        if self.provider == "anthropic":
            from anthropic import AsyncAnthropic
            self.anthropic_client = AsyncAnthropic(api_key=settings.anthropic_api_key)
        else:
            from openai import AsyncOpenAI
            self.openai_client = AsyncOpenAI(api_key=settings.openai_api_key)

    def _keyword_classify(self, query: str) -> Optional[str]:
        """
        Fast heuristic classification using keyword matching.
        Returns None if no confident match — falls through to LLM.
        """
        query_lower = query.lower()

        # Check agent keywords first (more specific)
        agent_matches = sum(1 for kw in AGENT_KEYWORDS if kw in query_lower)
        if agent_matches >= 2:
            return "agent"

        # Check analytics keywords
        analytics_matches = sum(1 for kw in ANALYTICS_KEYWORDS if kw in query_lower)
        if analytics_matches >= 2:
            return "analytics"

        # Single strong signal keywords
        if any(kw in query_lower for kw in ["monitor", "alert me", "rebalance"]):
            return "agent"
        if any(kw in query_lower for kw in ["my position", "my portfolio", "calculate my"]):
            return "analytics"

        # Questions starting with "what is", "how does", "explain" are almost always RAG
        if any(query_lower.startswith(prefix) for prefix in [
            "what is", "what are", "how does", "how do", "explain",
            "tell me about", "describe", "define", "what's the difference",
        ]):
            return "rag"

        return None  # ambiguous — use LLM

    async def _llm_classify(self, query: str) -> str:
        """Use the cheap LLM model to classify ambiguous queries."""
        try:
            if self.provider == "anthropic":
                response = await self.anthropic_client.messages.create(
                    model=self.model,
                    max_tokens=10,
                    temperature=self.temperature,
                    system=ROUTER_SYSTEM_PROMPT,
                    messages=[{"role": "user", "content": query}],
                )
                result = response.content[0].text.strip().lower()
            else:
                response = await self.openai_client.chat.completions.create(
                    model=self.model,
                    max_tokens=10,
                    temperature=self.temperature,
                    messages=[
                        {"role": "system", "content": ROUTER_SYSTEM_PROMPT},
                        {"role": "user", "content": query},
                    ],
                )
                result = response.choices[0].message.content.strip().lower()

            # Validate the response
            if result in ("rag", "analytics", "agent"):
                return result
            else:
                logger.warning("unexpected_classification", result=result, query=query[:100])
                return "rag"  # safe default

        except Exception as e:
            logger.error("classification_error", error=str(e), query=query[:100])
            return "rag"  # safe fallback

    async def classify(self, query: str) -> dict:
        """
        Classify a user query and return the intent with metadata.

        Returns:
            dict with:
                - intent: "rag", "analytics", or "agent"
                - method: "keyword" or "llm" (how classification was done)
                - confidence: "high" (keyword match) or "medium" (LLM)
        """
        # Stage 1: keyword heuristic
        keyword_result = self._keyword_classify(query)
        if keyword_result:
            logger.info(
                "intent_classified",
                intent=keyword_result,
                method="keyword",
                query=query[:100],
            )
            return {
                "intent": keyword_result,
                "method": "keyword",
                "confidence": "high",
            }

        # Stage 2: LLM classification
        llm_result = await self._llm_classify(query)
        logger.info(
            "intent_classified",
            intent=llm_result,
            method="llm",
            query=query[:100],
        )
        return {
            "intent": llm_result,
            "method": "llm",
            "confidence": "medium",
        }
