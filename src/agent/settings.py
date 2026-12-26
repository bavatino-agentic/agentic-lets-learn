"""Shared RAG configuration and paths."""

from pathlib import Path

from dotenv import load_dotenv

from src.paths import DATA_DIR, ENV_FILE, seed_user_data

BASE_DIR = Path(__file__).resolve().parents[2]
seed_user_data()
load_dotenv(ENV_FILE)


DATASET_DIR = DATA_DIR / "dataset"
SYSTEM_DATASET_DIR = DATASET_DIR / "system"
EDGE_CASES_FILE = SYSTEM_DATASET_DIR / "edge_cases.json"
POLICIES_FILE = SYSTEM_DATASET_DIR / "policies.json"
SUGGESTIONS_FILE = SYSTEM_DATASET_DIR / "suggestions.json"
POLICY_PROPOSALS_FILE = DATA_DIR / "policy_proposals.jsonl"
EDGE_CASE_PROPOSALS_FILE = DATA_DIR / "edge_case_proposals.jsonl"
UPLOAD_DIR = DATA_DIR / "uploads"
UPLOAD_DB_PATH = DATA_DIR / "manual_uploads.sqlite3"
UPLOAD_AUDIT_FILE = DATA_DIR / "upload_audit.jsonl"
PROMPTS_DIR = DATA_DIR / "prompts"
INDEX_DIR = DATA_DIR / "index_store"
REVIEW_FILE = DATA_DIR / "review_queue.jsonl"
FEEDBACK_FILE = DATA_DIR / "feedback.jsonl"
LEARNED_DOCUMENT = SYSTEM_DATASET_DIR / "product" / "reviewed_answers.txt"
CHROMA_PATH = str(INDEX_DIR / "chroma_db")
CHUNKS_PATH = INDEX_DIR / "chunks.pkl"
CHECKSUM_PATH = INDEX_DIR / "dataset_checksum.txt"
COLLECTION_NAME = "lets-talk"

CHUNK_SIZE = 300
CHUNK_OVERLAP = 50
EMBED_MODEL = "BAAI/bge-small-en-v1.5"
RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
TOP_K_RETRIEVE = 8
HYBRID_CANDIDATE_K = 20
RRF_K = 60
TOP_K = 4
MIN_RERANK_SCORE = -9.0
PROMPT_VERSION = "cooking"
TEMPERATURE = 0.0
MAX_TOKENS = 4000
RETRY_MAX_TOKENS = 6000

INDEX_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(exist_ok=True)
