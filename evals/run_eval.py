"""
SolAI RAG Evaluation Suite
Measures retrieval and generation quality using RAGAS-inspired metrics.

Metrics implemented:
1. Context Precision  — Are the retrieved chunks relevant to the question?
2. Context Recall     — Does the context cover the expected answer information?
3. Faithfulness       — Is the generated answer grounded in the retrieved context?
4. Answer Relevancy   — Does the generated answer actually address the question?

These metrics use a combination of:
- LLM-as-judge (for faithfulness and context evaluation)
- Embedding similarity (for answer relevancy)
- String matching (for expected answer coverage)

Usage:
    python -m evals.run_eval
    python -m evals.run_eval --dataset evals/eval_dataset_v1.json
    python -m evals.run_eval --dataset evals/eval_dataset_v1.json --output evals/results.json
"""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Optional

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker

from src.common.config import get_settings
from src.common.logging import setup_logging, get_logger
from src.rag.embeddings import EmbeddingService
from src.rag.vectorstore import VectorStore
from src.rag.engine import RAGEngine

logger = get_logger("eval")


# ── Evaluation Prompts ──

FAITHFULNESS_PROMPT = """You are evaluating the faithfulness of an AI-generated answer.

Given a CONTEXT (retrieved document chunks) and an ANSWER, determine whether
every claim in the answer is supported by information in the context.

Score from 0.0 to 1.0:
- 1.0 = Every claim in the answer is directly supported by the context
- 0.5 = Some claims are supported, others are not clearly from the context
- 0.0 = The answer contains information not found in the context (hallucination)

<context>
{context}
</context>

<answer>
{answer}
</answer>

Respond with ONLY a JSON object:
{{"score": <float>, "reasoning": "<brief explanation>"}}
"""

CONTEXT_PRECISION_PROMPT = """You are evaluating whether retrieved context chunks are relevant to a question.

Given a QUESTION and a list of CONTEXT chunks, evaluate each chunk's relevance.

<question>
{question}
</question>

<chunks>
{chunks}
</chunks>

For each chunk, determine if it contains information useful for answering the question.
Respond with ONLY a JSON object:
{{"relevant_chunks": <count of relevant chunks>, "total_chunks": <total>, "score": <float 0-1>, "reasoning": "<brief explanation>"}}
"""


