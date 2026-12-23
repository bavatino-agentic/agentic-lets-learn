"""Dataset loading, cleaning, chunking, and integrity helpers."""

import glob
import hashlib
import re
from pathlib import Path

from langchain_text_splitters import RecursiveCharacterTextSplitter

from src.agent.settings import CHUNK_OVERLAP, CHUNK_SIZE, DATASET_DIR


def dataset_checksum() -> str:
    files = sorted(glob.glob(str(DATASET_DIR / "**" / "*.txt"), recursive=True))
    digest = hashlib.md5()
    for filepath in files:
        digest.update(filepath.encode())
        digest.update(Path(filepath).read_bytes())
    return digest.hexdigest()


def load_chunks() -> list[dict]:
    splitter = RecursiveCharacterTextSplitter.from_tiktoken_encoder(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    chunks = []
    for filepath in glob.glob(str(DATASET_DIR / "**" / "*.txt"), recursive=True):
        path = Path(filepath)
        raw = path.read_text(encoding="utf-8").strip()
        if not raw:
            continue
        chunk_index = 0
        for section_name, section_text in _sectioned_document(raw):
            cleaned = re.sub(r"[ \t]+\n", "\n", section_text).strip()
            for chunk in splitter.split_text(cleaned):
                chunks.append(
                    {
                        "text": chunk,
                        "doc_id": path.stem,
                        "category": path.parent.name,
                        "section": section_name,
                        "chunk_idx": chunk_index,
                        "filepath": filepath,
                    }
                )
                chunk_index += 1
    return chunks


def format_context(chunks: list[dict]) -> str:
    return "\n\n---\n\n".join(
        f"[{chunk['meta']['doc_id']}]\n"
        f"Section: {chunk['meta'].get('section', 'document')}\n"
        f"{chunk['text']}"
        for chunk in chunks
    )


def _sectioned_document(raw: str) -> list[tuple[str, str]]:
    lines = raw.splitlines()
    sections: list[tuple[str, list[str]]] = []
    heading = "document"
    body: list[str] = []
    for line in lines:
        match = re.match(r"^#{1,3}\s+(.+?)\s*$", line)
        if not match:
            body.append(line)
            continue
        if body:
            sections.append((heading, body))
        heading = match.group(1).strip()
        body = [heading]
    if body:
        sections.append((heading, body))
    return [
        (name, re.sub(r"\n{3,}", "\n\n", "\n".join(content)))
        for name, content in sections
    ]
