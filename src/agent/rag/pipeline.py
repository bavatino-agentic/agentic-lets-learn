"""Composable end-to-end RAG pipeline."""

import json
import threading

from src.agent.models.llm import get_llm_client, get_model_name
from src.agent.models.semantic import create_encoder, create_reranker
from src.agent.feedback.review import export_approved_corrections
from src.agent.gateway import AIGateway, guard_input
from src.agent.ingestion.sql_tool import DatasetSqlTool
from src.agent.gateway.policy_learning import (
    apply_approved_policy_cases,
    propose_policy_case,
)
from src.agent.rag.documents import dataset_checksum, format_context
from src.agent.rag.edge_cases import short_circuit_question
from src.agent.rag.edge_learning import (
    apply_approved_edge_cases,
    parse_learn_it_command,
    propose_edge_case,
)
from src.agent.rag.generation import confidence_for, generate_answer, validate_answer
from src.agent.rag.indexer import INDEX_FORMAT, load_or_build_index
from src.agent.rag.prompts import load_prompts
from src.agent.rag.retriever import Retriever
from src.agent.settings import (
    COLLECTION_NAME,
    EDGE_CASE_PROPOSALS_FILE,
    EDGE_CASES_FILE,
    FEEDBACK_FILE,
    LEARNED_DOCUMENT,
    POLICY_PROPOSALS_FILE,
    POLICIES_FILE,
)


class RAGPipeline:
    def __init__(self):
        print("Initialising RAG engine...")
        self.encoder = create_encoder()
        self.reranker = create_reranker()
        self.client = get_llm_client()
        self.model = get_model_name()
        self.gateway = AIGateway(self.client, self.model)
        self.dataset_sql = DatasetSqlTool()
        self.system_prompt, self.user_template = load_prompts()
        self.chunks, self.database, self.collection = load_or_build_index(self.encoder)
        self.retriever = Retriever(
            self.collection, self.encoder, self.reranker, self.chunks
        )
        self.index_checksum = f"{dataset_checksum()}:{COLLECTION_NAME}:v{INDEX_FORMAT}"
        self.refresh_lock = threading.Lock()
        print(f"RAG engine ready — {len(self.chunks)} chunks, model: {self.model}")

    def refresh_knowledge(self) -> None:
        with self.refresh_lock:
            export_approved_corrections(FEEDBACK_FILE, LEARNED_DOCUMENT)
            self.system_prompt, self.user_template = load_prompts()
            current_checksum = (
                f"{dataset_checksum()}:{COLLECTION_NAME}:v{INDEX_FORMAT}"
            )
            if current_checksum == self.index_checksum:
                return

            self.chunks, self.database, self.collection = load_or_build_index(self.encoder)
            self.retriever = Retriever(
                self.collection,
                self.encoder,
                self.reranker,
                self.chunks,
            )
            self.index_checksum = current_checksum

    def retrieve(self, query: str, category: str | None = None) -> list[dict]:
        self.refresh_knowledge()
        return self.retriever.retrieve(query, category)

    def query(self, question: str, category: str | None = None) -> dict:
        apply_approved_policy_cases(POLICY_PROPOSALS_FILE, POLICIES_FILE)
        apply_approved_edge_cases(EDGE_CASE_PROPOSALS_FILE, EDGE_CASES_FILE)
        moderation = guard_input(question)
        if moderation:
            return moderation
        learn_request = parse_learn_it_command(question)
        if learn_request:
            return self._learn_suggested_edge_case(learn_request)
        sql_answer = self.dataset_sql.answer(question)
        if sql_answer:
            return sql_answer
        instant_response = short_circuit_question(question)
        if instant_response:
            return instant_response

        retrieved = self.retrieve(question, category)
        if not retrieved:
            threading.Thread(
                target=self._learn_unmatched_input,
                args=(question,),
                daemon=True,
            ).start()
            return {
                "answer": (
                    "I couldn't find a clear match in the Let's Talk memory or data platform. "
                    "Try asking about a feature, plan, integration, or "
                    "troubleshooting issue, or rephrase your question."
                ),
                "sources": [],
                "ok": False,
                "confidence": 0.0,
            }

        sources = [chunk["meta"]["doc_id"] for chunk in retrieved]
        messages = [
            {
                "role": "system",
                "content": self.system_prompt.format(product_name="Let's Talk"),
            },
            {
                "role": "user",
                "content": self.user_template.format(
                    context=format_context(retrieved),
                    question=question,
                ),
            },
        ]
        answer = generate_answer(self.gateway, messages, sources)
        ok = validate_answer(answer, sources)
        return {
            "answer": answer,
            "sources": sources,
            "ok": ok,
            "confidence": confidence_for(ok, len(retrieved)),
        }

    def _learn_suggested_edge_case(self, suggestion: dict) -> dict:
        try:
            queued = propose_edge_case(
                self.gateway,
                suggestion["phrase"],
                EDGE_CASE_PROPOSALS_FILE,
                suggestion["answer"],
            )
        except (json.JSONDecodeError, ValueError) as exc:
            from src.agent.issue_logging import get_issue_logger

            get_issue_logger().error(
                "Suggested edge-case learning failed: %s",
                type(exc).__name__,
            )
            queued = False
        applied = apply_approved_edge_cases(
            EDGE_CASE_PROPOSALS_FILE, EDGE_CASES_FILE
        ) if queued else 0
        if applied:
            return {
                "answer": (
                    f'I learned "{suggestion["phrase"]}" and will use it in future '
                    "conversations."
                ),
                "sources": [],
                "ok": True,
                "confidence": 1.0,
                "fast_path": True,
            }
        return {
            "answer": (
                "I couldn't learn that phrase safely. Please suggest a short "
                "conversational phrase and an appropriate response."
            ),
            "sources": [],
            "ok": False,
            "confidence": 0.0,
            "fast_path": True,
        }

    def _learn_unmatched_input(self, question: str) -> None:
        try:
            if not propose_policy_case(self.gateway, question, POLICY_PROPOSALS_FILE):
                propose_edge_case(
                    self.gateway,
                    question,
                    EDGE_CASE_PROPOSALS_FILE,
                )
        except Exception as exc:
            from src.agent.issue_logging import get_issue_logger

            get_issue_logger().error(
                "Background input learning failed: %s",
                type(exc).__name__,
            )
