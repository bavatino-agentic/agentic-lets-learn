import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import tiktoken

from src.agent.rag.indexer import load_or_build_index
from src.agent.rag.pipeline import RAGPipeline


class RAGRefreshTests(unittest.TestCase):
    def test_build_index_chunks_documents_with_tokenizer(self):
        encoding = tiktoken.Encoding(
            name="test-bytes",
            pat_str=r"(?s).",
            mergeable_ranks={bytes([i]): i for i in range(256)},
            special_tokens={},
        )
        encoder = Mock()
        encoder.encode.return_value.tolist.return_value = [[0.1, 0.2]]
        collection = Mock()
        collection.get.return_value = {"ids": []}
        database = Mock()
        database.get_or_create_collection.return_value = collection

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            dataset = root / "dataset"
            dataset.mkdir()
            (dataset / "example.txt").write_text("Example document.", encoding="utf-8")
            with (
                patch("src.agent.rag.documents.DATASET_DIR", dataset),
                patch("src.agent.rag.indexer.CHECKSUM_PATH", root / "checksum.txt"),
                patch("src.agent.rag.indexer.CHUNKS_PATH", root / "chunks.pkl"),
                patch("src.agent.rag.indexer.chromadb.PersistentClient", return_value=database),
                patch("tiktoken.get_encoding", return_value=encoding),
            ):
                chunks, _, _ = load_or_build_index(encoder)

        self.assertEqual(chunks[0]["text"], "Example document.")
        collection.add.assert_called_once()

    def test_changed_dataset_reloads_index_and_retriever(self):
        pipeline = object.__new__(RAGPipeline)
        pipeline.refresh_lock = __import__("threading").Lock()
        pipeline.system_prompt = "old"
        pipeline.user_template = "old"
        pipeline.index_checksum = "old:lets-talk:v2"
        pipeline.encoder = Mock()
        pipeline.reranker = Mock()
        new_collection = Mock()
        pipeline.chunks = []
        pipeline.database = Mock()
        pipeline.collection = Mock()
        pipeline.retriever = Mock()

        with (
            patch("src.agent.rag.pipeline.load_prompts", return_value=("new", "new")),
            patch("src.agent.rag.pipeline.dataset_checksum", return_value="new"),
            patch(
                "src.agent.rag.pipeline.load_or_build_index",
                return_value=(
                    [{
                        "text": "new",
                        "doc_id": "new",
                        "chunk_idx": 0,
                        "category": "product",
                    }],
                    Mock(),
                    new_collection,
                ),
            ),
        ):
            pipeline.refresh_knowledge()

        self.assertEqual(pipeline.system_prompt, "new")
        self.assertEqual(pipeline.user_template, "new")
        self.assertEqual(pipeline.chunks[0]["text"], "new")
        self.assertIs(pipeline.collection, new_collection)
        self.assertIs(pipeline.retriever.collection, new_collection)


if __name__ == "__main__":
    unittest.main()
