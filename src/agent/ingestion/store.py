"""Persistent review workflow for manually uploaded dataset records."""

import hashlib
import json
import os
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from src.agent.ingestion.ocr import ExtractedDatasetDocument
from src.agent.settings import (
    DATASET_DIR,
    UPLOAD_AUDIT_FILE,
    UPLOAD_DB_PATH,
    UPLOAD_DIR,
)


class ManualUploadStore:
    def __init__(
        self,
        database_path: Path = UPLOAD_DB_PATH,
        upload_dir: Path = UPLOAD_DIR,
        dataset_dir: Path = DATASET_DIR,
        audit_file: Path = UPLOAD_AUDIT_FILE,
    ):
        self.database_path = Path(database_path)
        self.upload_dir = Path(upload_dir)
        self.dataset_dir = Path(dataset_dir)
        self.audit_file = Path(audit_file)
        self.initialize()

    def initialize(self) -> None:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS dataset_imports (
                    id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    original_path TEXT NOT NULL,
                    content_sha256 TEXT NOT NULL,
                    record_key TEXT NOT NULL,
                    extracted_json TEXT NOT NULL,
                    current_json TEXT,
                    changes_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    reviewed_at TEXT,
                    reviewer TEXT,
                    review_reason TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_dataset_imports_status
                    ON dataset_imports(status);
                CREATE TABLE IF NOT EXISTS approved_dataset_records (
                    record_key TEXT PRIMARY KEY,
                    document_json TEXT NOT NULL,
                    output_path TEXT NOT NULL,
                    approved_at TEXT NOT NULL,
                    approved_by TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS upload_audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    import_id TEXT NOT NULL,
                    event TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            self._migrate_approved_filenames(connection)

    def create_import(
        self,
        filename: str,
        content: bytes,
        document: ExtractedDatasetDocument,
    ) -> dict:
        import_id = uuid.uuid4().hex
        safe_name = self._safe_filename(filename)
        target_dir = self.upload_dir / import_id
        target_dir.mkdir(parents=True, exist_ok=False)
        original_path = target_dir / safe_name
        original_path.write_bytes(content)
        extracted = document.model_dump(mode="json")

        with self._connect() as connection:
            row = connection.execute(
                "SELECT document_json FROM approved_dataset_records WHERE record_key = ?",
                (document.record_key,),
            ).fetchone()
            current = json.loads(row["document_json"]) if row else None
            changes = diff_records(current, extracted)
            created_at = _utc_now()
            connection.execute(
                """
                INSERT INTO dataset_imports (
                    id, filename, original_path, content_sha256, record_key,
                    extracted_json, current_json, changes_json, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    import_id,
                    safe_name,
                    str(original_path),
                    hashlib.sha256(content).hexdigest(),
                    document.record_key,
                    json.dumps(extracted, ensure_ascii=False),
                    json.dumps(current, ensure_ascii=False) if current else None,
                    json.dumps(changes, ensure_ascii=False),
                    created_at,
                ),
            )
            self._audit_locked(
                connection,
                import_id,
                "extracted",
                "system",
                {
                    "record_key": document.record_key,
                    "content_sha256": hashlib.sha256(content).hexdigest(),
                    "change_count": len(changes),
                },
            )
        return self.get_import(import_id)

    def list_imports(self, status: str | None = None) -> list[dict]:
        query = "SELECT * FROM dataset_imports"
        params: tuple = ()
        if status:
            query += " WHERE status = ?"
            params = (status,)
        query += " ORDER BY created_at DESC"
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [self._serialize_import(row) for row in rows]

    def get_import(self, import_id: str) -> dict | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM dataset_imports WHERE id = ?", (import_id,)
            ).fetchone()
        return self._serialize_import(row) if row else None

    def review(
        self,
        import_id: str,
        decision: str,
        reviewer: str,
        reason: str = "",
    ) -> dict:
        if decision not in {"approve", "reject"}:
            raise ValueError("decision must be approve or reject")
        reviewer = re.sub(r"\s+", " ", reviewer).strip()
        if not reviewer:
            raise ValueError("reviewer is required")

        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM dataset_imports WHERE id = ?", (import_id,)
            ).fetchone()
            if not row:
                raise KeyError(import_id)
            if row["status"] != "pending":
                matching_decision = (
                    decision == "approve" and row["status"] == "approved"
                ) or (decision == "reject" and row["status"] == "rejected")
                if matching_decision:
                    return self._serialize_import(row)
                raise ValueError(f"Import is already {row['status']}")

            reviewed_at = _utc_now()
            output_path = None
            if decision == "approve":
                document = json.loads(row["extracted_json"])
                previous = connection.execute(
                    "SELECT output_path FROM approved_dataset_records WHERE record_key = ?",
                    (row["record_key"],),
                ).fetchone()
                output_path = self._dataset_output_path(document, row["filename"])
                previous_path = (
                    self._inside_dataset(Path(previous["output_path"]))
                    if previous
                    else None
                )
                conflicting_record = connection.execute(
                    """
                    SELECT record_key FROM approved_dataset_records
                    WHERE output_path = ? AND record_key != ?
                    """,
                    (str(output_path), row["record_key"]),
                ).fetchone()
                if conflicting_record or (
                    output_path.exists()
                    and (previous_path is None or previous_path != output_path.resolve())
                ):
                    raise ValueError(
                        f"Dataset filename already exists: {output_path.name}"
                    )
                self._write_dataset_document(document, output_path)
                if previous_path and previous_path != output_path.resolve():
                    old_path = previous_path
                    if old_path.exists():
                        old_path.unlink()
                connection.execute(
                    """
                    INSERT INTO approved_dataset_records (
                        record_key, document_json, output_path, approved_at, approved_by
                    ) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(record_key) DO UPDATE SET
                        document_json = excluded.document_json,
                        output_path = excluded.output_path,
                        approved_at = excluded.approved_at,
                        approved_by = excluded.approved_by
                    """,
                    (
                        row["record_key"],
                        json.dumps(document, ensure_ascii=False),
                        str(output_path),
                        reviewed_at,
                        reviewer,
                    ),
                )

            status = "approved" if decision == "approve" else "rejected"
            connection.execute(
                """
                UPDATE dataset_imports
                SET status = ?, reviewed_at = ?, reviewer = ?, review_reason = ?
                WHERE id = ?
                """,
                (status, reviewed_at, reviewer, reason.strip(), import_id),
            )
            self._audit_locked(
                connection,
                import_id,
                status,
                reviewer,
                {
                    "record_key": row["record_key"],
                    "reason": reason.strip(),
                    "output_path": str(output_path) if output_path else None,
                },
            )
        return self.get_import(import_id)

    def list_audit_events(self, limit: int = 100) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM upload_audit ORDER BY id DESC LIMIT ?",
                (min(max(limit, 1), 500),),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "import_id": row["import_id"],
                "event": row["event"],
                "actor": row["actor"],
                "details": json.loads(row["details_json"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def metrics(self) -> dict:
        with self._connect() as connection:
            counts = dict(
                connection.execute(
                    """
                    SELECT status, COUNT(*) AS count
                    FROM dataset_imports
                    GROUP BY status
                    """
                ).fetchall()
            )
            approved = connection.execute(
                "SELECT COUNT(*) FROM approved_dataset_records"
            ).fetchone()[0]
        return {
            "approved_records": approved,
            "pending": counts.get("pending", 0),
            "approved_imports": counts.get("approved", 0),
            "rejected_imports": counts.get("rejected", 0),
        }

    def _dataset_output_path(self, document: dict, source_filename: str) -> Path:
        category = _safe_slug(document["category"])
        if not category:
            raise ValueError("category must contain letters or digits")
        source_stem = Path(self._safe_filename(source_filename)).stem
        filename = f"{source_stem or 'upload'}.txt"
        output_dir = self.dataset_dir / "upload" / category
        output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir / filename

    def _migrate_approved_filenames(self, connection: sqlite3.Connection) -> None:
        approved_records = connection.execute(
            "SELECT record_key, document_json, output_path "
            "FROM approved_dataset_records"
        ).fetchall()
        for approved in approved_records:
            import_row = connection.execute(
                """
                SELECT filename
                FROM dataset_imports
                WHERE record_key = ? AND status = 'approved'
                ORDER BY reviewed_at DESC
                LIMIT 1
                """,
                (approved["record_key"],),
            ).fetchone()
            if not import_row:
                continue

            try:
                current_path = self._inside_dataset(Path(approved["output_path"]))
            except ValueError:
                # The database may have been moved from another checkout or machine.
                # Treat an old absolute path as missing and repair it to the
                # equivalent path in the current dataset directory.
                current_path = None
            document = json.loads(approved["document_json"])
            expected_path = self._dataset_output_path(
                document, import_row["filename"]
            )
            if current_path is not None and current_path == expected_path.resolve():
                continue
            if current_path is None or not current_path.exists():
                connection.execute(
                    """
                    UPDATE approved_dataset_records
                    SET output_path = ?
                    WHERE record_key = ?
                    """,
                    (str(expected_path), approved["record_key"]),
                )
                continue
            if expected_path.exists():
                raise ValueError(
                    f"Dataset filename already exists: {expected_path.name}"
                )

            os.replace(current_path, expected_path)
            connection.execute(
                """
                UPDATE approved_dataset_records
                SET output_path = ?
                WHERE record_key = ?
                """,
                (str(expected_path), approved["record_key"]),
            )

    @staticmethod
    def _write_dataset_document(document: dict, output_path: Path) -> Path:
        content = render_dataset_document(document)
        temporary = output_path.with_suffix(".tmp")
        temporary.write_text(content, encoding="utf-8")
        os.replace(temporary, output_path)
        return output_path

    def _audit_locked(
        self,
        connection: sqlite3.Connection,
        import_id: str,
        event: str,
        actor: str,
        details: dict,
    ) -> None:
        created_at = _utc_now()
        connection.execute(
            """
            INSERT INTO upload_audit (
                import_id, event, actor, details_json, created_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (import_id, event, actor, json.dumps(details, ensure_ascii=False), created_at),
        )
        self.audit_file.parent.mkdir(parents=True, exist_ok=True)
        with self.audit_file.open("a", encoding="utf-8") as output:
            output.write(
                json.dumps(
                    {
                        "import_id": import_id,
                        "event": event,
                        "actor": actor,
                        "details": details,
                        "created_at": created_at,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )

    def _serialize_import(self, row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "filename": row["filename"],
            "content_sha256": row["content_sha256"],
            "record_key": row["record_key"],
            "extracted": json.loads(row["extracted_json"]),
            "current": json.loads(row["current_json"]) if row["current_json"] else None,
            "changes": json.loads(row["changes_json"]),
            "status": row["status"],
            "created_at": row["created_at"],
            "reviewed_at": row["reviewed_at"],
            "reviewer": row["reviewer"],
            "review_reason": row["review_reason"],
        }

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _inside_dataset(self, path: Path) -> Path:
        resolved = path.resolve()
        root = self.dataset_dir.resolve()
        if resolved.parent == root or root in resolved.parents:
            return resolved
        raise ValueError("Stored dataset path is outside the dataset directory.")

    @staticmethod
    def _safe_filename(filename: str) -> str:
        candidate = Path(filename).name
        cleaned = re.sub(r"[^A-Za-z0-9._ -]+", "_", candidate).strip(" .")
        return cleaned[:180] or "upload"


def diff_records(current: dict | None, proposed: dict) -> list[dict]:
    if current is None:
        return [
            {"field": field, "before": None, "after": value}
            for field, value in proposed.items()
            if value not in (None, "", [])
        ]

    differences = []
    for field in ("record_key", "title", "category", "effective_date", "summary"):
        if current.get(field) != proposed.get(field):
            differences.append(
                {
                    "field": field,
                    "before": current.get(field),
                    "after": proposed.get(field),
                }
            )
    current_sections = {
        section.get("heading"): section.get("content", "")
        for section in current.get("sections", [])
    }
    proposed_sections = {
        section.get("heading"): section.get("content", "")
        for section in proposed.get("sections", [])
    }
    for heading in sorted(current_sections.keys() | proposed_sections.keys()):
        if current_sections.get(heading) != proposed_sections.get(heading):
            differences.append(
                {
                    "field": f"sections.{heading}",
                    "before": current_sections.get(heading),
                    "after": proposed_sections.get(heading),
                }
            )
    if current.get("qa_pairs", []) != proposed.get("qa_pairs", []):
        differences.append(
            {
                "field": "qa_pairs",
                "before": current.get("qa_pairs", []),
                "after": proposed.get("qa_pairs", []),
            }
        )
    return differences


def render_dataset_document(document: dict) -> str:
    lines = [f"# {document['title']}"]
    lines.extend(
        [
            "",
            f"Record: {document['record_key']}",
            f"Category: {document['category']}",
        ]
    )
    if document.get("effective_date"):
        lines.append(f"Effective date: {document['effective_date']}")
    if document.get("summary"):
        lines.extend(["", "## Summary", document["summary"]])
    for section in document.get("sections", []):
        lines.extend(["", f"## {section['heading']}", section["content"]])
    if document.get("qa_pairs"):
        lines.extend(["", "## Questions and answers"])
        for pair in document["qa_pairs"]:
            lines.extend(["", f"Q: {pair['question']}", f"A: {pair['answer']}"])
    return "\n".join(lines).strip() + "\n"


def _safe_slug(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", value).strip("-").casefold()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()
