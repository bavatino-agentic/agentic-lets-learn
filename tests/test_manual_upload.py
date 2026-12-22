import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.agent.ingestion.ocr import extract_dataset_document
from src.agent.ingestion.store import ManualUploadStore, diff_records
from src.agent.ingestion.sql_tool import DatasetSqlTool
from src.agent.rag.documents import _sectioned_document


class ManualUploadOCRTests(unittest.TestCase):
    def test_text_extraction_uses_structured_output_and_selected_category(self):
        payload = {
            "record_key": "HR-42",
            "title": "Leave Policy",
            "category": "wrong-category",
            "effective_date": "2026-01-01",
            "summary": "Annual leave rules.",
            "sections": [
                {"heading": "Entitlement", "content": "Employees receive 20 days."}
            ],
            "qa_pairs": [
                {
                    "question": "How many leave days are available?",
                    "answer": "Twenty days.",
                }
            ],
        }
        response = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=json.dumps(payload))
                )
            ]
        )
        gateway = Mock()
        gateway.complete.return_value = response

        document = extract_dataset_document(
            gateway,
            "leave-policy.txt",
            "text/plain",
            b"# Leave Policy\nEmployees receive 20 days.",
            "hr",
        )

        self.assertEqual(document.record_key, "HR-42")
        self.assertEqual(document.category, "hr")
        request = gateway.complete.call_args.kwargs
        self.assertEqual(
            request["response_format"]["json_schema"]["name"], "dataset_document"
        )
        self.assertIn("Leave Policy", request["messages"][1]["content"])
        self.assertIn("immutable source metadata", request["messages"][1]["content"])
        self.assertIn(
            "Preserve the uploaded filename exactly",
            request["messages"][0]["content"],
        )

    def test_image_extraction_sends_inline_vision_payload(self):
        payload = {
            "record_key": "IMG-1",
            "title": "Scanned policy",
            "category": "hr",
            "effective_date": None,
            "summary": "",
            "sections": [{"heading": "Policy", "content": "Do not share secrets."}],
            "qa_pairs": [],
        }
        gateway = Mock()
        gateway.complete.return_value = SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))
            ]
        )

        extract_dataset_document(
            gateway, "scan.png", "image/png", b"\x89PNG", "hr"
        )

        content = gateway.complete.call_args.kwargs["messages"][1]["content"]
        self.assertEqual(content[1]["type"], "image_url")
        self.assertTrue(
            content[1]["image_url"]["url"].startswith("data:image/png;base64,")
        )


