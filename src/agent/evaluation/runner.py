"""Executable retrieval and answer evaluation for the RAG pipeline."""

DEFAULT_GOLDEN_SET = [
    {
        "question": "How many projects on the free tier?",
        "answer_contains": ["3 active projects"],
        "relevant_doc": "free_tier_limits",
        "category": "pricing",
    },
    {
        "question": "Does the free tier include Jira integration?",
        "answer_contains": ["Pro or Enterprise"],
        "relevant_doc": "free_tier_limits",
        "category": "pricing",
    },
]


def evaluate_retrieval(engine, golden_set: list[dict]) -> dict:
    misses = []
    hits = 0
    for case in golden_set:
        chunks = engine.retrieve(case["question"], case.get("category"))
        retrieved_ids = [chunk["meta"]["doc_id"] for chunk in chunks]
        if any(case["relevant_doc"] in doc_id for doc_id in retrieved_ids):
            hits += 1
        else:
            misses.append(case["question"])
    precision = round(hits / len(golden_set), 3) if golden_set else 0.0
    return {"precision": precision, "misses": misses}


def evaluate_correctness(engine, golden_set: list[dict]) -> dict:
    failures = []
    hits = 0
    for case in golden_set:
        result = engine.query(case["question"], case.get("category"))
        if any(
            phrase.casefold() in result["answer"].casefold()
            for phrase in case["answer_contains"]
        ):
            hits += 1
        else:
            failures.append(
                {
                    "question": case["question"],
                    "expected": case["answer_contains"],
                    "answer": result["answer"],
                }
            )
    correctness = round(hits / len(golden_set), 3) if golden_set else 0.0
    return {"correctness": correctness, "failures": failures}


if __name__ == "__main__":
    from src.agent.rag_engine import get_engine

    engine = get_engine()
    print(evaluate_retrieval(engine, DEFAULT_GOLDEN_SET))
    print(evaluate_correctness(engine, DEFAULT_GOLDEN_SET))
