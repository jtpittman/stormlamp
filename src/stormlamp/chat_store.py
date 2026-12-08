"""SQLite persistence for server-synced household AI chat history, 1-tap profiles, and settings.

Stores profiles, chat threads, messages (with collapsible reasoning, attached photo data URLs,
and grounded source metadata), and appliance UI preferences in `$CORPUS_ROOT/index/chats.sqlite`.
Degrades cleanly without crashing when `/corpus` is mounted strictly `:ro` (e.g. Lite mode).
"""

from __future__ import annotations

import errno
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

SHARED_PROFILE_ID = "shared"
SHARED_PROFILE_NAME = "Shared"
MAX_PROFILE_NAME_LEN = 40
MAX_THREAD_TITLE_LEN = 120
MAX_IMAGE_DATA_URL_CHARS = 2_800_000


class ChatStoreError(Exception):
    """Base error for household chat store operations."""


class ChatStoreReadOnlyError(ChatStoreError):
    """Raised when attempting to mutate chat state on a read-only filesystem."""


def derive_thread_title(text: str) -> str:
    """Build a short plain-language thread title from the first user message."""
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return "Photo question"
    if len(cleaned) <= 64:
        return cleaned
    cut = cleaned[:61].rsplit(" ", 1)[0].strip()
    return (cut or cleaned[:61]) + "..."


def _is_readonly_sqlite_error(exc: BaseException) -> bool:
    if isinstance(exc, PermissionError):
        return True
    if isinstance(exc, OSError) and exc.errno in {errno.EROFS, errno.EACCES, errno.EPERM}:
        return True
    if isinstance(exc, sqlite3.OperationalError):
        msg = str(exc).lower()
        return "readonly" in msg or "read-only" in msg or "unable to open database" in msg
    return False


