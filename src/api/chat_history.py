"""Local persistent chat history shared by this application instance."""

import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


DATABASE_PATH = Path(__file__).resolve().parents[2] / "data" / "chat_history.sqlite3"


def _connect():
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize():
    with closing(_connect()) as connection, connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS chats (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
                role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                metadata TEXT
            )"""
        )


def create_chat(messages):
    first_question = next(message["content"] for message in messages if message["role"] == "user")
    title = " ".join(first_question.split())[:70]
    chat_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    with closing(_connect()) as connection, connection:
        connection.execute(
            "INSERT INTO chats (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (chat_id, title, now, now),
        )
        connection.executemany(
            "INSERT INTO messages (chat_id, role, content, metadata) VALUES (?, ?, ?, ?)",
            [
                (chat_id, message["role"], message["content"],
                 json.dumps(message["meta"], ensure_ascii=False) if "meta" in message else None)
                for message in messages
            ],
        )
    return chat_id


def append_message(chat_id, message):
    metadata = json.dumps(message["meta"], ensure_ascii=False) if "meta" in message else None
    with closing(_connect()) as connection, connection:
        connection.execute(
            "INSERT INTO messages (chat_id, role, content, metadata) VALUES (?, ?, ?, ?)",
            (chat_id, message["role"], message["content"], metadata),
        )
        connection.execute(
            "UPDATE chats SET updated_at = ? WHERE id = ?",
            (datetime.now(timezone.utc).isoformat(), chat_id),
        )


def list_chats():
    with closing(_connect()) as connection:
        return [
            {"id": chat_id, "title": title, "updated_at": updated_at}
            for chat_id, title, updated_at in connection.execute(
                "SELECT id, title, updated_at FROM chats ORDER BY updated_at DESC, id"
            )
        ]


def load_messages(chat_id):
    with closing(_connect()) as connection:
        rows = connection.execute(
            "SELECT role, content, metadata FROM messages WHERE chat_id = ? ORDER BY id",
            (chat_id,),
        ).fetchall()
    messages = []
    for role, content, metadata in rows:
        message = {"role": role, "content": content}
        if metadata is not None:
            message["meta"] = json.loads(metadata)
        messages.append(message)
    return messages


def compact() -> tuple[int, int]:
    """VACUUM the chat history SQLite database and return (bytes_before, bytes_after)."""
    if not DATABASE_PATH.exists():
        return 0, 0
    before = DATABASE_PATH.stat().st_size
    connection = sqlite3.connect(DATABASE_PATH, isolation_level=None, timeout=10)
    try:
        connection.execute("VACUUM")
    finally:
        connection.close()
    after = DATABASE_PATH.stat().st_size
    return before, after