class RAGEvaluator:
    """
    Evaluates RAG pipeline quality using four core metrics.

    Why custom implementation instead of the ragas library?
    - Full control over prompts and scoring logic
    - No dependency on a fast-moving library with breaking changes
    - Shows understanding of evaluation methodology (not just pip install)
    - Can customize for DeFi-specific evaluation needs
    """

    def __init__(
        self,
        rag_engine: RAGEngine,
        vector_store: VectorStore,
        embedding_service: EmbeddingService,
    ):
        self.rag_engine = rag_engine
        self.vector_store = vector_store
        self.embeddings = embedding_service

        settings = get_settings()
        self.provider = settings.llm_provider
        self.model = settings.llm_model

        # Initialize LLM client for judge calls
        if self.provider == "anthropic":
            from anthropic import AsyncAnthropic
            self.anthropic_client = AsyncAnthropic(api_key=settings.anthropic_api_key)
        else:
            from openai import AsyncOpenAI
            self.openai_client = AsyncOpenAI(api_key=settings.openai_api_key)

    async def _llm_judge(self, prompt: str) -> dict:
        """Call LLM to evaluate a metric. Returns parsed JSON response."""
        try:
            if self.provider == "anthropic":
                response = await self.anthropic_client.messages.create(
                    model=self.model,
                    max_tokens=500,
                    temperature=0.0,
                    messages=[{"role": "user", "content": prompt}],
                )
                text = response.content[0].text
            else:
                response = await self.openai_client.chat.completions.create(
                    model=self.model,
                    max_tokens=500,
                    temperature=0.0,
                    messages=[{"role": "user", "content": prompt}],
                )
                text = response.choices[0].message.content

            # Parse JSON from response
            # Handle cases where LLM wraps in markdown code blocks
            text = text.strip()
            if text.startswith("```"):
                text = text.split("\n", 1)[1]
                text = text.rsplit("```", 1)[0]
            return json.loads(text)

        except (json.JSONDecodeError, Exception) as e:
            logger.warning("llm_judge_parse_error", error=str(e))
            return {"score": 0.0, "reasoning": f"Failed to parse LLM response: {str(e)}"}

    async def evaluate_faithfulness(self, context: str, answer: str) -> dict:
        """
        Faithfulness: Is the answer grounded in the retrieved context?
        Uses LLM-as-judge to check if every claim is supported.
        """
        prompt = FAITHFULNESS_PROMPT.format(context=context, answer=answer)
        result = await self._llm_judge(prompt)
        return {
            "metric": "faithfulness",
            "score": float(result.get("score", 0.0)),
            "reasoning": result.get("reasoning", ""),
        }

    async def evaluate_context_precision(self, question: str, chunks: list[dict]) -> dict:
        """
        Context Precision: Are the retrieved chunks relevant to the question?
        Uses LLM-as-judge to evaluate each chunk's relevance.
        """
        chunks_text = "\n\n---\n\n".join(
            f"[Chunk {i+1} from {c['source_file']}]\n{c['content'][:500]}"
            for i, c in enumerate(chunks)
        )
        prompt = CONTEXT_PRECISION_PROMPT.format(question=question, chunks=chunks_text)
        result = await self._llm_judge(prompt)
        return {
            "metric": "context_precision",
            "score": float(result.get("score", 0.0)),
            "relevant_chunks": result.get("relevant_chunks", 0),
            "total_chunks": result.get("total_chunks", len(chunks)),
            "reasoning": result.get("reasoning", ""),
        }

    async def evaluate_context_recall(
        self, chunks: list[dict], expected_keywords: list[str]
    ) -> dict:
        """
        Context Recall: Does the context contain the expected answer information?
        Uses keyword matching against expected answer fragments.

        This is a deterministic metric (no LLM needed) — checks if the
        expected answer keywords appear in the retrieved context.
        """
        if not expected_keywords:
            return {"metric": "context_recall", "score": 1.0, "found": [], "missing": []}

        context_text = " ".join(c["content"].lower() for c in chunks)

        found = []
        missing = []
        for keyword in expected_keywords:
            if keyword.lower() in context_text:
                found.append(keyword)
            else:
                missing.append(keyword)

        score = len(found) / len(expected_keywords) if expected_keywords else 0.0

        return {
            "metric": "context_recall",
            "score": round(score, 4),
            "found": found,
            "missing": missing,
        }

    async def evaluate_answer_relevancy(self, question: str, answer: str) -> dict:
        """
        Answer Relevancy: Does the answer address the question?
        Uses embedding similarity between the question and the answer.

        Higher similarity = answer is topically aligned with the question.
        """
        question_embedding = await self.embeddings.embed_text(question)
        answer_embedding = await self.embeddings.embed_text(answer)

        # Cosine similarity
        dot_product = sum(q * a for q, a in zip(question_embedding, answer_embedding))
        q_norm = sum(q * q for q in question_embedding) ** 0.5
        a_norm = sum(a * a for a in answer_embedding) ** 0.5

        similarity = dot_product / (q_norm * a_norm) if (q_norm * a_norm) > 0 else 0.0

        return {
            "metric": "answer_relevancy",
            "score": round(float(similarity), 4),
        }

    async def evaluate_source_accuracy(
        self, chunks: list[dict], expected_source: str
    ) -> dict:
        """
        Source Accuracy: Did retrieval find chunks from the expected source file?
        This is a bonus metric specific to our eval dataset.
        """
        retrieved_sources = [c["source_file"] for c in chunks]
        found = expected_source in retrieved_sources

        # Check rank of expected source
        rank = None
        for i, source in enumerate(retrieved_sources):
            if source == expected_source:
                rank = i + 1
                break

        return {
            "metric": "source_accuracy",
            "score": 1.0 if found else 0.0,
            "expected_source": expected_source,
            "retrieved_sources": retrieved_sources,
            "rank": rank,
        }

    async def evaluate_single(self, test_case: dict, db: AsyncSession) -> dict:
        """
        Run all metrics for a single test case.

        Test case format (from eval_dataset_v1.json):
        {
            "id": "q01",
            "question": "What is a bin in Meteora DLMM?",
            "expected_answer_contains": ["discrete price", "specific price point"],
            "expected_source": "meteora_dlmm.md",
            "category": "concept"
        }
        """
        question = test_case["question"]
        expected_keywords = test_case.get("expected_answer_contains", [])
        expected_source = test_case.get("expected_source", "")

        logger.info("evaluating", question_id=test_case.get("id"), question=question[:80])

        # Step 1: Run retrieval
        start_time = time.time()
        chunks = await self.vector_store.search(query=question, db=db)
        retrieval_ms = int((time.time() - start_time) * 1000)

        # Step 2: Run full RAG pipeline
        start_time = time.time()
        rag_result = await self.rag_engine.query(question=question, db=db)
        total_ms = int((time.time() - start_time) * 1000)
        answer = rag_result["answer"]

        # Step 3: Build context string for faithfulness evaluation
        context_text = "\n\n".join(c["content"] for c in chunks)

        # Step 4: Run all metrics
        faithfulness = await self.evaluate_faithfulness(context_text, answer)
        context_precision = await self.evaluate_context_precision(question, chunks)
        context_recall = await self.evaluate_context_recall(chunks, expected_keywords)
        answer_relevancy = await self.evaluate_answer_relevancy(question, answer)
        source_accuracy = await self.evaluate_source_accuracy(chunks, expected_source)

        return {
            "id": test_case.get("id"),
            "question": question,
            "category": test_case.get("category"),
            "answer": answer,
            "metrics": {
                "faithfulness": faithfulness,
                "context_precision": context_precision,
                "context_recall": context_recall,
                "answer_relevancy": answer_relevancy,
                "source_accuracy": source_accuracy,
            },
            "timing": {
                "retrieval_ms": retrieval_ms,
                "total_ms": total_ms,
            },
            "retrieval": {
                "chunks_retrieved": len(chunks),
                "sources": [c["source_file"] for c in chunks],
                "top_similarity": chunks[0]["similarity"] if chunks else 0,
            },
        }

    async def evaluate_dataset(
        self, dataset: list[dict], db: AsyncSession
    ) -> dict:
        """
        Run evaluation across an entire test dataset.
        Returns individual results + aggregate scores.
        """
        results = []
        for test_case in dataset:
            result = await self.evaluate_single(test_case, db)
            results.append(result)

            # Log progress
            scores = {
                m: result["metrics"][m]["score"]
                for m in result["metrics"]
            }
            logger.info(
                "eval_result",
                question_id=result["id"],
                scores=scores,
            )

        # Compute aggregate scores
        metric_names = [
            "faithfulness", "context_precision", "context_recall",
            "answer_relevancy", "source_accuracy",
        ]
        aggregates = {}
        for metric in metric_names:
            scores = [r["metrics"][metric]["score"] for r in results]
            aggregates[metric] = {
                "mean": round(sum(scores) / len(scores), 4) if scores else 0,
                "min": round(min(scores), 4) if scores else 0,
                "max": round(max(scores), 4) if scores else 0,
            }

        # Timing aggregates
        timing = {
            "avg_retrieval_ms": round(
                sum(r["timing"]["retrieval_ms"] for r in results) / len(results)
            ) if results else 0,
            "avg_total_ms": round(
                sum(r["timing"]["total_ms"] for r in results) / len(results)
            ) if results else 0,
        }

        # Category breakdown
        categories = {}
        for result in results:
            cat = result.get("category", "uncategorized")
            if cat not in categories:
                categories[cat] = []
            categories[cat].append(result)

        category_scores = {}
        for cat, cat_results in categories.items():
            category_scores[cat] = {
                "count": len(cat_results),
                "avg_faithfulness": round(
                    sum(r["metrics"]["faithfulness"]["score"] for r in cat_results) / len(cat_results), 4
                ),
                "avg_context_recall": round(
                    sum(r["metrics"]["context_recall"]["score"] for r in cat_results) / len(cat_results), 4
                ),
            }

        return {
            "summary": aggregates,
            "timing": timing,
            "by_category": category_scores,
            "total_questions": len(results),
            "results": results,
        }


