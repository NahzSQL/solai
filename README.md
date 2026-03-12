# SolAI: DeFi Intelligence Agent

A full-stack AI application for Solana liquidity providers — combining RAG, natural language analytics, and autonomous monitoring into a single deployable product.

## What It Does

SolAI is an intelligent assistant for Solana LPs operating across Meteora DLMM, Raydium CLMM, and Orca Whirlpools. It provides:

- **Knowledge Engine (RAG)** — Ask questions about Solana DeFi protocols and get accurate, sourced answers from indexed documentation
- **Analytics Engine** — Query on-chain LP data in plain English and get computed metrics with visualizations
- **Autonomous Agent** — Monitor LP positions, get alerts on IL thresholds, and receive rebalancing suggestions

## Architecture

```
┌─────────────┐     ┌──────────────────────────────────────────┐
│   React UI  │────▶│              FastAPI Backend              │
└─────────────┘     │                                          │
                    │  ┌─────────┐ ┌──────────┐ ┌───────────┐ │
                    │  │   RAG   │ │Analytics │ │   Agent   │ │
                    │  │ Engine  │ │ Engine   │ │   Layer   │ │
                    │  └────┬────┘ └────┬─────┘ └─────┬─────┘ │
                    │       │           │             │        │
                    │  ┌────▼───────────▼─────────────▼─────┐  │
                    │  │     PostgreSQL + pgvector           │  │
                    │  └────────────────────────────────────┘  │
                    └──────────────────────────────────────────┘
```

## Quick Start

### Prerequisites
- Docker & Docker Compose
- Python 3.11+
- An Anthropic API key (get one at https://console.anthropic.com)

### 1. Clone and configure
```bash
git clone https://github.com/YOUR_USERNAME/solai.git
cd solai
cp .env.example .env
# Edit .env and add your API keys
```

### 2. Start the stack
```bash
docker compose up -d
```

### 3. Ingest documents
```bash
python scripts/ingest_docs.py --source docs/protocols/
```

### 4. Query
```bash
curl -X POST http://localhost:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "What is impermanent loss in a DLMM pool?"}'
```

## Project Structure

```
solai/
├── docker-compose.yml        # Full stack: API + DB + monitoring
├── Dockerfile                # Multi-stage build for API
├── .env.example              # Environment variable template
├── docs/
│   ├── architecture.md       # System design with diagrams
│   └── protocols/            # Source documents for RAG
├── src/
│   ├── api/                  # FastAPI routes + middleware
│   ├── rag/                  # Retrieval, embeddings, prompt construction
│   ├── analytics/            # Protocol adapters, metrics computation
│   ├── agent/                # Agent loop, tools, state, scheduler
│   ├── data/                 # Ingestion pipelines, schema definitions
│   └── common/               # Shared utilities, logging, config
├── evals/                    # Evaluation scripts + test datasets
├── monitoring/               # Prometheus config, Grafana dashboards
├── scripts/                  # CLI tools for ingestion, testing
└── tests/                    # Unit + integration tests
```

## Tech Stack

| Component | Choice |
|-----------|--------|
| Language | Python 3.11+ |
| API | FastAPI |
| LLM | Anthropic Claude API |
| Database | PostgreSQL + pgvector |
| Embeddings | OpenAI text-embedding-3-small |
| Containers | Docker + Docker Compose |
| Monitoring | Prometheus + Grafana |

## Status

🟢 Phase 1: Knowledge Engine (RAG) — In Progress
⬜ Phase 2: Analytics Engine
⬜ Phase 3: Agent Layer
⬜ Phase 4: Production Polish
⬜ Phase 5: Ship It

## License

MIT
