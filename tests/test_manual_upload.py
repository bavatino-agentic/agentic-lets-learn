import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.agent.ingestion.ocr import extract_dataset_document
from src.agent.ingestion.store import (
    ManualUploadStore,
    diff_records,
    parse_open_file_command,
    render_dataset_document,
)
from src.agent.ingestion.sql_tool import DatasetSqlTool
from src.agent.rag.documents import _sectioned_document
from src.agent.rag.pipeline import RAGPipeline, _extract_clarification_options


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

    def test_simplified_extraction_structure_and_rendering(self):
        payload = {
            "record_key": "Great-horned Owls",
            "title": "GREAT-HORNED OWLS",
            "category": "dailywarmups-1",
            "effective_date": None,
            "summary": "A reading passage about great-horned owls.",
            "sections": [
                {
                    "heading": "GREAT-HORNED OWLS",
                    "content": "Have you ever heard a hoot as the sun goes down?",
                }
            ],
            "qa_pairs": [
                {
                    "question": "In this passage, the word swoop means . . .",
                    "answer": "a. run.\nb. fly.\nc. skip.\nd. skate.",
                }
            ],
        }
        gateway = Mock()
        gateway.complete.return_value = SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))
            ]
        )

        document = extract_dataset_document(
            gateway,
            "Great-Horned Owls.pdf",
            "application/pdf",
            b"%PDF-1.4\n/Type /Page\n/Type /Page",
            "dailywarmups-1",
        )

        rendered = render_dataset_document(document.model_dump(mode="json"))
        prompt_text = gateway.complete.call_args.kwargs["messages"][1]["content"][0]["text"]
        self.assertIn("Extract ONLY the body content verbatim into coherent sections", prompt_text)
        self.assertIn("Do NOT include file/worksheet metadata, page headers, Name/Date blanks", prompt_text)
        self.assertIn("footers", prompt_text)
        self.assertIn('Put ONLY the clean question text in "question"', prompt_text)
        self.assertIn('each choice on its own line', prompt_text)
        self.assertEqual(
            rendered,
            "# GREAT-HORNED OWLS\n\n"
            "Record: Great-horned Owls\n"
            "Category: dailywarmups-1\n\n"
            "## Summary\n"
            "A reading passage about great-horned owls.\n\n"
            "## GREAT-HORNED OWLS\n"
            "Have you ever heard a hoot as the sun goes down?\n\n"
            "## Questions and answers\n\n"
            "Question 1: In this passage, the word swoop means . . .\n"
            "a. run.\n"
            "b. fly.\n"
            "c. skip.\n"
            "d. skate.\n",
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

    def test_extraction_normalizes_null_fields_empty_headings_and_open_ended_qa(self):
        payload = {
            "record_key": "  ",
            "title": "Worksheet Title",
            "category": None,
            "effective_date": "",
            "summary": None,
            "sections": [{"heading": "", "content": "Body text."}],
            "qa_pairs": [{"question": "Write your thoughts.", "answer": ""}],
        }
        gateway = Mock()
        gateway.complete.return_value = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    finish_reason="stop",
                    message=SimpleNamespace(content=json.dumps(payload)),
                )
            ]
        )

        document = extract_dataset_document(
            gateway, "051 - The Food Chain.pdf", "application/pdf", b"%PDF-1.4", "reading"
        )

        self.assertEqual(document.record_key, "051 - The Food Chain")
        self.assertEqual(document.title, "Worksheet Title")
        self.assertEqual(document.category, "reading")
        self.assertIsNone(document.effective_date)
        self.assertEqual(document.summary, "")
        self.assertEqual(document.sections[0].heading, "Worksheet Title")
        self.assertEqual(document.sections[0].content, "Body text.")
        self.assertEqual(document.qa_pairs[0].question, "Write your thoughts.")
        self.assertEqual(document.qa_pairs[0].answer, "")

        rendered = render_dataset_document(document.model_dump(mode="json"))
        self.assertTrue(rendered.endswith("Question 1: Write your thoughts.\n"))
        self.assertNotIn("Answer:", rendered)

    def test_extraction_retries_with_json_object_fallback_after_invalid_first_attempt(self):
        valid_payload = {
            "record_key": "017 - Millipedes",
            "title": "MILLIPEDES",
            "category": "dailywarmups-1",
            "effective_date": None,
            "summary": "Facts about millipedes.",
            "sections": [{"heading": "MILLIPEDES", "content": "Millipedes have many legs."}],
            "qa_pairs": [],
        }
        gateway = Mock()
        gateway.complete.side_effect = [
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        finish_reason="length",
                        message=SimpleNamespace(content='{"record_key": "017'),
                    )
                ]
            ),
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        finish_reason="stop",
                        message=SimpleNamespace(content=json.dumps(valid_payload)),
                    )
                ]
            ),
        ]

        document = extract_dataset_document(
            gateway, "017 - Millipedes.pdf", "application/pdf", b"%PDF-1.4", "dailywarmups-1"
        )

        self.assertEqual(gateway.complete.call_count, 2)
        first_call = gateway.complete.call_args_list[0].kwargs
        second_call = gateway.complete.call_args_list[1].kwargs
        self.assertEqual(first_call["response_format"]["type"], "json_schema")
        self.assertEqual(second_call["response_format"], {"type": "json_object"})
        self.assertEqual(second_call["max_tokens"], 16000)
        self.assertEqual(second_call["temperature"], 0.1)
        self.assertEqual(document.title, "MILLIPEDES")

    def test_extraction_reports_clear_error_for_blank_page(self):
        blank_payload = {
            "record_key": "089 - Blank (Page 88)",
            "title": "Blank",
            "category": "dailywarmups-1",
            "effective_date": None,
            "summary": "",
            "sections": [],
            "qa_pairs": [],
        }
        gateway = Mock()
        gateway.complete.return_value = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    finish_reason="stop",
                    message=SimpleNamespace(content=json.dumps(blank_payload)),
                )
            ]
        )

        with self.assertRaisesRegex(
            ValueError, "No extractable content found in this document."
        ):
            extract_dataset_document(
                gateway,
                "089 - Blank (Page 88).pdf",
                "application/pdf",
                b"%PDF-1.4",
                "dailywarmups-1",
            )

    def test_extraction_tolerates_raw_control_chars_and_trailing_commas(self):
        from src.agent.gateway.client import parse_json_object

        raw_output = (
            '{\n'
            '  "record_key": "059 - Bison",\n'
            '  "title": "BISON",\n'
            '  "sections": [{"heading": "BISON", "content": "Line 1\nLine 2",},],\n'
            '  "qa_pairs": [],\n'
            '}'
        )
        parsed = parse_json_object(raw_output)
        self.assertEqual(parsed["record_key"], "059 - Bison")
        self.assertEqual(parsed["sections"][0]["content"], "Line 1\nLine 2")

        wrapped = parse_json_object('[{"record_key": "070 - Germs"}]')
        self.assertEqual(wrapped["record_key"], "070 - Germs")

        with self.assertRaises(ValueError):
            parse_json_object("[1, 2, 3]")

    def test_extraction_prompt_loaded_from_prompts_folder(self):
        from src.agent.rag.prompts import load_extraction_prompt

        system, user_template, retry = load_extraction_prompt()
        self.assertTrue(system)
        self.assertIn("{category}", user_template)
        self.assertTrue(retry)

        valid_payload = {
            "record_key": "DOC-1",
            "title": "Sample",
            "category": "hr",
            "effective_date": None,
            "summary": "",
            "sections": [{"heading": "Body", "content": "Hello."}],
            "qa_pairs": [],
        }
        gateway = Mock()
        gateway.complete.side_effect = [
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        finish_reason="stop",
                        message=SimpleNamespace(content="not json"),
                    )
                ]
            ),
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        finish_reason="stop",
                        message=SimpleNamespace(content=json.dumps(valid_payload)),
                    )
                ]
            ),
        ]

        with patch(
            "src.agent.ingestion.ocr.load_extraction_prompt",
            return_value=("CUSTOM SYS", "CUSTOM USER {category}", "CUSTOM RETRY"),
        ):
            extract_dataset_document(
                gateway, "sample.txt", "text/plain", b"Hello.", "hr"
            )

        first_messages = gateway.complete.call_args_list[0].kwargs["messages"]
        second_messages = gateway.complete.call_args_list[1].kwargs["messages"]
        self.assertEqual(first_messages[0]["content"], "CUSTOM SYS")
        self.assertIn("CUSTOM USER 'hr'", first_messages[1]["content"])
        self.assertIn("CUSTOM RETRY", second_messages[1]["content"])

    def test_category_prompt_learns_from_approved_records_and_preserves_custom_notes(self):
        from src.agent.ingestion.ocr import ExtractedDatasetDocument
        from src.agent.rag.prompts import (
            _LEARNED_END,
            _LEARNED_START,
            load_extraction_prompt,
        )

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prompts_dir = root / "prompts"
            store = ManualUploadStore(
                root / "uploads.sqlite3",
                root / "uploads",
                root / "dataset",
                root / "audit.jsonl",
                prompts_dir=prompts_dir,
            )
            doc1 = ExtractedDatasetDocument.model_validate(
                {
                    "record_key": "DOCUMENT 01",
                    "title": "Alpha Profile",
                    "category": "acme-group",
                    "effective_date": "2025-05-01",
                    "summary": "Overview of Acme Group operations.",
                    "sections": [
                        {"heading": "1. Overview", "content": "Acme details."},
                        {"heading": "2. Strategy", "content": "Acme strategy."},
                    ],
                    "qa_pairs": [],
                }
            )
            imp1 = store.create_import("alpha.pdf", b"%PDF-1.4 a", doc1)
            store.review(imp1["id"], "approve", "reviewer-1")

            cat_prompt_path = prompts_dir / "cooking" / "acme-group.txt"
            self.assertTrue(cat_prompt_path.is_file())
            system, user_tpl, retry = load_extraction_prompt(
                category="acme-group", prompts_dir=prompts_dir
            )
            self.assertTrue(system)
            self.assertIn('learned from 1 approved "acme-group" record(s)', user_tpl)
            self.assertIn("DOCUMENT 01", user_tpl)
            self.assertIn("YYYY-MM-DD", user_tpl)
            self.assertIn("qa_pairs: Keep as []", user_tpl)
            self.assertTrue(retry)

            # Simulate a manual note outside the learned markers
            raw = cat_prompt_path.read_text(encoding="utf-8")
            raw = raw.replace(
                "[SYSTEM]\n", "[SYSTEM]\nCustom note: preserve me.\n", 1
            )
            cat_prompt_path.write_text(raw, encoding="utf-8")

            # Approve a second record (with updated heading & matching prefix)
            doc2 = ExtractedDatasetDocument.model_validate(
                {
                    "record_key": "DOCUMENT 02",
                    "title": "Acme Mandate",
                    "category": "acme-group",
                    "effective_date": "2025-05-16",
                    "summary": "Executive mandate for Acme expansion.",
                    "sections": [
                        {"heading": "1. Overview", "content": "Mandate body."},
                        {"heading": "2. Mandate", "content": "Evaluation scope."},
                    ],
                    "qa_pairs": [],
                }
            )
            imp2 = store.create_import("beta.pdf", b"%PDF-1.4 b", doc2)
            store.review(imp2["id"], "approve", "reviewer-1")

            updated_raw = cat_prompt_path.read_text(encoding="utf-8")
            self.assertEqual(updated_raw.count(_LEARNED_START), 1)
            self.assertEqual(updated_raw.count(_LEARNED_END), 1)
            self.assertIn("Custom note: preserve me.", updated_raw)
            self.assertIn('learned from 2 approved "acme-group" record(s)', updated_raw)
            self.assertIn('"DOCUMENT <number>"', updated_raw)
            self.assertIn("DOCUMENT 02", updated_raw)
            self.assertIn("preserve numbered section headings", updated_raw)

            # Fallback for unknown category uses base cooking prompt
            _, fallback_user, _ = load_extraction_prompt(
                category="no-such-category", prompts_dir=prompts_dir
            )
            self.assertNotIn("LEARNED_CATEGORY_GUIDANCE", fallback_user)

            # extract_dataset_document passes category into load_extraction_prompt
            gateway = Mock()
            gateway.complete.return_value = SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        finish_reason="stop",
                        message=SimpleNamespace(
                            content=json.dumps(
                                {
                                    "record_key": "DOCUMENT 03",
                                    "title": "Third",
                                    "category": "acme-group",
                                    "effective_date": "2025-06-01",
                                    "summary": "Summary.",
                                    "sections": [
                                        {"heading": "1. Overview", "content": "Body."}
                                    ],
                                    "qa_pairs": [],
                                }
                            )
                        ),
                    )
                ]
            )
            with patch(
                "src.agent.ingestion.ocr.load_extraction_prompt",
                wraps=lambda **kw: load_extraction_prompt(
                    prompts_dir=prompts_dir, **kw
                ),
            ):
                extract_dataset_document(
                    gateway,
                    "gamma.txt",
                    "text/plain",
                    b"Gamma body.",
                    "acme-group",
                )
            sent_messages = gateway.complete.call_args.kwargs["messages"]
            self.assertIn("Custom note: preserve me.", sent_messages[0]["content"])
            self.assertIn('"DOCUMENT <number>"', sent_messages[1]["content"])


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
                    root / "dataset" / "records" / "hr" / "leave-policy.txt"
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
            promoted = list((root / "dataset" / "records" / "hr").glob("*.txt"))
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
                (root / "dataset" / "records" / "hr" / "policy.txt").read_text(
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
                root / "dataset" / "records" / "hr" / "Company Profile.txt",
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
                root / "dataset" / "records" / "hr" / "Company Profile.txt"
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

    def test_review_cleans_up_rejected_and_superseded_upload_artifacts(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ManualUploadStore(
                root / "uploads.sqlite3",
                root / "uploads",
                root / "dataset",
                root / "audit.jsonl",
            )
            rejected = store.create_import(
                "rejected.pdf",
                b"%PDF-1.4 reject me",
                self._document("Rejected version."),
            )
            rejected_dir = root / "uploads" / rejected["id"]
            self.assertTrue(rejected_dir.is_dir())
            store.review(rejected["id"], "reject", "reviewer-1", "Outdated")
            self.assertFalse(rejected_dir.exists())
            rejected_record = store.get_import(rejected["id"])
            self.assertEqual(rejected_record["status"], "rejected")
            self.assertIsNone(rejected_record["file_url"])
            self.assertIsNone(store.get_import_file(rejected["id"]))
            conn = sqlite3.connect(root / "uploads.sqlite3")
            try:
                orig_path = conn.execute(
                    "SELECT original_path FROM dataset_imports WHERE id = ?",
                    (rejected["id"],),
                ).fetchone()[0]
            finally:
                conn.close()
            self.assertEqual(orig_path, "")
            self.assertTrue(
                any(
                    ev["event"] == "rejected" and ev["import_id"] == rejected["id"]
                    for ev in store.list_audit_events()
                )
            )

            first = store.create_import(
                "policy-v1.pdf",
                b"%PDF-1.4 v1",
                self._document("Version 1."),
            )
            store.review(first["id"], "approve", "reviewer-1")
            first_dir = root / "uploads" / first["id"]
            self.assertTrue(first_dir.is_dir())

            second = store.create_import(
                "policy-v2.pdf",
                b"%PDF-1.4 v2",
                self._document("Version 2."),
            )
            store.review(second["id"], "approve", "reviewer-1")
            self.assertFalse(first_dir.exists())
            self.assertIsNotNone(store.get_import_file(second["id"]))

    def test_compact_storage_removes_orphans_and_vacuums_database(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ManualUploadStore(
                root / "uploads.sqlite3",
                root / "uploads",
                root / "dataset",
                root / "audit.jsonl",
            )
            approved = store.create_import(
                "approved.pdf",
                b"%PDF-1.4 approved",
                self._document("Approved body."),
            )
            store.review(approved["id"], "approve", "reviewer-1")
            pending = store.create_import(
                "pending.pdf",
                b"%PDF-1.4 pending",
                self._document("Pending body."),
            )

            orphan_dir = root / "uploads" / "orphan-dir"
            orphan_dir.mkdir(parents=True)
            (orphan_dir / "old.pdf").write_bytes(b"x" * 2048)
            stray_file = root / "uploads" / "manual_uploads.sqlite3"
            stray_file.write_bytes(b"stray")

            result = store.compact_storage()
            self.assertEqual(result["removed_files"], 2)
            self.assertGreaterEqual(result["reclaimed_upload_bytes"], 2048 + 5)
            self.assertFalse(orphan_dir.exists())
            self.assertFalse(stray_file.exists())
            self.assertIsNotNone(store.get_import_file(approved["id"]))
            self.assertIsNotNone(store.get_import_file(pending["id"]))
            self.assertGreater(result["db_bytes_after"], 0)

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
        app.session_state["pending_dataset_imports"] = [self._sample_imports()[1]]
        app.session_state["chat_upload_results"] = [{"filename": "latest.txt", "changes": []}]
        with patch(
            "src.frontend.components.upload._load_existing_categories",
            return_value=["hr"],
        ):
            app.run()

        self.assertTrue(
            any(exp.label == "Extracted record" for exp in app.expander)
        )
        with patch(
            "src.frontend.components.upload._load_existing_categories",
            return_value=["hr"],
        ):
            app.text_area(key="dataset_review_reason").input("Looks good").run()

        ok_response = SimpleNamespace(ok=True, json=lambda: {})
        with patch(
            "src.frontend.components.upload._load_existing_categories",
            return_value=["hr"],
        ), patch(
            "src.frontend.components.upload.requests.post", return_value=ok_response
        ) as post:
            next(btn for btn in app.button if btn.label == button_label).click().run()

        post.assert_called_once()
        self.assertEqual(app.session_state["pending_dataset_imports"], [])
        self.assertEqual(app.session_state["chat_upload_results"], [])
        self.assertNotIn("extracted_record_imp-2", app.session_state)
        self.assertNotIn("dataset_review_reason", app.session_state)
        self.assertEqual(len(app.expander), 0)
        self.assertEqual(
            [btn.label for btn in app.button if btn.label in {"Approve", "Reject"}],
            [],
        )
        self.assertTrue(
            any("No pending integrations." in cap.value for cap in app.caption)
        )

    def test_approve_clears_extracted_record_section(self):
        self._assert_clears_extracted_record("Approve")

    def test_reject_clears_extracted_record_section(self):
        self._assert_clears_extracted_record("Reject")

    def test_reject_single_pending_import_removes_correlative_upload_result(self):
        from streamlit.testing.v1 import AppTest

        imports = [
            {**self._sample_imports()[0], "filename": "older.pdf"},
            {**self._sample_imports()[1], "filename": "latest.pdf"},
        ]
        app = AppTest.from_function(self._run_review_app)
        app.session_state["pending_dataset_imports"] = imports
        app.session_state["chat_upload_results"] = [
            {"import_id": "imp-1", "filename": "older.pdf", "changes": []},
            {"import_id": "imp-2", "filename": "latest.pdf", "changes": []},
        ]
        with patch(
            "src.frontend.components.upload._load_existing_categories",
            return_value=["hr"],
        ):
            app.run()

        ok_response = SimpleNamespace(ok=True, json=lambda: {})
        with patch(
            "src.frontend.components.upload._load_existing_categories",
            return_value=["hr"],
        ), patch(
            "src.frontend.components.upload.requests.post", return_value=ok_response
        ) as post:
            next(
                btn for btn in app.button if btn.key == "reject_import_imp-2"
            ).click().run()

        post.assert_called_once()
        self.assertEqual(
            [item["id"] for item in app.session_state["pending_dataset_imports"]],
            ["imp-1"],
        )
        self.assertEqual(
            app.session_state["chat_upload_results"],
            [{"import_id": "imp-1", "filename": "older.pdf", "changes": []}],
        )
        self.assertTrue(
            any(
                "Record rejected and uploaded file removed." in msg.value
                for msg in app.success
            )
        )

    def test_multi_pending_imports_review_single_keeps_remaining(self):
        from streamlit.testing.v1 import AppTest

        imports = [
            {**self._sample_imports()[0], "filename": "older.pdf"},
            {**self._sample_imports()[1], "filename": "latest.pdf"},
        ]
        app = AppTest.from_function(self._run_review_app)
        app.session_state["pending_dataset_imports"] = imports
        app.session_state["chat_upload_results"] = [
            {"filename": "older.pdf", "changes": []},
            {"filename": "latest.pdf", "changes": []},
        ]
        with patch(
            "src.frontend.components.upload._load_existing_categories",
            return_value=["hr"],
        ):
            app.run()

        self.assertEqual(
            [exp.label for exp in app.expander],
            [
                "Extracted record — latest.pdf",
                "Extracted record — older.pdf",
            ],
        )
        self.assertTrue(
            any(btn.label == "Approve all (2)" for btn in app.button)
        )
        self.assertTrue(
            any(btn.label == "Reject all (2)" for btn in app.button)
        )

        ok_response = SimpleNamespace(ok=True, json=lambda: {})
        with patch(
            "src.frontend.components.upload._load_existing_categories",
            return_value=["hr"],
        ), patch(
            "src.frontend.components.upload.requests.post", return_value=ok_response
        ) as post:
            next(
                btn for btn in app.button if btn.key == "approve_import_imp-2"
            ).click().run()

        post.assert_called_once()
        self.assertEqual(
            [item["id"] for item in app.session_state["pending_dataset_imports"]],
            ["imp-1"],
        )
        self.assertEqual(len(app.expander), 1)
        self.assertEqual(app.expander[0].label, "Extracted record")
        self.assertEqual(len(app.session_state["chat_upload_results"]), 2)

    def test_multi_pending_imports_batch_approve_and_reject(self):
        from streamlit.testing.v1 import AppTest

        for button_key, decision in (
            ("approve_all_imports", "approve"),
            ("reject_all_imports", "reject"),
        ):
            with self.subTest(decision=decision):
                app = AppTest.from_function(self._run_review_app)
                app.session_state["pending_dataset_imports"] = self._sample_imports()
                app.session_state["chat_upload_results"] = [
                    {"filename": "older.pdf", "changes": []},
                    {"filename": "latest.pdf", "changes": []},
                ]
                with patch(
                    "src.frontend.components.upload._load_existing_categories",
                    return_value=["hr"],
                ):
                    app.run()

                batch_response = SimpleNamespace(
                    ok=True,
                    json=lambda: {
                        "decision": decision,
                        "total": 2,
                        "succeeded": 2,
                        "failed": 0,
                        "results": [
                            {"import_id": "imp-2", "ok": True},
                            {"import_id": "imp-1", "ok": True},
                        ],
                        "warning": None,
                    },
                )
                with patch(
                    "src.frontend.components.upload._load_existing_categories",
                    return_value=["hr"],
                ), patch(
                    "src.frontend.components.upload.requests.post",
                    return_value=batch_response,
                ) as post:
                    next(
                        btn for btn in app.button if btn.key == button_key
                    ).click().run()

                post.assert_called_once()
                self.assertTrue(
                    post.call_args.args[0].endswith("/datasets/imports/review-batch")
                )
                self.assertEqual(
                    post.call_args.kwargs["json"]["import_ids"],
                    ["imp-2", "imp-1"],
                )
                self.assertEqual(
                    post.call_args.kwargs["json"]["decision"], decision
                )
                self.assertEqual(app.session_state["pending_dataset_imports"], [])
                self.assertEqual(app.session_state["chat_upload_results"], [])
                self.assertEqual(len(app.expander), 0)

    def test_extract_uploaded_files_handles_multi_file_partial_failure(self):
        from src.frontend.components import upload as upload_mod

        fake_files = [
            SimpleNamespace(
                name="one.txt",
                type="text/plain",
                getvalue=lambda: b"first file",
            ),
            SimpleNamespace(
                name="two.txt",
                type="text/plain",
                getvalue=lambda: b"second file",
            ),
            SimpleNamespace(
                name="three.txt",
                type="text/plain",
                getvalue=lambda: b"third file",
            ),
        ]
        responses = [
            SimpleNamespace(
                ok=True,
                json=lambda: {"record_key": "REC-1", "changes": [{"field": "title"}]},
            ),
            SimpleNamespace(
                ok=False,
                json=lambda: {"detail": "Extraction failed"},
            ),
            SimpleNamespace(
                ok=True,
                json=lambda: {"record_key": "REC-3", "changes": []},
            ),
        ]
        class _AttrDict(dict):
            __getattr__ = dict.__getitem__
            __setattr__ = dict.__setitem__

        fake_session_state = _AttrDict({"upload_file_nonce": 2})
        fake_status_slot = Mock()
        fake_status_slot.container.return_value.__enter__ = Mock(return_value=None)
        fake_status_slot.container.return_value.__exit__ = Mock(return_value=False)
        fake_progress = Mock()
        fake_status_text = Mock()

        with patch.object(upload_mod.st, "session_state", fake_session_state), patch.object(
            upload_mod.st, "progress", return_value=fake_progress
        ) as progress_factory, patch.object(
            upload_mod.st, "empty", return_value=fake_status_text
        ), patch.object(
            upload_mod.requests, "post", side_effect=responses
        ) as post, patch.object(
            upload_mod, "_load_pending_imports"
        ) as load_pending, patch.object(
            upload_mod._load_existing_categories, "clear"
        ) as clear_categories:
            results = upload_mod._extract_uploaded_files(
                fake_files, "hr", fake_status_slot
            )

        self.assertEqual(post.call_count, 3)
        self.assertEqual(
            results,
            [
                {
                    "filename": "one.txt",
                    "record_key": "REC-1",
                    "changes": [{"field": "title"}],
                },
                {
                    "filename": "two.txt",
                    "error": "Extraction failed",
                },
                {
                    "filename": "three.txt",
                    "record_key": "REC-3",
                    "changes": [],
                },
            ],
        )
        self.assertEqual(fake_session_state["chat_upload_results"], results)
        self.assertEqual(fake_session_state["latest_upload_category"], "hr")
        self.assertEqual(fake_session_state["upload_file_nonce"], 3)
        load_pending.assert_called_once()
        clear_categories.assert_called_once()
        progress_factory.assert_not_called()
        rendered_html = [call.args[0] for call in fake_status_text.markdown.call_args_list]
        for expected in ("0%", "33%", "67%", "100%"):
            self.assertTrue(
                any(f">{expected}<" in html for html in rendered_html),
                f"Expected {expected} in rendered status updates: {rendered_html}",
            )
        fake_status_text.empty.assert_called_once()

    def test_extract_uploaded_files_shows_percent_status_without_progress_bar(self):
        from src.frontend.components import upload as upload_mod

        fake_files = [
            SimpleNamespace(
                name="single.pdf",
                type="application/pdf",
                getvalue=lambda: b"pdf bytes",
            ),
        ]
        response = SimpleNamespace(
            ok=True,
            json=lambda: {"record_key": "REC-1", "changes": []},
        )

        class _AttrDict(dict):
            __getattr__ = dict.__getitem__
            __setattr__ = dict.__setitem__

        fake_session_state = _AttrDict({"upload_file_nonce": 0})
        fake_status_slot = Mock()
        fake_status_slot.container.return_value.__enter__ = Mock(return_value=None)
        fake_status_slot.container.return_value.__exit__ = Mock(return_value=False)
        fake_progress = Mock()
        fake_status_text = Mock()

        with patch.object(upload_mod.st, "session_state", fake_session_state), patch.object(
            upload_mod.st, "progress", return_value=fake_progress
        ) as progress_factory, patch.object(
            upload_mod.st, "empty", return_value=fake_status_text
        ), patch.object(
            upload_mod.requests, "post", return_value=response
        ), patch.object(
            upload_mod, "_load_pending_imports"
        ), patch.object(
            upload_mod._load_existing_categories, "clear"
        ):
            results = upload_mod._extract_uploaded_files(
                fake_files, "hr", fake_status_slot
            )

        self.assertEqual(len(results), 1)
        progress_factory.assert_not_called()
        rendered_html = [call.args[0] for call in fake_status_text.markdown.call_args_list]
        self.assertTrue(any(">0%<" in html for html in rendered_html))
        self.assertTrue(any(">100%<" in html for html in rendered_html))
        fake_status_text.empty.assert_called_once()

    def test_extract_uploaded_files_ticks_progress_while_request_runs(self):
        import re
        import time
        from src.frontend.components import upload as upload_mod

        fake_files = [
            SimpleNamespace(
                name="slow.pdf",
                type="application/pdf",
                getvalue=lambda: b"slow pdf bytes",
            ),
        ]

        def _slow_post(*args, **kwargs):
            time.sleep(0.06)
            return SimpleNamespace(
                ok=True,
                json=lambda: {"record_key": "REC-SLOW", "changes": []},
            )

        class _AttrDict(dict):
            __getattr__ = dict.__getitem__
            __setattr__ = dict.__setitem__

        fake_session_state = _AttrDict({"upload_file_nonce": 0})
        fake_status_slot = Mock()
        fake_status_slot.container.return_value.__enter__ = Mock(return_value=None)
        fake_status_slot.container.return_value.__exit__ = Mock(return_value=False)
        fake_progress = Mock()
        fake_status_text = Mock()

        with patch.object(
            upload_mod, "_EXTRACT_PROGRESS_POLL_SECONDS", 0.01
        ), patch.object(upload_mod.st, "session_state", fake_session_state), patch.object(
            upload_mod.st, "progress", return_value=fake_progress
        ) as progress_factory, patch.object(
            upload_mod.st, "empty", return_value=fake_status_text
        ), patch.object(
            upload_mod.requests, "post", side_effect=_slow_post
        ), patch.object(
            upload_mod, "_load_pending_imports"
        ), patch.object(
            upload_mod._load_existing_categories, "clear"
        ):
            results = upload_mod._extract_uploaded_files(
                fake_files, "hr", fake_status_slot
            )

        self.assertEqual(len(results), 1)
        progress_factory.assert_not_called()
        values = [
            int(match.group(1))
            for call in fake_status_text.markdown.call_args_list
            for match in re.finditer(
                r'<span class="upload-extract-percent">(\d+)%</span>',
                call.args[0],
            )
        ]
        intermediate = [v for v in values if 0 < v < 100]
        self.assertTrue(intermediate, f"Expected intermediate percent ticks, got {values}")
        self.assertEqual(values, sorted(values))
        self.assertEqual(values[0], 0)
        self.assertEqual(values[-1], 100)
        fake_status_text.empty.assert_called_once()

    def test_upload_popup_enables_multi_file_uploader(self):
        from src.frontend.components import upload as upload_mod

        fake_st = Mock()
        fake_st.session_state = {"pending_dataset_imports": []}
        fake_st.selectbox.return_value = "hr"
        fake_st.file_uploader.return_value = []
        fake_st.button.return_value = False
        fake_st.container.return_value.__enter__ = Mock(return_value=None)
        fake_st.container.return_value.__exit__ = Mock(return_value=False)

        with patch.object(upload_mod, "st", fake_st), patch.object(
            upload_mod, "_load_existing_categories", return_value=["hr"]
        ):
            upload_mod._render_staging_form()

        fake_st.file_uploader.assert_called_once()
        self.assertTrue(
            fake_st.file_uploader.call_args.kwargs.get("accept_multiple_files")
        )

    def test_extract_clears_review_slot_before_extracting(self):
        from src.frontend.components import upload as upload_mod

        events: list[str] = []
        fake_notice_slot = Mock()
        fake_status_slot = Mock()
        fake_review_slot = Mock()
        fake_review_slot.empty.side_effect = lambda: events.append("review_empty")
        fake_review_slot.caption.side_effect = lambda msg: events.append(f"caption:{msg}")

        fake_st = Mock()
        fake_st.session_state = {"pending_dataset_imports": []}
        fake_st.container.return_value.__enter__ = Mock(return_value=None)
        fake_st.container.return_value.__exit__ = Mock(return_value=False)
        fake_st.button.return_value = False
        fake_st.empty.side_effect = [fake_notice_slot, fake_review_slot]

        def _fake_rerun():
            events.append("rerun")
            raise RuntimeError("rerun-called")

        fake_st.rerun.side_effect = _fake_rerun
        uploaded_files = [SimpleNamespace(name="doc.pdf")]

        with patch.object(upload_mod, "st", fake_st), patch.object(
            upload_mod,
            "_render_staging_form",
            return_value=(True, False, uploaded_files, "hr", fake_status_slot),
        ), patch.object(
            upload_mod,
            "_extract_uploaded_files",
            side_effect=lambda *args: events.append("extract"),
        ) as extract_mock:
            with self.assertRaisesRegex(RuntimeError, "rerun-called"):
                upload_mod.render_upload_popup()

        extract_mock.assert_called_once_with(uploaded_files, "hr", fake_status_slot)
        self.assertEqual(events, ["review_empty", "extract", "rerun"])

    def test_build_extracting_status_html_escapes_filename_and_is_single_line(self):
        from src.frontend.components import upload as upload_mod

        single_html = upload_mod._build_extracting_status_html(
            'report <"1">.pdf', 1, 1
        )
        self.assertNotIn("\n", single_html)
        self.assertIn("upload-extract-status", single_html)
        self.assertIn("upload-extract-label", single_html)
        self.assertIn("upload-extract-dots", single_html)
        self.assertIn('<span class="upload-extract-percent">0%</span>', single_html)
        self.assertGreater(
            single_html.index("upload-extract-percent"),
            single_html.index("upload-extract-dots"),
        )
        self.assertNotIn("upload-extract-spinner", single_html)
        self.assertNotIn("upload-extract-bar", single_html)
        self.assertIn("Extracting report &lt;&quot;1&quot;&gt;.pdf", single_html)

        multi_html = upload_mod._build_extracting_status_html("part2.pdf", 2, 3, 67)
        self.assertNotIn("\n", multi_html)
        self.assertIn("Extracting (2/3): part2.pdf", multi_html)
        self.assertIn('<span class="upload-extract-percent">67%</span>', multi_html)

    def test_extract_disables_extract_and_refresh_buttons_while_extracting(self):
        from src.frontend.components import upload as upload_mod

        fake_st = Mock()
        fake_st.session_state = {
            "pending_dataset_imports": [],
            "upload_extraction_in_progress": True,
        }
        fake_st.selectbox.return_value = "hr"
        fake_st.file_uploader.return_value = [SimpleNamespace(name="doc.pdf")]
        fake_st.button.return_value = False
        fake_st.container.return_value.__enter__ = Mock(return_value=None)
        fake_st.container.return_value.__exit__ = Mock(return_value=False)

        with patch.object(upload_mod, "st", fake_st), patch.object(
            upload_mod, "_load_existing_categories", return_value=["hr"]
        ):
            (
                should_extract,
                _refresh_clicked,
                _files,
                _category,
                _status_slot,
            ) = upload_mod._render_staging_form()

        self.assertTrue(should_extract)
        button_calls = {
            call.kwargs["key"]: call.kwargs
            for call in fake_st.button.call_args_list
        }
        self.assertTrue(button_calls["stage_dataset_upload"]["disabled"])
        self.assertIs(
            button_calls["stage_dataset_upload"]["on_click"],
            upload_mod._start_extraction,
        )
        self.assertTrue(button_calls["refresh_pending_reviews"]["disabled"])

        fake_st2 = Mock()
        fake_st2.session_state = {
            "pending_dataset_imports": [],
            "upload_extraction_in_progress": True,
        }
        fake_st2.container.return_value.__enter__ = Mock(return_value=None)
        fake_st2.container.return_value.__exit__ = Mock(return_value=False)
        fake_st2.button.return_value = False
        fake_st2.empty.side_effect = [Mock(), Mock()]

        with patch.object(upload_mod, "st", fake_st2), patch.object(
            upload_mod,
            "_render_staging_form",
            return_value=(
                True,
                False,
                [SimpleNamespace(name="doc.pdf")],
                "hr",
                Mock(),
            ),
        ), patch.object(
            upload_mod,
            "_extract_uploaded_files",
            side_effect=RuntimeError("boom"),
        ):
            with self.assertRaisesRegex(RuntimeError, "boom"):
                upload_mod.render_upload_popup()

        self.assertFalse(fake_st2.session_state["upload_extraction_in_progress"])

    def test_upload_popup_hides_staged_success_banner_but_shows_errors(self):
        from streamlit.testing.v1 import AppTest

        app = AppTest.from_function(self._run_review_app)
        app.session_state["pending_dataset_imports"] = self._sample_imports()[:1]
        app.session_state["chat_upload_results"] = [
            {"filename": "ok.pdf", "record_key": "DOC-1", "changes": [{"field": "title"}]},
            {"filename": "bad.pdf", "error": "Extraction failed"},
        ]
        with patch(
            "src.frontend.components.upload._load_existing_categories",
            return_value=["hr"],
        ):
            app.run()

        self.assertFalse(
            any("Staged " in msg.value for msg in app.success)
        )
        self.assertFalse(
            any("Staged " in msg.value for msg in app.warning)
        )
        self.assertTrue(
            any("bad.pdf: Extraction failed" in msg.value for msg in app.error)
        )
        self.assertFalse(
            any(
                "Only approved documents integrate into the records." in md.value
                for md in app.markdown
            )
        )

    def test_extracted_record_edit_undo_redo_and_save(self):
        from streamlit.testing.v1 import AppTest

        sample = {
            **self._sample_imports()[1],
            "record_key": "DOC-2",
            "extracted": {
                **self._sample_imports()[1]["extracted"],
                "record_key": "DOC-2",
                "sections": [{"heading": "Overview", "content": "Details."}],
            },
        }
        app = AppTest.from_function(self._run_review_app)
        app.session_state["pending_dataset_imports"] = [sample]
        with patch(
            "src.frontend.components.upload._load_existing_categories",
            return_value=["hr"],
        ):
            app.run()

        # Enter edit mode
        with patch(
            "src.frontend.components.upload._load_existing_categories",
            return_value=["hr"],
        ):
            next(
                btn for btn in app.button if btn.key == "edit_extracted_imp-2"
            ).click().run()

        undo_btn = next(
            btn for btn in app.button if btn.key == "undo_extracted_imp-2"
        )
        redo_btn = next(
            btn for btn in app.button if btn.key == "redo_extracted_imp-2"
        )
        approve_btn = next(
            btn for btn in app.button if btn.key == "approve_import_imp-2"
        )
        self.assertTrue(undo_btn.disabled)
        self.assertTrue(redo_btn.disabled)
        self.assertTrue(approve_btn.disabled)

        # Modify Title
        with patch(
            "src.frontend.components.upload._load_existing_categories",
            return_value=["hr"],
        ):
            next(
                inp for inp in app.text_input if inp.key.endswith("_title")
            ).input("Edited Title").run()

        undo_btn = next(
            btn for btn in app.button if btn.key == "undo_extracted_imp-2"
        )
        self.assertFalse(undo_btn.disabled)

        # Undo restores original title and enables Redo
        with patch(
            "src.frontend.components.upload._load_existing_categories",
            return_value=["hr"],
        ):
            undo_btn.click().run()

        self.assertEqual(
            next(
                inp for inp in app.text_input if inp.key.endswith("_title")
            ).value,
            sample["extracted"]["title"],
        )
        redo_btn = next(
            btn for btn in app.button if btn.key == "redo_extracted_imp-2"
        )
        self.assertFalse(redo_btn.disabled)

        # Redo reapplies Edited Title
        with patch(
            "src.frontend.components.upload._load_existing_categories",
            return_value=["hr"],
        ):
            redo_btn.click().run()

        self.assertEqual(
            next(
                inp for inp in app.text_input if inp.key.endswith("_title")
            ).value,
            "Edited Title",
        )

        # Save calls PUT and updates pending_dataset_imports
        updated_import = {
            **sample,
            "extracted": {**sample["extracted"], "title": "Edited Title"},
        }
        put_response = SimpleNamespace(ok=True, json=lambda: updated_import)
        with patch(
            "src.frontend.components.upload._load_existing_categories",
            return_value=["hr"],
        ), patch(
            "src.frontend.components.upload.requests.put",
            return_value=put_response,
        ) as put_mock:
            next(
                btn for btn in app.button if btn.key == "save_extracted_imp-2"
            ).click().run()

        put_mock.assert_called_once()
        self.assertEqual(
            put_mock.call_args.kwargs["json"]["extracted"]["title"],
            "Edited Title",
        )
        self.assertEqual(
            app.session_state["pending_dataset_imports"][0]["extracted"]["title"],
            "Edited Title",
        )
        self.assertNotIn("extracted_edit_state_imp-2", app.session_state)
        self.assertTrue(app.session_state["extracted_record_open_imp-2"])
        button_keys = {btn.key for btn in app.button}
        self.assertIn("edit_extracted_imp-2", button_keys)
        self.assertNotIn("undo_extracted_imp-2", button_keys)
        self.assertNotIn("redo_extracted_imp-2", button_keys)
        self.assertNotIn("cancel_extracted_imp-2", button_keys)
        self.assertNotIn("save_extracted_imp-2", button_keys)
        self.assertFalse(
            next(btn for btn in app.button if btn.key == "approve_import_imp-2").disabled
        )
        self.assertTrue(
            any("Extracted record updated." in msg.value for msg in app.success)
        )
        self.assertFalse(
            any(
                "Only approved documents integrate into the records." in md.value
                for md in app.markdown
            )
        )

        # Re-enter edit mode, change Title, then Cancel returns to view mode
        with patch(
            "src.frontend.components.upload._load_existing_categories",
            return_value=["hr"],
        ):
            next(
                btn for btn in app.button if btn.key == "edit_extracted_imp-2"
            ).click().run()
        with patch(
            "src.frontend.components.upload._load_existing_categories",
            return_value=["hr"],
        ):
            next(
                inp for inp in app.text_input if inp.key.endswith("_title")
            ).input("Discarded Title").run()
        with patch(
            "src.frontend.components.upload._load_existing_categories",
            return_value=["hr"],
        ):
            next(
                btn for btn in app.button if btn.key == "cancel_extracted_imp-2"
            ).click().run()

        self.assertNotIn("extracted_edit_state_imp-2", app.session_state)
        self.assertTrue(app.session_state["extracted_record_open_imp-2"])
        button_keys = {btn.key for btn in app.button}
        self.assertIn("edit_extracted_imp-2", button_keys)
        self.assertNotIn("save_extracted_imp-2", button_keys)
        self.assertEqual(
            app.session_state["pending_dataset_imports"][0]["extracted"]["title"],
            "Edited Title",
        )
        self.assertTrue(
            any(
                "Only approved documents integrate into the records." in md.value
                for md in app.markdown
            )
        )


class OpenUploadedFileTests(unittest.TestCase):
    @staticmethod
    def _doc(record_key: str, title: str, category: str = "reading"):
        from src.agent.ingestion.ocr import ExtractedDatasetDocument

        return ExtractedDatasetDocument.model_validate(
            {
                "record_key": record_key,
                "title": title,
                "category": category,
                "summary": f"Summary for {title}.",
                "sections": [{"heading": "Overview", "content": f"Details of {title}."}],
                "qa_pairs": [],
            }
        )

    def test_parse_open_file_command(self):
        self.assertEqual(
            parse_open_file_command("Open Great-Horned Owls"),
            ("Great-Horned Owls", False),
        )
        self.assertEqual(
            parse_open_file_command("open file Great-Horned Owls.pdf"),
            ("Great-Horned Owls.pdf", True),
        )
        self.assertEqual(
            parse_open_file_command('Please read document "Great-Horned Owls"!'),
            ("Great-Horned Owls", True),
        )
        self.assertIsNone(parse_open_file_command("How do I open a ticket?"))

    def test_find_uploaded_file_matches_stem_prefers_approved_and_excludes_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ManualUploadStore(
                root / "uploads.sqlite3",
                root / "uploads",
                root / "dataset",
                root / "audit.jsonl",
            )
            pending = store.create_import(
                "Great-Horned Owls.pdf",
                b"%PDF-1.4 pending",
                self._doc("OWL-PENDING", "Great-Horned Owls Draft"),
                media_type="application/pdf",
            )
            approved = store.create_import(
                "Great-Horned Owls.pdf",
                b"%PDF-1.4 approved",
                self._doc("OWL-1", "Great-Horned Owls"),
                media_type="application/pdf",
            )
            store.review(approved["id"], "approve", "reviewer-1")

            rejected = store.create_import(
                "Snowy Owl.pdf",
                b"%PDF-1.4 rejected",
                self._doc("OWL-REJ", "Snowy Owl"),
                media_type="application/pdf",
            )
            store.review(rejected["id"], "reject", "reviewer-1")

            match = store.find_uploaded_file("great horned owls")
            self.assertIsNotNone(match)
            self.assertEqual(match["import_id"], approved["id"])
            self.assertEqual(match["status"], "approved")
            self.assertNotEqual(match["import_id"], pending["id"])
            self.assertIsNone(store.find_uploaded_file("Snowy Owl"))

    def test_initialize_backfills_file_links_for_existing_approved_records(self):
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
                "Great-Horned Owls.pdf",
                b"%PDF-1.4 data",
                self._doc("OWL-1", "Great-Horned Owls"),
            )
            store.review(staged["id"], "approve", "reviewer-1")

            conn = sqlite3.connect(paths[0])
            try:
                conn.execute(
                    "UPDATE approved_dataset_records "
                    "SET import_id = NULL, source_filename = NULL, "
                    "original_path = NULL, media_type = NULL"
                )
                conn.execute("UPDATE dataset_imports SET media_type = NULL")
                conn.commit()
            finally:
                conn.close()

            reloaded = ManualUploadStore(*paths)
            found = reloaded.find_uploaded_file("Great-Horned Owls")
            self.assertIsNotNone(found)
            self.assertEqual(found["import_id"], staged["id"])
            self.assertEqual(found["media_type"], "application/pdf")

    def test_api_serves_uploaded_file_inline_and_returns_404_for_missing(self):
        from fastapi.testclient import TestClient
        from src.api import conn as api_conn

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ManualUploadStore(
                root / "uploads.sqlite3",
                root / "uploads",
                root / "dataset",
                root / "audit.jsonl",
            )
            pdf_bytes = b"%PDF-1.4 hello owl"
            staged = store.create_import(
                "Great-Horned Owls.pdf",
                pdf_bytes,
                self._doc("OWL-1", "Great-Horned Owls"),
                media_type="application/pdf",
            )
            with patch.object(api_conn, "upload_store", store):
                client = TestClient(api_conn.app)
                ok = client.get(f"/datasets/imports/{staged['id']}/file")
                missing = client.get("/datasets/imports/does-not-exist/file")

            self.assertEqual(ok.status_code, 200)
            self.assertEqual(ok.content, pdf_bytes)
            self.assertEqual(ok.headers["content-type"], "application/pdf")
            self.assertIn("inline;", ok.headers["content-disposition"])
            self.assertIn("Great-Horned Owls.pdf", ok.headers["content-disposition"])
            self.assertEqual(missing.status_code, 404)

    def test_pipeline_open_uploaded_file_command_and_fallthrough(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ManualUploadStore(
                root / "uploads.sqlite3",
                root / "uploads",
                root / "dataset",
                root / "audit.jsonl",
            )
            staged = store.create_import(
                "Great-Horned Owls.pdf",
                b"%PDF-1.4 owl",
                self._doc("OWL-1", "Great-Horned Owls"),
                media_type="application/pdf",
            )
            store.review(staged["id"], "approve", "reviewer-1")

            pipeline = RAGPipeline.__new__(RAGPipeline)
            pipeline.upload_store = store
            pipeline.refresh_knowledge = Mock()
            pipeline.chunks = [
                {
                    "text": "Second paragraph.",
                    "doc_id": "Great-Horned Owls",
                    "category": "reading",
                    "section": "GREAT-HORNED OWLS",
                    "chunk_idx": 1,
                },
                {
                    "text": "First paragraph.",
                    "doc_id": "Great-Horned Owls",
                    "category": "reading",
                    "section": "GREAT-HORNED OWLS",
                    "chunk_idx": 0,
                },
                {
                    "text": "Unrelated chunk.",
                    "doc_id": "other_doc",
                    "category": "reading",
                    "section": "OTHER",
                    "chunk_idx": 0,
                },
            ]

            chunks = pipeline._retrieve_for_open_command("Open Great-Horned Owls")
            self.assertIsNotNone(chunks)
            self.assertEqual(
                [chunk["text"] for chunk in chunks],
                ["First paragraph.", "Second paragraph."],
            )
            self.assertEqual(
                chunks[0]["meta"]["doc_id"],
                "Great-Horned Owls",
            )
            self.assertIsNone(
                pipeline._retrieve_for_open_command("Open a support ticket")
            )
            self.assertIsNone(
                pipeline._retrieve_for_open_command("Open file Unknown Doc")
            )

    def test_pipeline_resolve_source_links_only_links_uploaded_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ManualUploadStore(
                root / "uploads.sqlite3",
                root / "uploads",
                root / "dataset",
                root / "audit.jsonl",
            )
            staged = store.create_import(
                "Great-horned Owls.pdf",
                b"%PDF-1.4 owl",
                self._doc("OWL-1", "Great-horned Owls"),
                media_type="application/pdf",
            )
            store.review(staged["id"], "approve", "reviewer-1")

            pipeline = RAGPipeline.__new__(RAGPipeline)
            pipeline.upload_store = store

            links = pipeline._resolve_source_links(
                ["Great-horned Owls", "product_overview", "Great-horned Owls"]
            )
            self.assertEqual(list(links.keys()), ["Great-horned Owls"])
            self.assertEqual(links["Great-horned Owls"]["record_key"], "OWL-1")
            self.assertEqual(
                links["Great-horned Owls"]["url"],
                f"/datasets/imports/{staged['id']}/file",
            )

    def test_format_answer_hyperlinks_uploaded_sources_only(self):
        from src.frontend.components.chat import format_answer

        source_links = {
            "Great-horned Owls": {
                "filename": "Great-horned Owls.pdf",
                "record_key": "Great-horned Owls",
                "url": "/datasets/imports/imp-owl/file",
            }
        }
        bracketed = format_answer(
            "They hoot at dusk.\n\nSource: [Great-horned Owls | GREAT-HORNED OWLS]",
            source_links=source_links,
        )
        self.assertEqual(
            bracketed,
            "They hoot at dusk.\n\n"
            "*Source: [Great-horned Owls]"
            "(http://localhost:8000/datasets/imports/imp-owl/file)*",
        )
        renamed_file = format_answer(
            "Answer.\n\nSource: [page_01 | GREAT-HORNED OWLS], [page_01 | Summary]",
            source_links={
                "page_01": {
                    "filename": "page_01.pdf",
                    "record_key": "Great-horned Owls",
                    "url": "/datasets/imports/imp-owl/file",
                }
            },
        )
        self.assertEqual(
            renamed_file,
            "Answer.\n\n"
            "*Source: [Great-horned Owls]"
            "(http://localhost:8000/datasets/imports/imp-owl/file)*",
        )
        mixed = format_answer(
            "Answer.\n\nSource: Great-horned Owls, product_overview",
            source_links=source_links,
        )
        self.assertEqual(
            mixed,
            "Answer.\n\n"
            "*Source: [Great-horned Owls]"
            "(http://localhost:8000/datasets/imports/imp-owl/file), product_overview*",
        )
        unlinked = format_answer(
            "They hoot at dusk.\n\nSource: [Great-horned Owls | GREAT-HORNED OWLS]"
        )
        self.assertEqual(
            unlinked,
            "They hoot at dusk.\n\n*Source: Great-horned Owls*",
        )
        legacy_no_record_key = format_answer(
            "They hoot at dusk.\n\nSource: [Great-horned Owls | GREAT-HORNED OWLS]",
            source_links={
                "Great-horned Owls": {
                    "filename": "Great-horned Owls.pdf",
                    "title": "GREAT-HORNED OWLS",
                    "url": "/datasets/imports/imp-owl/file",
                }
            },
        )
        self.assertEqual(
            legacy_no_record_key,
            "They hoot at dusk.\n\n"
            "*Source: [Great-horned Owls]"
            "(http://localhost:8000/datasets/imports/imp-owl/file)*",
        )

    def test_format_answer_wraps_title_and_body_paragraphs_without_breaking_markdown(self):
        from src.frontend.components.chat import format_answer

        polar_bear = (
            'Here is the passage for "The Polar Bear":\n\n'
            "THE POLAR BEAR\n"
            "The polar bear makes its home in the cold and icy Arctic.\n\n"
            "Source: 013 - The Polar Bear"
        )
        self.assertEqual(
            format_answer(polar_bear),
            'Here is the passage for "The Polar Bear":\n\n'
            "THE POLAR BEAR\n\n"
            "The polar bear makes its home in the cold and icy Arctic.\n\n"
            "*Source: 013 - The Polar Bear*",
        )

        crow = (
            "The Crow\n"
            "You can find crows almost any place.\n"
            "Crows can live in forests.\n"
            "Source: 012 - The Crow"
        )
        self.assertEqual(
            format_answer(crow),
            "The Crow\n\n"
            "You can find crows almost any place.\n\n"
            "Crows can live in forests.\n\n"
            "*Source: 012 - The Crow*",
        )

        structured = (
            "- item one\n"
            "- item two\n\n"
            "| a | b |\n"
            "| - | - |\n\n"
            "> quote line 1\n"
            "> quote line 2\n\n"
            "```text\n"
            "line 1\n"
            "line 2\n"
            "```"
        )
        self.assertEqual(format_answer(structured), structured)

    def test_find_uploaded_files_returns_all_tied_matches_and_disambiguates(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ManualUploadStore(
                root / "uploads.sqlite3",
                root / "uploads",
                root / "dataset",
                root / "audit.jsonl",
            )
            first = store.create_import(
                "Introduction-1.pdf",
                b"%PDF-1.4 intro 1",
                self._doc("INTRO-1", "Introduction"),
                media_type="application/pdf",
            )
            store.review(first["id"], "approve", "reviewer-1")

            second = store.create_import(
                "Introduction-2.pdf",
                b"%PDF-1.4 intro 2",
                self._doc("INTRO-2", "Introduction"),
                media_type="application/pdf",
            )
            store.review(second["id"], "approve", "reviewer-1")

            pending_only = store.create_import(
                "Introduction-3.pdf",
                b"%PDF-1.4 intro 3",
                self._doc("INTRO-3", "Introduction"),
                media_type="application/pdf",
            )

            matches = store.find_uploaded_files("Introduction")
            self.assertEqual(len(matches), 2)
            self.assertEqual(
                {m["filename"] for m in matches},
                {"Introduction-1.pdf", "Introduction-2.pdf"},
            )
            self.assertNotIn(pending_only["id"], {m["import_id"] for m in matches})

            pipeline = RAGPipeline.__new__(RAGPipeline)
            pipeline.upload_store = store
            disambig = pipeline._disambiguate_open_command("Open Introduction")
            self.assertIsNotNone(disambig)
            self.assertEqual(len(disambig["clarification_options"]), 2)
            self.assertEqual(
                {opt["question"] for opt in disambig["clarification_options"]},
                {"Open Introduction-1.pdf", "Open Introduction-2.pdf"},
            )
            self.assertIsNone(pipeline._retrieve_for_open_command("Open Introduction"))

            unique = store.create_import(
                "Great-Horned Owls.pdf",
                b"%PDF-1.4 owl",
                self._doc("OWL-1", "Great-Horned Owls"),
                media_type="application/pdf",
            )
            store.review(unique["id"], "approve", "reviewer-1")
            self.assertIsNone(
                pipeline._disambiguate_open_command("Open Great-Horned Owls")
            )

    def test_extract_clarification_options_parses_option_lines(self):
        clean, options = _extract_clarification_options(
            "Multiple documents match your request. Which one do you mean?\n"
            "Option: Open Introduction-1.pdf\n"
            "- Option: Open Introduction-2.pdf\n"
        )
        self.assertEqual(
            clean,
            "Multiple documents match your request. Which one do you mean?",
        )
        self.assertEqual(
            options,
            [
                {"label": "Open Introduction-1.pdf", "question": "Open Introduction-1.pdf"},
                {"label": "Open Introduction-2.pdf", "question": "Open Introduction-2.pdf"},
            ],
        )

        normal_text = "Cats are small domestic mammals.\n\nSource: [Cats]"
        kept, none_opts = _extract_clarification_options(normal_text)
        self.assertEqual(kept, normal_text)
        self.assertEqual(none_opts, [])

    def test_categories_endpoint_prioritizes_upload_and_staged_categories(self):
        from fastapi.testclient import TestClient
        from src.api import conn as api_conn

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ManualUploadStore(
                root / "uploads.sqlite3",
                root / "uploads",
                root / "dataset",
                root / "audit.jsonl",
            )
            (root / "dataset" / "records" / "dailywarmups-1").mkdir(parents=True)
            staged = store.create_import(
                "notes.pdf",
                b"%PDF-1.4 notes",
                self._doc("NOTE-1", "Notes", category="biology-notes"),
                media_type="application/pdf",
            )
            rejected = store.create_import(
                "skip.pdf",
                b"%PDF-1.4 skip",
                self._doc("SKIP-1", "Skip", category="rejected-cat"),
                media_type="application/pdf",
            )
            store.review(rejected["id"], "reject", "reviewer-1")

            engine = Mock()
            engine.chunks = [
                {"category": "features"},
                {"category": "dailywarmups-1"},
                {"category": "product"},
            ]
            with patch.object(api_conn, "upload_store", store), patch.object(
                api_conn, "get_engine", return_value=engine
            ) as get_engine_mock:
                client = TestClient(api_conn.app)
                response = client.get("/categories")
                upload_response = client.get("/categories", params={"scope": "upload"})

            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                response.json()["categories"],
                ["biology-notes", "dailywarmups-1", "features", "product"],
            )
            self.assertEqual(upload_response.status_code, 200)
            self.assertEqual(
                upload_response.json(),
                {"categories": ["biology-notes", "dailywarmups-1"]},
            )
            get_engine_mock.assert_called_once()
            self.assertIsNotNone(staged["id"])

    def test_upload_popup_renders_searchable_category_selectbox(self):
        from streamlit.testing.v1 import AppTest

        with patch(
            "src.frontend.components.upload._load_existing_categories",
            return_value=["dailywarmups-1"],
        ):
            app = AppTest.from_function(UploadReviewQueueTests._run_review_app)
            app.session_state["pending_dataset_imports"] = []
            app.run()

        self.assertEqual(len(app.selectbox), 1)
        box = app.selectbox[0]
        self.assertEqual(box.label, "Category")
        self.assertEqual(box.options, ["dailywarmups-1"])
        self.assertEqual(box.value, "dailywarmups-1")


class MultiFileUploadApiTests(unittest.TestCase):
    @staticmethod
    def _doc(record_key: str, title: str, category: str = "hr"):
        from src.agent.ingestion.ocr import ExtractedDatasetDocument

        return ExtractedDatasetDocument.model_validate(
            {
                "record_key": record_key,
                "title": title,
                "category": category,
                "summary": f"Summary for {title}.",
                "sections": [{"heading": "Overview", "content": f"Details of {title}."}],
                "qa_pairs": [],
            }
        )

    def test_batch_upload_endpoint_stages_valid_files_and_reports_partial_errors(self):
        from fastapi.testclient import TestClient
        from src.api import conn as api_conn

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ManualUploadStore(
                root / "uploads.sqlite3",
                root / "uploads",
                root / "dataset",
                root / "audit.jsonl",
            )
            engine = Mock()
            engine.gateway = Mock()
            extracted_docs = [
                self._doc("DOC-1", "First Doc"),
                self._doc("DOC-2", "Second Doc"),
            ]
            with patch.object(api_conn, "upload_store", store), patch.object(
                api_conn, "get_engine", return_value=engine
            ), patch.object(
                api_conn, "extract_dataset_document", side_effect=extracted_docs
            ) as extract_mock:
                client = TestClient(api_conn.app)
                response = client.post(
                    "/datasets/imports/batch",
                    data={"category": "hr"},
                    files=[
                        ("files", ("first.txt", b"hello world", "text/plain")),
                        ("files", ("second.md", b"# Second", "application/octet-stream")),
                        ("files", ("bad.exe", b"binary", "application/octet-stream")),
                    ],
                )

            self.assertEqual(response.status_code, 200)
            payload = response.json()
            self.assertEqual(payload["total"], 3)
            self.assertEqual(payload["succeeded"], 2)
            self.assertEqual(payload["failed"], 1)
            self.assertEqual(extract_mock.call_count, 2)
            self.assertTrue(payload["results"][0]["ok"])
            self.assertTrue(payload["results"][1]["ok"])
            self.assertEqual(
                payload["results"][1]["import"]["media_type"], "text/markdown"
            )
            self.assertFalse(payload["results"][2]["ok"])
            self.assertEqual(payload["results"][2]["status_code"], 415)
            self.assertEqual(len(store.list_imports("pending")), 2)

    def test_batch_review_endpoint_approves_multiple_and_refreshes_once(self):
        from fastapi.testclient import TestClient
        from src.api import conn as api_conn

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ManualUploadStore(
                root / "uploads.sqlite3",
                root / "uploads",
                root / "dataset",
                root / "audit.jsonl",
            )
            first = store.create_import(
                "policy.txt", b"first", self._doc("REC-1", "First Policy")
            )
            second = store.create_import(
                "guide.txt", b"second", self._doc("REC-2", "Guide")
            )
            colliding = store.create_import(
                "policy.pdf", b"third", self._doc("REC-3", "Colliding Policy")
            )
            engine = Mock()
            with patch.object(api_conn, "upload_store", store), patch.object(
                api_conn, "get_engine", return_value=engine
            ):
                client = TestClient(api_conn.app)
                response = client.post(
                    "/datasets/imports/review-batch",
                    json={
                        "import_ids": [first["id"], second["id"], colliding["id"]],
                        "decision": "approve",
                        "reviewer": "hr-reviewer",
                        "reason": "Batch check",
                    },
                )

            self.assertEqual(response.status_code, 200)
            payload = response.json()
            self.assertEqual(payload["total"], 3)
            self.assertEqual(payload["succeeded"], 2)
            self.assertEqual(payload["failed"], 1)
            self.assertIsNone(payload["warning"])
            engine.refresh_knowledge.assert_called_once()
            self.assertTrue(payload["results"][0]["ok"])
            self.assertTrue(payload["results"][1]["ok"])
            self.assertFalse(payload["results"][2]["ok"])
            self.assertEqual(payload["results"][2]["status_code"], 409)
            self.assertIn("already exists", payload["results"][2]["error"])

    def test_update_extracted_endpoint_edits_pending_import_and_approves_edited_content(self):
        from fastapi.testclient import TestClient
        from src.api import conn as api_conn

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ManualUploadStore(
                root / "uploads.sqlite3",
                root / "uploads",
                root / "dataset",
                root / "audit.jsonl",
            )
            staged = store.create_import(
                "policy.txt", b"original", self._doc("REC-1", "Original Title")
            )
            updated_extracted = {
                **staged["extracted"],
                "title": "Updated Title",
                "summary": "Updated summary text.",
                "sections": [
                    {"heading": "Overview", "content": "Updated section content."}
                ],
            }
            with patch.object(api_conn, "upload_store", store):
                client = TestClient(api_conn.app)
                missing_resp = client.put(
                    "/datasets/imports/does-not-exist",
                    json={"extracted": updated_extracted, "editor": "alice"},
                )
                self.assertEqual(missing_resp.status_code, 404)

                put_resp = client.put(
                    f"/datasets/imports/{staged['id']}",
                    json={"extracted": updated_extracted, "editor": "alice"},
                )
                self.assertEqual(put_resp.status_code, 200)
                saved = put_resp.json()
                self.assertEqual(saved["extracted"]["title"], "Updated Title")
                self.assertEqual(
                    saved["extracted"]["summary"], "Updated summary text."
                )
                self.assertTrue(
                    any(
                        ev["event"] == "edited"
                        and ev["import_id"] == staged["id"]
                        and ev["actor"] == "alice"
                        for ev in store.list_audit_events()
                    )
                )

                store.review(staged["id"], "approve", "reviewer-1")
                category_slug = saved["extracted"]["category"]
                dataset_text = (
                    root / "dataset" / "records" / category_slug / "policy.txt"
                ).read_text(encoding="utf-8")
                self.assertIn("# Updated Title", dataset_text)
                self.assertIn("Updated summary text.", dataset_text)
                self.assertIn("Updated section content.", dataset_text)

                conflict_resp = client.put(
                    f"/datasets/imports/{staged['id']}",
                    json={"extracted": updated_extracted, "editor": "alice"},
                )
                self.assertEqual(conflict_resp.status_code, 409)


if __name__ == "__main__":
    unittest.main()