def print_report(evaluation: dict):
    """Print a formatted evaluation report to stdout."""
    print(f"\n{'='*60}")
    print(f"  SolAI RAG Evaluation Report")
    print(f"{'='*60}")
    print(f"  Questions evaluated: {evaluation['total_questions']}")
    print(f"  Avg retrieval time:  {evaluation['timing']['avg_retrieval_ms']}ms")
    print(f"  Avg total time:      {evaluation['timing']['avg_total_ms']}ms")
    print()

    print(f"  {'Metric':<25} {'Mean':>8} {'Min':>8} {'Max':>8}")
    print(f"  {'-'*25} {'-'*8} {'-'*8} {'-'*8}")
    for metric, scores in evaluation["summary"].items():
        label = metric.replace("_", " ").title()
        print(f"  {label:<25} {scores['mean']:>8.4f} {scores['min']:>8.4f} {scores['max']:>8.4f}")

    print()
    print(f"  By Category:")
    for cat, stats in evaluation["by_category"].items():
        print(f"    {cat}: {stats['count']} questions, "
              f"faithfulness={stats['avg_faithfulness']:.4f}, "
              f"recall={stats['avg_context_recall']:.4f}")

    print()
    print(f"  Per-Question Results:")
    print(f"  {'ID':<6} {'Category':<12} {'Faith':>8} {'Prec':>8} {'Recall':>8} {'Relev':>8} {'Source':>8}")
    print(f"  {'-'*6} {'-'*12} {'-'*8} {'-'*8} {'-'*8} {'-'*8} {'-'*8}")
    for r in evaluation["results"]:
        m = r["metrics"]
        print(
            f"  {r['id']:<6} {r.get('category', 'n/a'):<12} "
            f"{m['faithfulness']['score']:>8.4f} "
            f"{m['context_precision']['score']:>8.4f} "
            f"{m['context_recall']['score']:>8.4f} "
            f"{m['answer_relevancy']['score']:>8.4f} "
            f"{m['source_accuracy']['score']:>8.4f}"
        )

    print(f"\n{'='*60}\n")