class ManualUploadStoreTests(unittest.TestCase):
    def test_review_matches_record_reports_field_changes_and_promotes_document(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ManualUploadStore(
                root / "uploads.sqlite3",
                root / "uploads",
                root / "dataset",
                root / "audit.jsonl",
            )
            original = self._document("Employees receive 20 days.")
            first = store.create_import(
                "leave-policy.png", b"first-file", original
            )
            approved = store.review(
                first["id"], "approve", "HR-001", "Verified against policy"
            )
            self.assertEqual(approved["status"], "approved")
            self.assertIn(
                "20 days",
                (
                    root / "dataset" / "upload" / "hr" / "leave-policy.txt"
                ).read_text(encoding="utf-8"),
            )

            changed = self._document("Employees receive 25 days.")
            second = store.create_import("leave-policy-v2.png", b"second-file", changed)

            self.assertTrue(
                any(
                    change["field"] == "sections.Entitlement"
                    and change["before"] == "Employees receive 20 days."
                    and change["after"] == "Employees receive 25 days."
                    for change in second["changes"]
                )
            )
            updated = store.review(second["id"], "approve", "HR-002")
            self.assertEqual(updated["status"], "approved")
            promoted = list((root / "dataset" / "upload" / "hr").glob("*.txt"))
            self.assertEqual(len(promoted), 1)
            self.assertEqual(promoted[0].name, "leave-policy-v2.txt")
            self.assertIn("25 days", promoted[0].read_text(encoding="utf-8"))
            self.assertEqual(store.metrics()["approved_records"], 1)
            self.assertEqual(len(store.list_audit_events()), 4)
            self.assertTrue((root / "audit.jsonl").exists())

            repeated = store.review(first["id"], "approve", "HR-003")
            self.assertEqual(repeated["status"], "approved")
            self.assertEqual(len(store.list_audit_events()), 4)

    def test_review_rejects_dataset_filename_collision(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ManualUploadStore(
                root / "uploads.sqlite3",
                root / "uploads",
                root / "dataset",
                root / "audit.jsonl",
            )
            first = store.create_import(
                "policy.pdf", b"first-file", self._document("First policy.")
            )
            store.review(first["id"], "approve", "HR-001")

            second_document = self._document("Second policy.")
            second_document.record_key = "HR-43"
            second = store.create_import("policy.png", b"second-file", second_document)

            with self.assertRaisesRegex(ValueError, "Dataset filename already exists"):
                store.review(second["id"], "approve", "HR-002")

            self.assertIn(
                "First policy.",
                (root / "dataset" / "upload" / "hr" / "policy.txt").read_text(
                    encoding="utf-8"
                ),
            )

    def test_initialize_migrates_legacy_approved_filename(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = (
                root / "uploads.sqlite3",
                root / "uploads",
                root / "dataset",
                root / "audit.jsonl",
            )
            store = ManualUploadStore(*paths)
            staged = store.create_import(
                "Company Profile.pdf",
                b"company-profile",
                self._document("Company profile."),
            )
            store.review(staged["id"], "approve", "HR-001")

            legacy_path = root / "dataset" / "hr" / "hr-42-legacy123.txt"
            legacy_path.parent.mkdir(parents=True)
            os.replace(
                root / "dataset" / "upload" / "hr" / "Company Profile.txt",
                legacy_path,
            )
            connection = sqlite3.connect(paths[0])
            try:
                connection.execute(
                    """
                    UPDATE approved_dataset_records
                    SET output_path = ?
                    WHERE record_key = ?
                    """,
                    (str(legacy_path), "HR-42"),
                )
                connection.commit()
            finally:
                connection.close()

            ManualUploadStore(*paths)

            migrated_path = (
                root / "dataset" / "upload" / "hr" / "Company Profile.txt"
            )
            self.assertTrue(migrated_path.exists())
            self.assertFalse(legacy_path.exists())
            connection = sqlite3.connect(paths[0])
            try:
                stored_path = connection.execute(
                    "SELECT output_path FROM approved_dataset_records "
                    "WHERE record_key = ?",
                    ("HR-42",),
                ).fetchone()[0]
            finally:
                connection.close()
            self.assertEqual(stored_path, str(migrated_path))

            connection = sqlite3.connect(paths[0])
            try:
                missing_path = root / "dataset" / "hr" / "missing.txt"
                connection.execute(
                    """
                    UPDATE approved_dataset_records
                    SET output_path = ?
                    WHERE record_key = ?
                    """,
                    (str(missing_path), "HR-42"),
                )
                connection.commit()
            finally:
                connection.close()

            ManualUploadStore(*paths)
            connection = sqlite3.connect(paths[0])
            try:
                repaired_path = connection.execute(
                    "SELECT output_path FROM approved_dataset_records "
                    "WHERE record_key = ?",
                    ("HR-42",),
                ).fetchone()[0]
            finally:
                connection.close()
            self.assertEqual(repaired_path, str(migrated_path))

            stale_project_path = root.parent / "old-project" / "data" / "dataset" / "upload" / "hr" / "Company Profile.txt"
            connection = sqlite3.connect(paths[0])
            try:
                connection.execute(
                    """
                    UPDATE approved_dataset_records
                    SET output_path = ?
                    WHERE record_key = ?
                    """,
                    (str(stale_project_path), "HR-42"),
                )
                connection.commit()
            finally:
                connection.close()

            ManualUploadStore(*paths)
            connection = sqlite3.connect(paths[0])
            try:
                repaired_path = connection.execute(
                    "SELECT output_path FROM approved_dataset_records "
                    "WHERE record_key = ?",
                    ("HR-42",),
                ).fetchone()[0]
            finally:
                connection.close()
            self.assertEqual(repaired_path, str(migrated_path))

    def test_sql_tool_only_answers_allowlisted_operational_questions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ManualUploadStore(
                root / "uploads.sqlite3",
                root / "uploads",
                root / "dataset",
                root / "audit.jsonl",
            )
            store.create_import(
                "pending.txt", b"pending", self._document("Pending policy")
            )
            tool = DatasetSqlTool(root / "uploads.sqlite3")

            result = tool.answer("How many pending dataset uploads are there?")

            self.assertEqual(result["confidence"], 1.0)
            self.assertIn("1 pending dataset uploads", result["answer"])
            self.assertIsNone(tool.answer("SELECT * FROM dataset_imports"))

    def test_section_diff_marks_added_and_removed_fields(self):
        current = {
            "sections": [
                {"heading": "Old", "content": "old"},
                {"heading": "Same", "content": "same"},
            ],
            "qa_pairs": [],
        }
        proposed = {
            "sections": [
                {"heading": "New", "content": "new"},
                {"heading": "Same", "content": "same"},
            ],
            "qa_pairs": [],
        }

        fields = {change["field"] for change in diff_records(current, proposed)}

        self.assertEqual(fields, {"sections.New", "sections.Old"})

    @staticmethod
    def _document(content):
        from src.agent.ingestion.ocr import ExtractedDatasetDocument

        return ExtractedDatasetDocument.model_validate(
            {
                "record_key": "HR-42",
                "title": "Leave Policy",
                "category": "hr",
                "effective_date": "2026-01-01",
                "summary": "Annual leave rules.",
                "sections": [
                    {"heading": "Entitlement", "content": content}
                ],
                "qa_pairs": [],
            }
        )


class SectionAwareChunkTests(unittest.TestCase):
    def test_markdown_headings_are_preserved_as_section_boundaries(self):
        sections = _sectioned_document(
            "# Leave Policy\nRecord: HR-42\n## Entitlement\nTwenty days.\n"
            "## Carryover\nFive days maximum."
        )

        self.assertEqual(
            sections,
            [
                ("Leave Policy", "Leave Policy\nRecord: HR-42"),
                ("Entitlement", "Entitlement\nTwenty days."),
                ("Carryover", "Carryover\nFive days maximum."),
            ],
        )


class UploadReviewQueueTests(unittest.TestCase):
    @staticmethod
    def _sample_imports():
        return [
            {
                "id": "imp-1",
                "created_at": "2026-12-22T10:00:00Z",
                "extracted": {
                    "title": "Older Policy",
                    "category": "hr",
                    "summary": "Old summary.",
                    "sections": [],
                },
            },
            {
                "id": "imp-2",
                "created_at": "2026-12-22T11:00:00Z",
                "extracted": {
                    "title": "Latest Policy",
                    "category": "hr",
                    "summary": "Latest summary.",
                    "sections": [],
                },
            },
        ]

    @staticmethod
    def _run_review_app():
        from src.frontend.components.upload import render_upload_popup

        render_upload_popup()

    def _assert_clears_extracted_record(self, button_label: str):
        from streamlit.testing.v1 import AppTest

        app = AppTest.from_function(self._run_review_app)
        app.session_state["pending_dataset_imports"] = self._sample_imports()
        app.session_state["chat_upload_results"] = [{"filename": "latest.txt", "changes": []}]
        app.run()

        self.assertTrue(
            any(exp.label == "Extracted record" for exp in app.expander)
        )
        app.text_area(key="dataset_review_reason").input("Looks good").run()

        ok_response = SimpleNamespace(ok=True, json=lambda: {})
        with patch("src.frontend.components.upload.requests.post", return_value=ok_response) as post:
            next(btn for btn in app.button if btn.label == button_label).click().run()

        post.assert_called_once()
        self.assertEqual(app.session_state["pending_dataset_imports"], [])
        self.assertEqual(app.session_state["chat_upload_results"], [])
        self.assertNotIn("extracted_record_imp-2", app.session_state)
        self.assertNotIn("dataset_review_reason", app.session_state)
        self.assertEqual(len(app.expander), 0)
        self.assertTrue(
            any("No pending integrations." in cap.value for cap in app.caption)
        )

    def test_approve_clears_extracted_record_section(self):
        self._assert_clears_extracted_record("Approve")

    def test_reject_clears_extracted_record_section(self):
        self._assert_clears_extracted_record("Reject")


if __name__ == "__main__":
    unittest.main()
