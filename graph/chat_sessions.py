"""
chat_sessions is an app-owned table, deliberately separate from LangGraph's own
checkpoint tables. PostgresSaver.list() can only enumerate checkpoints *within*
a thread_id you already know — it has no concept of "all threads for user X".
So we maintain that mapping ourselves:

    chat_sessions(user_id, thread_id, title, repo_url, created_at, updated_at)

This table is intentionally dumb — it's an index, not a source of truth for
interview state. The actual graph state for each thread_id lives entirely in
PostgresSaver's checkpoint tables.
"""
import uuid
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row


DDL_TABLE = """
CREATE TABLE IF NOT EXISTS chat_sessions (
    thread_id   UUID PRIMARY KEY,
    user_id     TEXT NOT NULL,
    title       TEXT NOT NULL DEFAULT 'New interview',
    repo_url    TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""

DDL_INDEX = """
CREATE INDEX IF NOT EXISTS idx_chat_sessions_user_id
    ON chat_sessions (user_id, updated_at DESC);
"""

def ensure_schema(conn: psycopg.Connection) -> None:
    """Idempotent — safe to call on every app boot, mirrors checkpointer.setup()."""
    with conn.cursor() as cur:
        cur.execute(DDL_TABLE)
        cur.execute(DDL_INDEX)
    conn.commit()


def create_session(conn: psycopg.Connection, user_id: str, title: str = "New interview") -> str:
    """Creates a new row and returns the freshly minted thread_id (as str)."""
    thread_id = str(uuid.uuid4())
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO chat_sessions (thread_id, user_id, title)
            VALUES (%s, %s, %s)
            """,
            (thread_id, user_id, title),
        )
    conn.commit()
    return thread_id


def list_sessions(conn: psycopg.Connection, user_id: str, limit: int = 50) -> list[dict]:
    """Most recently updated first — what the sidebar renders."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT thread_id, title, repo_url, created_at, updated_at
            FROM chat_sessions
            WHERE user_id = %s
            ORDER BY updated_at DESC
            LIMIT %s
            """,
            (user_id, limit),
        )
        return cur.fetchall()


def touch_session(
    conn: psycopg.Connection,
    thread_id: str,
    title: str | None = None,
    repo_url: str | None = None,
) -> None:
    """
    Bumps updated_at (so the sidebar re-sorts to the top on activity) and
    optionally updates title/repo_url — e.g. once the repo analysis completes
    and we know a better title than "New interview".
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE chat_sessions
            SET updated_at = %s,
                title = COALESCE(%s, title),
                repo_url = COALESCE(%s, repo_url)
            WHERE thread_id = %s
            """,
            (datetime.now(timezone.utc), title, repo_url, thread_id),
        )
    conn.commit()


def delete_session(conn: psycopg.Connection, thread_id: str) -> None:
    """Removes the index row only. Caller is responsible for also calling
    checkpointer.delete_thread(thread_id) to clean up graph state."""
    with conn.cursor() as cur:
        cur.execute("DELETE FROM chat_sessions WHERE thread_id = %s", (thread_id,))
    conn.commit()
