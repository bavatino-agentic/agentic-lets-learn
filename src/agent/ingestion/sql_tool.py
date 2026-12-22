"""Allowlisted SQL tool for aggregate questions about manual dataset uploads."""

import re
import sqlite3
from contextlib import closing
from pathlib import Path

from src.agent.settings import UPLOAD_DB_PATH


class DatasetSqlTool:
    """Answer a small operational vocabulary without executing model-written SQL."""

    def __init__(self, database_path: Path = UPLOAD_DB_PATH):
        self.database_path = Path(database_path)

    def answer(self, question: str) -> dict | None:
        normalized = re.sub(r"\s+", " ", question.strip()).casefold()
        if not self.database_path.exists():
            return None
        if re.search(r"\bhow many\b.*\bpending\b.*\b(upload|import|document|record)", normalized):
            return self._count_answer(
                "SELECT COUNT(*) FROM dataset_imports WHERE status = 'pending'",
                "pending dataset uploads",
            )
        if re.search(r"\bhow many\b.*\bapproved\b.*\b(document|dataset|record)", normalized):
            return self._count_answer(
                "SELECT COUNT(*) FROM approved_dataset_records",
                "approved dataset records",
            )
        if re.search(r"\bhow many\b.*\brejected\b.*\b(upload|import|document|record)", normalized):
            return self._count_answer(
                "SELECT COUNT(*) FROM dataset_imports WHERE status = 'rejected'",
                "rejected dataset uploads",
            )
        return None

    def _count_answer(self, query: str, label: str) -> dict:
        with closing(sqlite3.connect(self.database_path, timeout=10)) as connection:
            count = connection.execute(query).fetchone()[0]
        return {
            "answer": (
                f"There {'is' if count == 1 else 'are'} {count} {label}.\n\n"
                "Source: [manual_upload_registry]"
            ),
            "sources": ["manual_upload_registry"],
            "ok": True,
            "confidence": 1.0,
            "fast_path": True,
        }