class HouseholdChatStore:
    """Thread-safe SQLite store for household profiles, chat threads, and appliance settings."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self._initialized = False

    def is_writable(self) -> bool:
        """Return True if `$CORPUS_ROOT/index/chats.sqlite` can be created or updated."""
        parent = self.db_path.parent
        try:
            if self.db_path.exists():
                return os.access(self.db_path, os.W_OK) and os.access(parent, os.W_OK)
            if parent.exists():
                return os.access(parent, os.W_OK)
            probe = parent
            while not probe.exists() and probe.parent != probe:
                probe = probe.parent
            return os.access(probe, os.W_OK)
        except OSError:
            return False

    def _connect(self, *, write: bool) -> sqlite3.Connection:
        if not write and not self.db_path.is_file():
            raise FileNotFoundError(str(self.db_path))
        if write:
            try:
                self.db_path.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                if _is_readonly_sqlite_error(exc):
                    raise ChatStoreReadOnlyError(
                        "Chat history storage is read-only on this Stormlamp."
                    ) from exc
                raise
        try:
            if write:
                conn = sqlite3.connect(str(self.db_path), timeout=5.0)
            else:
                uri = f"file:{self.db_path.as_posix()}?mode=ro"
                conn = sqlite3.connect(uri, uri=True, timeout=5.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA busy_timeout = 5000")
            if write:
                conn.execute("PRAGMA journal_mode = WAL")
                conn.execute("PRAGMA synchronous = NORMAL")
            return conn
        except (sqlite3.Error, OSError) as exc:
            if write and _is_readonly_sqlite_error(exc):
                raise ChatStoreReadOnlyError(
                    "Chat history storage is read-only on this Stormlamp."
                ) from exc
            raise

    def _ensure_schema_locked(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS profiles (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                sort_order INTEGER NOT NULL DEFAULT 100,
                created_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS threads (
                id TEXT PRIMARY KEY,
                profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                model TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_threads_profile_updated
                ON threads(profile_id, updated_at DESC);

            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
                seq INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                reasoning TEXT NOT NULL DEFAULT '',
                image_data_url TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                meta_json TEXT NOT NULL DEFAULT '{}',
                created_at INTEGER NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_messages_thread_seq
                ON messages(thread_id, seq ASC);

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        now = int(time.time())
        conn.execute(
            """
            INSERT OR IGNORE INTO profiles (id, name, sort_order, created_at)
            VALUES (?, ?, 0, ?)
            """,
            (SHARED_PROFILE_ID, SHARED_PROFILE_NAME, now),
        )
        conn.commit()
        self._initialized = True

    def _open_for_write_locked(self) -> sqlite3.Connection:
        conn = self._connect(write=True)
        if not self._initialized:
            try:
                self._ensure_schema_locked(conn)
            except (sqlite3.Error, OSError) as exc:
                conn.close()
                if _is_readonly_sqlite_error(exc):
                    raise ChatStoreReadOnlyError(
                        "Chat history storage is read-only on this Stormlamp."
                    ) from exc
                raise
        return conn

    def _open_for_read_or_init_locked(self) -> sqlite3.Connection | None:
        if self.is_writable():
            try:
                return self._open_for_write_locked()
            except ChatStoreReadOnlyError:
                pass
        if not self.db_path.is_file():
            return None
        try:
            return self._connect(write=False)
        except (sqlite3.Error, OSError):
            return None

    def _default_shared_profile(self) -> dict[str, Any]:
        return {
            "id": SHARED_PROFILE_ID,
            "name": SHARED_PROFILE_NAME,
            "is_shared": True,
            "thread_count": 0,
            "created_at": 0,
        }

    def status(self) -> dict[str, Any]:
        writable = self.is_writable()
        with self._lock:
            conn = self._open_for_read_or_init_locked()
            if conn is None:
                return {
                    "writable": writable,
                    "db_path": str(self.db_path),
                    "db_bytes": 0,
                    "profile_count": 1,
                    "thread_count": 0,
                    "message_count": 0,
                }
            try:
                p_cnt = int(conn.execute("SELECT COUNT(*) FROM profiles").fetchone()[0])
                t_cnt = int(conn.execute("SELECT COUNT(*) FROM threads").fetchone()[0])
                m_cnt = int(conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0])
            except sqlite3.Error:
                p_cnt, t_cnt, m_cnt = 1, 0, 0
            finally:
                conn.close()
        db_bytes = self.db_path.stat().st_size if self.db_path.is_file() else 0
        return {
            "writable": writable,
            "db_path": str(self.db_path),
            "db_bytes": db_bytes,
            "profile_count": max(1, p_cnt),
            "thread_count": t_cnt,
            "message_count": m_cnt,
        }

    def list_profiles(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._open_for_read_or_init_locked()
            if conn is None:
                return [self._default_shared_profile()]
            try:
                rows = conn.execute(
                    """
                    SELECT p.id, p.name, p.created_at, COUNT(t.id) AS thread_count
                    FROM profiles p
                    LEFT JOIN threads t ON t.profile_id = p.id
                    GROUP BY p.id
                    ORDER BY p.sort_order ASC, p.created_at ASC, p.name COLLATE NOCASE ASC
                    """
                ).fetchall()
            except sqlite3.Error:
                return [self._default_shared_profile()]
            finally:
                conn.close()
        if not rows:
            return [self._default_shared_profile()]
        return [
            {
                "id": str(r["id"]),
                "name": str(r["name"]),
                "is_shared": str(r["id"]) == SHARED_PROFILE_ID,
                "thread_count": int(r["thread_count"]),
                "created_at": int(r["created_at"]),
            }
            for r in rows
        ]

    def create_profile(self, name: str) -> dict[str, Any]:
        cleaned = re.sub(r"\s+", " ", name).strip()
        if not cleaned or len(cleaned) > MAX_PROFILE_NAME_LEN:
            raise ValueError(f"Profile name must be 1 to {MAX_PROFILE_NAME_LEN} characters.")
        slug_base = re.sub(r"[^a-z0-9]+", "-", cleaned.lower()).strip("-")[:20] or "member"
        profile_id = f"{slug_base}-{uuid.uuid4().hex[:6]}"
        now = int(time.time())
        with self._lock:
            conn = self._open_for_write_locked()
            try:
                existing = conn.execute(
                    "SELECT id FROM profiles WHERE name = ? COLLATE NOCASE",
                    (cleaned,),
                ).fetchone()
                if existing is not None:
                    raise ValueError(f"A profile named {cleaned!r} already exists.")
                conn.execute(
                    """
                    INSERT INTO profiles (id, name, sort_order, created_at)
                    VALUES (?, ?, 100, ?)
                    """,
                    (profile_id, cleaned, now),
                )
                conn.commit()
            finally:
                conn.close()
        return {
            "id": profile_id,
            "name": cleaned,
            "is_shared": False,
            "thread_count": 0,
            "created_at": now,
        }

    def rename_profile(self, profile_id: str, name: str) -> dict[str, Any]:
        if profile_id == SHARED_PROFILE_ID:
            raise ValueError("The Shared household profile cannot be renamed.")
        cleaned = re.sub(r"\s+", " ", name).strip()
        if not cleaned or len(cleaned) > MAX_PROFILE_NAME_LEN:
            raise ValueError(f"Profile name must be 1 to {MAX_PROFILE_NAME_LEN} characters.")
        with self._lock:
            conn = self._open_for_write_locked()
            try:
                row = conn.execute(
                    "SELECT id, created_at FROM profiles WHERE id = ?",
                    (profile_id,),
                ).fetchone()
                if row is None:
                    raise KeyError(f"Profile {profile_id!r} not found.")
                dup = conn.execute(
                    "SELECT id FROM profiles WHERE name = ? COLLATE NOCASE AND id != ?",
                    (cleaned, profile_id),
                ).fetchone()
                if dup is not None:
                    raise ValueError(f"A profile named {cleaned!r} already exists.")
                conn.execute("UPDATE profiles SET name = ? WHERE id = ?", (cleaned, profile_id))
                t_cnt = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM threads WHERE profile_id = ?",
                        (profile_id,),
                    ).fetchone()[0]
                )
                conn.commit()
            finally:
                conn.close()
        return {
            "id": profile_id,
            "name": cleaned,
            "is_shared": False,
            "thread_count": t_cnt,
            "created_at": int(row["created_at"]),
        }

    def delete_profile(self, profile_id: str) -> None:
        if profile_id == SHARED_PROFILE_ID:
            raise ValueError("The Shared household profile cannot be removed.")
        with self._lock:
            conn = self._open_for_write_locked()
            try:
                cur = conn.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
                conn.commit()
                if cur.rowcount == 0:
                    raise KeyError(f"Profile {profile_id!r} not found.")
            finally:
                conn.close()

    def list_threads(
        self, profile_id: str = SHARED_PROFILE_ID, *, limit: int = 100
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(500, limit))
        with self._lock:
            conn = self._open_for_read_or_init_locked()
            if conn is None:
                return []
            try:
                rows = conn.execute(
                    """
                    SELECT t.id, t.profile_id, t.title, t.model, t.created_at, t.updated_at,
                           COUNT(m.id) AS message_count
                    FROM threads t
                    LEFT JOIN messages m ON m.thread_id = t.id
                    WHERE t.profile_id = ?
                    GROUP BY t.id
                    ORDER BY t.updated_at DESC, t.rowid DESC
                    LIMIT ?
                    """,
                    (profile_id, safe_limit),
                ).fetchall()
            except sqlite3.Error:
                return []
            finally:
                conn.close()
        return [
            {
                "id": str(r["id"]),
                "profile_id": str(r["profile_id"]),
                "title": str(r["title"]),
                "model": str(r["model"]),
                "message_count": int(r["message_count"]),
                "created_at": int(r["created_at"]),
                "updated_at": int(r["updated_at"]),
            }
            for r in rows
        ]

    def create_thread(
        self,
        profile_id: str = SHARED_PROFILE_ID,
        *,
        title: str = "New chat",
        model: str = "",
    ) -> dict[str, Any]:
        clean_title = (re.sub(r"\s+", " ", title).strip() or "New chat")[:MAX_THREAD_TITLE_LEN]
        thread_id = uuid.uuid4().hex[:16]
        now = int(time.time())
        with self._lock:
            conn = self._open_for_write_locked()
            try:
                prof = conn.execute(
                    "SELECT id FROM profiles WHERE id = ?",
                    (profile_id,),
                ).fetchone()
                target_profile = str(prof["id"]) if prof is not None else SHARED_PROFILE_ID
                conn.execute(
                    """
                    INSERT INTO threads (id, profile_id, title, model, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (thread_id, target_profile, clean_title, model.strip()[:256], now, now),
                )
                conn.commit()
            finally:
                conn.close()
        return {
            "id": thread_id,
            "profile_id": target_profile,
            "title": clean_title,
            "model": model.strip()[:256],
            "message_count": 0,
            "created_at": now,
            "updated_at": now,
        }

    def get_thread(self, thread_id: str) -> dict[str, Any] | None:
        with self._lock:
            conn = self._open_for_read_or_init_locked()
            if conn is None:
                return None
            try:
                t_row = conn.execute(
                    """
                    SELECT id, profile_id, title, model, created_at, updated_at
                    FROM threads
                    WHERE id = ?
                    """,
                    (thread_id,),
                ).fetchone()
                if t_row is None:
                    return None
                m_rows = conn.execute(
                    """
                    SELECT id, seq, role, content, reasoning, image_data_url, model,
                           meta_json, created_at
                    FROM messages
                    WHERE thread_id = ?
                    ORDER BY seq ASC, rowid ASC
                    """,
                    (thread_id,),
                ).fetchall()
            except sqlite3.Error:
                return None
            finally:
                conn.close()

        messages: list[dict[str, Any]] = []
        for m in m_rows:
            try:
                meta = json.loads(str(m["meta_json"]) or "{}")
            except ValueError:
                meta = {}
            messages.append(
                {
                    "id": str(m["id"]),
                    "seq": int(m["seq"]),
                    "role": str(m["role"]),
                    "content": str(m["content"]),
                    "reasoning": str(m["reasoning"]),
                    "image_data_url": str(m["image_data_url"]),
                    "model": str(m["model"]),
                    "meta": meta if isinstance(meta, dict) else {},
                    "created_at": int(m["created_at"]),
                }
            )
        return {
            "id": str(t_row["id"]),
            "profile_id": str(t_row["profile_id"]),
            "title": str(t_row["title"]),
            "model": str(t_row["model"]),
            "message_count": len(messages),
            "created_at": int(t_row["created_at"]),
            "updated_at": int(t_row["updated_at"]),
            "messages": messages,
        }

    def update_thread(
        self,
        thread_id: str,
        *,
        title: str | None = None,
        profile_id: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        now = int(time.time())
        with self._lock:
            conn = self._open_for_write_locked()
            try:
                row = conn.execute(
                    "SELECT id, profile_id, title, model, created_at FROM threads WHERE id = ?",
                    (thread_id,),
                ).fetchone()
                if row is None:
                    raise KeyError(f"Thread {thread_id!r} not found.")
                next_title = (
                    (re.sub(r"\s+", " ", title).strip() or str(row["title"]))[:MAX_THREAD_TITLE_LEN]
                    if title is not None
                    else str(row["title"])
                )
                next_profile = str(row["profile_id"])
                if profile_id is not None:
                    p_chk = conn.execute(
                        "SELECT id FROM profiles WHERE id = ?",
                        (profile_id,),
                    ).fetchone()
                    if p_chk is None:
                        raise ValueError(f"Target profile {profile_id!r} does not exist.")
                    next_profile = str(p_chk["id"])
                next_model = model.strip()[:256] if model is not None else str(row["model"])
                conn.execute(
                    """
                    UPDATE threads
                    SET title = ?, profile_id = ?, model = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (next_title, next_profile, next_model, now, thread_id),
                )
                m_cnt = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM messages WHERE thread_id = ?",
                        (thread_id,),
                    ).fetchone()[0]
                )
                conn.commit()
            finally:
                conn.close()
        return {
            "id": thread_id,
            "profile_id": next_profile,
            "title": next_title,
            "model": next_model,
            "message_count": m_cnt,
            "created_at": int(row["created_at"]),
            "updated_at": now,
        }

    def delete_thread(self, thread_id: str) -> bool:
        with self._lock:
            conn = self._open_for_write_locked()
            try:
                cur = conn.execute("DELETE FROM threads WHERE id = ?", (thread_id,))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def clear_threads(self, *, profile_id: str | None = None) -> int:
        with self._lock:
            conn = self._open_for_write_locked()
            try:
                if profile_id:
                    cur = conn.execute("DELETE FROM threads WHERE profile_id = ?", (profile_id,))
                else:
                    cur = conn.execute("DELETE FROM threads")
                conn.commit()
                return int(cur.rowcount)
            finally:
                conn.close()

    def append_message(
        self,
        thread_id: str,
        *,
        role: str,
        content: str,
        reasoning: str = "",
        image_data_url: str = "",
        model: str = "",
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if role not in {"user", "assistant"}:
            raise ValueError(f"Unsupported chat message role: {role!r}")
        clean_img = image_data_url.strip()
        if clean_img:
            if not clean_img.startswith("data:image/"):
                raise ValueError("Image attachment must be a data:image/* URL.")
            if len(clean_img) > MAX_IMAGE_DATA_URL_CHARS:
                raise ValueError("Attached photo is too large; please pick a smaller image.")
        msg_id = uuid.uuid4().hex[:16]
        now = int(time.time())
        meta_str = json.dumps(meta or {}, ensure_ascii=False, separators=(",", ":"))

        with self._lock:
            conn = self._open_for_write_locked()
            try:
                t_row = conn.execute(
                    "SELECT id, title, model FROM threads WHERE id = ?",
                    (thread_id,),
                ).fetchone()
                if t_row is None:
                    raise KeyError(f"Thread {thread_id!r} not found.")
                max_seq_row = conn.execute(
                    "SELECT COALESCE(MAX(seq), 0) FROM messages WHERE thread_id = ?",
                    (thread_id,),
                ).fetchone()
                next_seq = int(max_seq_row[0]) + 1
                conn.execute(
                    """
                    INSERT INTO messages (
                        id, thread_id, seq, role, content, reasoning,
                        image_data_url, model, meta_json, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        msg_id,
                        thread_id,
                        next_seq,
                        role,
                        content,
                        reasoning,
                        clean_img,
                        model.strip()[:256],
                        meta_str,
                        now,
                    ),
                )
                next_title = str(t_row["title"])
                if role == "user" and next_seq == 1 and next_title in {"New chat", ""}:
                    next_title = derive_thread_title(content)[:MAX_THREAD_TITLE_LEN]
                next_model = model.strip()[:256] if model.strip() else str(t_row["model"])
                conn.execute(
                    "UPDATE threads SET title = ?, model = ?, updated_at = ? WHERE id = ?",
                    (next_title, next_model, now, thread_id),
                )
                conn.commit()
            finally:
                conn.close()

        return {
            "id": msg_id,
            "seq": next_seq,
            "role": role,
            "content": content,
            "reasoning": reasoning,
            "image_data_url": clean_img,
            "model": model.strip()[:256],
            "meta": meta or {},
            "created_at": now,
        }

    def get_setting(self, key: str, default: str = "") -> str:
        with self._lock:
            conn = self._open_for_read_or_init_locked()
            if conn is None:
                return default
            try:
                row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            except sqlite3.Error:
                return default
            finally:
                conn.close()
        return str(row["value"]) if row is not None else default

    def set_setting(self, key: str, value: str) -> None:
        clean_key = key.strip()[:64]
        if not clean_key:
            raise ValueError("Setting key cannot be empty.")
        with self._lock:
            conn = self._open_for_write_locked()
            try:
                conn.execute(
                    """
                    INSERT INTO settings (key, value)
                    VALUES (?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (clean_key, value.strip()[:512]),
                )
                conn.commit()
            finally:
                conn.close()
