"""Composable end-to-end RAG pipeline."""

import json
import re
import threading
from pathlib import Path

from src.agent.models.llm import get_llm_client, get_model_name
from src.agent.models.semantic import create_encoder, create_reranker
from src.agent.feedback.review import export_approved_corrections
from src.agent.gateway import AIGateway, guard_input
from src.agent.ingestion import ManualUploadStore, parse_open_file_command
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


_OPTION_LINE_PATTERN = re.compile(
    r"^\s*(?:[-*•]\s*)?Option:\s*(.+?)\s*$", re.IGNORECASE
)


def _extract_clarification_options(answer: str) -> tuple[str, list[dict]]:
    options: list[dict] = []
    seen: set[str] = set()
    kept_lines: list[str] = []
    for line in (answer or "").splitlines():
        match = _OPTION_LINE_PATTERN.match(line)
        if not match:
            kept_lines.append(line)
            continue
        option_text = match.group(1).strip()
        key = option_text.casefold()
        if option_text and key not in seen:
            seen.add(key)
            options.append({"label": option_text, "question": option_text})
    if len(options) < 2:
        return answer, []
    clean_answer = re.sub(r"\n{3,}", "\n\n", "\n".join(kept_lines)).strip()
    return clean_answer, options[:6]


class RAGPipeline:
    def __init__(self):
        print("Initialising RAG engine...")
        self.encoder = create_encoder()
        self.reranker = create_reranker()
        self.client = get_llm_client()
        self.model = get_model_name()
        self.gateway = AIGateway(self.client, self.model)
        self.dataset_sql = DatasetSqlTool()
        self.upload_store = ManualUploadStore()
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
        disambiguation = self._disambiguate_open_command(question)
        if disambiguation:
            return disambiguation
        instant_response = short_circuit_question(question)
        if instant_response:
            return instant_response

        retrieved = self._retrieve_for_open_command(question) or self.retrieve(
            question, category
        )
        if not retrieved:
            threading.Thread(
                target=self._learn_unmatched_input,
                args=(question,),
                daemon=True,
            ).start()
            return {
                "answer": (
                    "I don't have enough information in the Let's Learn knowledge base or "
                    "uploaded documents to answer that. Try rephrasing your question, "
                    "adding more detail, or uploading the relevant document."
                ),
                "sources": [],
                "ok": False,
                "confidence": 0.0,
            }

        sources = [chunk["meta"]["doc_id"] for chunk in retrieved]
        messages = [
            {
                "role": "system",
                "content": self.system_prompt.format(product_name="Let's Learn"),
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
        clean_answer, clarification_options = _extract_clarification_options(answer)
        if clarification_options:
            return {
                "answer": clean_answer,
                "sources": [],
                "source_links": {},
                "clarification_options": clarification_options,
                "ok": True,
                "confidence": 1.0,
                "fast_path": True,
            }
        ok = validate_answer(answer, sources)
        return {
            "answer": answer,
            "sources": sources,
            "source_links": self._resolve_source_links(sources),
            "ok": ok,
            "confidence": confidence_for(ok, len(retrieved)),
        }

    def _resolve_source_links(self, sources: list[str]) -> dict[str, dict]:
        links: dict[str, dict] = {}
        seen: set[str] = set()
        for doc_id in sources:
            if not isinstance(doc_id, str) or doc_id in seen:
                continue
            seen.add(doc_id)
            matched = self.upload_store.find_uploaded_file(doc_id)
            if not matched:
                continue
            links[doc_id] = {
                "import_id": matched["import_id"],
                "filename": matched["filename"],
                "record_key": matched["record_key"],
                "title": matched["title"],
                "media_type": matched["media_type"],
                "url": matched["url"],
            }
        return links

    def _disambiguate_open_command(self, question: str) -> dict | None:
        parsed = parse_open_file_command(question)
        if parsed is None:
            return None
        target, _ = parsed
        matches = self.upload_store.find_uploaded_files(target)
        if len(matches) <= 1:
            return None
        options: list[dict] = []
        for item in matches[:6]:
            filename = item["filename"]
            stem = Path(filename).stem
            title = (item.get("title") or stem).strip()
            record_key = (item.get("record_key") or "").strip()
            if (
                record_key
                and record_key.casefold() != title.casefold()
                and record_key.casefold() != stem.casefold()
            ):
                label = f"{record_key} — {title} ({filename})"
            else:
                label = f"{title} ({filename})"
            options.append(
                {
                    "label": label,
                    "question": f"Open {filename}",
                    "category": item.get("category") or None,
                }
            )
        return {
            "answer": (
                f'I found multiple documents matching "{target}". '
                "Which one would you like to open?"
            ),
            "sources": [],
            "source_links": {},
            "clarification_options": options,
            "ok": True,
            "confidence": 1.0,
            "fast_path": True,
        }

    def _retrieve_for_open_command(self, question: str) -> list[dict] | None:
        parsed = parse_open_file_command(question)
        if parsed is None:
            return None
        target, _ = parsed
        matches = self.upload_store.find_uploaded_files(target)
        if len(matches) != 1:
            return None
        matched = matches[0]
        self.refresh_knowledge()
        target_stem = Path(matched["filename"]).stem.casefold()
        doc_chunks = sorted(
            (
                chunk
                for chunk in self.chunks
                if chunk.get("doc_id", "").casefold() == target_stem
            ),
            key=lambda chunk: chunk.get("chunk_idx", 0),
        )
        if not doc_chunks:
            return None
        return [
            {
                "text": chunk["text"],
                "meta": {
                    "doc_id": chunk["doc_id"],
                    "category": chunk.get("category", ""),
                    "section": chunk.get("section", "document"),
                },
            }
            for chunk in doc_chunks
        ]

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
