"""Persistent vector-index construction and loading."""

import pickle

import chromadb

from src.agent.rag.documents import dataset_checksum, load_chunks
from src.agent.settings import (
    CHECKSUM_PATH,
    CHROMA_PATH,
    CHUNKS_PATH,
    COLLECTION_NAME,
)


INDEX_FORMAT = 3


def load_or_build_index(encoder):
    checksum = f"{dataset_checksum()}:{COLLECTION_NAME}:v{INDEX_FORMAT}"
    saved_checksum = CHECKSUM_PATH.read_text().strip() if CHECKSUM_PATH.exists() else ""

    if checksum == saved_checksum and CHUNKS_PATH.exists():
        print("Loading existing index from disk...")
        chunks = pickle.loads(CHUNKS_PATH.read_bytes())
        database = chromadb.PersistentClient(path=CHROMA_PATH)
        collection = database.get_collection(COLLECTION_NAME)
        print(f"Index loaded — {len(chunks)} chunks.")
        return chunks, database, collection

    print("Building index (first run or dataset changed)...")
    chunks = load_chunks()
    database = chromadb.PersistentClient(path=CHROMA_PATH)
    collection = database.get_or_create_collection(COLLECTION_NAME)
    existing_ids = collection.get(include=[])["ids"]
    if existing_ids:
        collection.delete(ids=existing_ids)
    texts = [chunk["text"] for chunk in chunks]
    ids = [f"{chunk['doc_id']}_{chunk['chunk_idx']}" for chunk in chunks]
    metadatas = [
        {key: value for key, value in chunk.items() if key != "text"}
        for chunk in chunks
    ]

    print(f"Embedding {len(texts)} chunks...")
    embeddings = encoder.encode(texts, show_progress_bar=True).tolist()
    collection.add(documents=texts, embeddings=embeddings, ids=ids, metadatas=metadatas)

    CHUNKS_PATH.write_bytes(pickle.dumps(chunks))
    CHECKSUM_PATH.write_text(checksum)
    print("Index built and saved to disk.")
    return chunks, database, collection


if __name__ == "__main__":
    from src.agent.models.semantic import create_encoder

    chunks, _, _ = load_or_build_index(create_encoder())
    print(f"Index ready with {len(chunks)} chunks.")