async def main():
    parser = argparse.ArgumentParser(description="Run SolAI RAG evaluation suite")
    parser.add_argument(
        "--dataset", type=str, default="evals/eval_dataset_v1.json",
        help="Path to evaluation dataset JSON",
    )
    parser.add_argument(
        "--output", type=str, default=None,
        help="Path to save results JSON (optional)",
    )
    args = parser.parse_args()

    setup_logging()
    settings = get_settings()

    # Load dataset
    dataset_path = Path(args.dataset)
    if not dataset_path.exists():
        print(f"Error: dataset not found at {dataset_path}")
        return

    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    print(f"Loaded {len(dataset)} test cases from {dataset_path}")

    # Initialize services
    engine = create_async_engine(settings.database_url)
    session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    embedding_service = EmbeddingService()
    vector_store = VectorStore(embedding_service)
    rag_engine = RAGEngine(vector_store)

    evaluator = RAGEvaluator(rag_engine, vector_store, embedding_service)

    # Run evaluation
    async with session_maker() as db:
        print("Running evaluation... (this may take a few minutes)")
        evaluation = await evaluator.evaluate_dataset(dataset, db)

    await engine.dispose()

    # Print report
    print_report(evaluation)

    # Save results
    if args.output:
        output_path = Path(args.output)
        output_path.write_text(json.dumps(evaluation, indent=2), encoding="utf-8")
        print(f"Results saved to {output_path}")
    else:
        # Default save location
        output_path = Path("evals/results_latest.json")
        output_path.write_text(json.dumps(evaluation, indent=2), encoding="utf-8")
        print(f"Results saved to {output_path}")


if __name__ == "__main__":
    asyncio.run(main())
