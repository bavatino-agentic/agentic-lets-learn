"""Executable retrieval and answer evaluation for the RAG pipeline."""

DEFAULT_GOLDEN_SET = [
    {
        "question": "Which languages does text-to-speech support?",
        "answer_contains": ["Vietnamese"],
        "relevant_doc": "text_to_speech",
        "category": "features",
    },
    {
        "question": "Is Google Calendar sync available on the Free plan?",
        "answer_contains": ["Free"],
        "relevant_doc": "integrations",
        "category": "features",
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
