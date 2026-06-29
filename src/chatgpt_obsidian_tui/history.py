from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Literal


DEFAULT_CONVERSATION_TITLE = "New conversation"
MESSAGE_PREVIEW_LENGTH = 80
TITLE_MAX_LENGTH = 60


@dataclass(slots=True)
class ConversationSummary:
    id: int
    title: str
    created_at: str
    updated_at: str
    last_message_preview: str | None
    message_count: int


@dataclass(slots=True)
class StoredMessage:
    id: int
    conversation_id: int
    role: Literal["user", "assistant", "system", "developer"]
    content: str
    created_at: str


class ConversationHistoryStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path.expanduser().resolve()

    def initialize(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_messages_conversation_id
                ON messages(conversation_id, id);

                CREATE INDEX IF NOT EXISTS idx_conversations_updated_at
                ON conversations(updated_at DESC, id DESC);
                """
            )

    def create_conversation(self, title: str = DEFAULT_CONVERSATION_TITLE) -> ConversationSummary:
        with self._connect() as connection:
            cursor = connection.execute(
                "INSERT INTO conversations (title) VALUES (?)",
                (title,),
            )
            conversation_id = int(cursor.lastrowid)

        summary = self.get_conversation(conversation_id)
        if summary is None:
            raise RuntimeError("Failed to create conversation.")
        return summary

    def get_conversation(self, conversation_id: int) -> ConversationSummary | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT
                    c.id,
                    c.title,
                    c.created_at,
                    c.updated_at,
                    (
                        SELECT content
                        FROM messages AS m
                        WHERE m.conversation_id = c.id
                        ORDER BY m.id DESC
                        LIMIT 1
                    ) AS last_message_preview,
                    (
                        SELECT COUNT(*)
                        FROM messages AS m2
                        WHERE m2.conversation_id = c.id
                    ) AS message_count
                FROM conversations AS c
                WHERE c.id = ?
                """,
                (conversation_id,),
            ).fetchone()

        return self._row_to_summary(row) if row else None

    def list_conversations(self, limit: int = 100) -> list[ConversationSummary]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT
                    c.id,
                    c.title,
                    c.created_at,
                    c.updated_at,
                    (
                        SELECT content
                        FROM messages AS m
                        WHERE m.conversation_id = c.id
                        ORDER BY m.id DESC
                        LIMIT 1
                    ) AS last_message_preview,
                    (
                        SELECT COUNT(*)
                        FROM messages AS m2
                        WHERE m2.conversation_id = c.id
                    ) AS message_count
                FROM conversations AS c
                ORDER BY c.updated_at DESC, c.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

        return [self._row_to_summary(row) for row in rows]

    def load_messages(self, conversation_id: int) -> list[StoredMessage]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, conversation_id, role, content, created_at
                FROM messages
                WHERE conversation_id = ?
                ORDER BY id ASC
                """,
                (conversation_id,),
            ).fetchall()

        return [
            StoredMessage(
                id=int(row["id"]),
                conversation_id=int(row["conversation_id"]),
                role=row["role"],
                content=row["content"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def append_message(
        self,
        conversation_id: int,
        role: Literal["user", "assistant", "system", "developer"],
        content: str,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO messages (conversation_id, role, content)
                VALUES (?, ?, ?)
                """,
                (conversation_id, role, content),
            )
            connection.execute(
                """
                UPDATE conversations
                SET updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (conversation_id,),
            )

    def update_conversation_title(self, conversation_id: int, title: str) -> None:
        normalized = build_conversation_title(title)
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE conversations
                SET title = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (normalized, conversation_id),
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def _row_to_summary(row: sqlite3.Row) -> ConversationSummary:
        preview = row["last_message_preview"]
        normalized_preview = normalize_preview(preview) if preview else None

        return ConversationSummary(
            id=int(row["id"]),
            title=row["title"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            last_message_preview=normalized_preview,
            message_count=int(row["message_count"]),
        )


def build_conversation_title(content: str) -> str:
    normalized = " ".join(content.split())
    if not normalized:
        return DEFAULT_CONVERSATION_TITLE
    if len(normalized) <= TITLE_MAX_LENGTH:
        return normalized
    return f"{normalized[: TITLE_MAX_LENGTH - 1].rstrip()}…"


def normalize_preview(content: str) -> str:
    normalized = " ".join(content.split())
    if len(normalized) <= MESSAGE_PREVIEW_LENGTH:
        return normalized
    return f"{normalized[: MESSAGE_PREVIEW_LENGTH - 1].rstrip()}…"
