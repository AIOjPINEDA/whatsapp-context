"""Transcripts of voice notes, kept as text only in transcripts.sqlite (0600, next to the export).

Audio is never kept: WAExport copies the requested notes, wa-transcribe reads them and they are deleted.
After every export the cache keeps only rows whose message is still in it, so revoking or excluding a
chat, or a message leaving the policy's window, removes its transcript too.
"""

import os
import sqlite3
from collections.abc import Mapping
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import paths
from .db import AUDIO

TRANSCRIBE_MAX_SECONDS = 15 * 60  # longer voice notes are never transcribed

# A row belongs to one message: its Z_PK and its stanza ID (a restored database can reuse a Z_PK).
SCHEMA = """CREATE TABLE IF NOT EXISTS transcripts (
    pk INTEGER PRIMARY KEY, stanza TEXT NOT NULL, locale TEXT, text TEXT, confidence REAL, seconds REAL,
    created TEXT);
CREATE TABLE IF NOT EXISTS skipped (pk INTEGER PRIMARY KEY, stanza TEXT NOT NULL, reason TEXT, until TEXT)"""
# A note that failed waits before it is tried again, so it does not take every auto_transcribe slot.
# "deferred": a read ran out of time on it; reads skip it for a day, whatsapp_transcribe does not.
RETRY_AFTER = {"missing": timedelta(hours=1), "failed": timedelta(days=1), "deferred": timedelta(days=1)}


def cache_file() -> Path:
    """The transcript cache, next to the export."""
    return paths.data_dir() / "transcripts.sqlite"


def _open() -> sqlite3.Connection:
    path = cache_file()
    if not path.exists():
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
    conn = sqlite3.connect(path)
    if "stanza" not in {c[1] for c in conn.execute("PRAGMA table_info(transcripts)")}:
        conn.execute("DROP TABLE IF EXISTS transcripts")  # a cache from a test build: transcribe again
    conn.executescript(SCHEMA)
    return conn


def load() -> dict[int, sqlite3.Row]:
    """Every cached transcript by message Z_PK ({} when there is no cache yet)."""
    if not cache_file().exists():
        return {}
    with closing(sqlite3.connect(paths.ro_uri(cache_file()), uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute("SELECT pk, stanza, locale, text, confidence, seconds FROM transcripts")
            return {row["pk"]: row for row in rows}
        except sqlite3.OperationalError:  # no table yet, or one from before stanza IDs
            return {}


def skips() -> dict[tuple[int, str], str]:
    """Notes recently not copied ("missing"), not transcribed ("failed") or too slow for a read ("deferred")."""
    if not cache_file().exists():
        return {}
    now = datetime.now(UTC).isoformat(timespec="seconds")
    with closing(sqlite3.connect(paths.ro_uri(cache_file()), uri=True)) as conn:
        try:
            return {(pk, stanza): reason for pk, stanza, reason in
                    conn.execute("SELECT pk, stanza, reason FROM skipped WHERE until > ?", (now,))}
        except sqlite3.OperationalError:  # a cache from before 0.4.0
            return {}


def lookup(cache: dict[int, sqlite3.Row], pk: int, stanza: str | None) -> sqlite3.Row | None:
    """The cached transcript of this message, only if it was made for this very message."""
    row = cache.get(pk)
    return row if row is not None and stanza and row["stanza"] == stanza else None


def voice_state(note: sqlite3.Row | Mapping, cached: sqlite3.Row | None, skipped: str | None = None) -> str:
    """Why a voice note has a transcript or not: the one rule the footer, the inbox and transcription share.

    `note` has ZSTANZAID, media_path and media_seconds; `cached` is its lookup() result and `skipped` its
    skips() entry. Returns "done", "no_id" (WAExport finds notes by stanza ID, so these can never be
    copied), "missing" (not downloaded), "failed" (failed recently, tried again later), "too_long",
    "deferred" (too slow for a read: left to whatsapp_transcribe for a while) or "pending"."""
    if cached is not None:
        return "done"
    if not note["ZSTANZAID"]:
        return "no_id"
    if not note["media_path"] or skipped == "missing":
        return "missing"
    if skipped in ("failed", "deferred"):
        return skipped
    return "too_long" if (note["media_seconds"] or 0) > TRANSCRIBE_MAX_SECONDS else "pending"


def _voice_notes(export: sqlite3.Connection) -> set[tuple[int, str]]:
    rows = export.execute("SELECT Z_PK, ZSTANZAID FROM messages WHERE ZMESSAGETYPE = ? AND ZSTANZAID IS NOT NULL",
                          (AUDIO,))
    return {(pk, stanza) for pk, stanza in rows}


def save(rows: list[dict], export: sqlite3.Connection,
         skipped: Mapping[tuple[int, str], str] | None = None) -> list[dict]:
    """Cache the rows whose voice note is still in the export (call under the export lock); returns them.

    `skipped` ({(Z_PK, stanza): "missing" | "failed"}) records notes to leave alone for RETRY_AFTER."""
    now = datetime.now(UTC)
    keep = _voice_notes(export)
    rows = [r for r in rows if (r["pk"], r["stanza"]) in keep]
    values = [(r["pk"], r["stanza"], r["locale"], r["text"], r.get("confidence"), r.get("seconds"),
               now.isoformat(timespec="seconds")) for r in rows]
    later = [(pk, stanza, why, (now + RETRY_AFTER[why]).isoformat(timespec="seconds"))
             for (pk, stanza), why in (skipped or {}).items() if (pk, stanza) in keep]
    with closing(_open()) as conn, conn:
        conn.executemany("INSERT OR REPLACE INTO transcripts VALUES (?, ?, ?, ?, ?, ?, ?)", values)
        conn.executemany("DELETE FROM skipped WHERE pk = ?", [(r["pk"],) for r in rows])
        conn.executemany("INSERT OR REPLACE INTO skipped VALUES (?, ?, ?, ?)", later)
    return rows


def prune(export: sqlite3.Connection) -> int:
    """Drop transcripts whose voice note is no longer in the export; returns how many went."""
    if not cache_file().exists():
        return 0
    keep = _voice_notes(export)
    with closing(_open()) as conn, conn:
        gone = [pk for (pk, stanza) in conn.execute("SELECT pk, stanza FROM transcripts") if (pk, stanza) not in keep]
        conn.executemany("DELETE FROM transcripts WHERE pk = ?", [(pk,) for pk in gone])
        stale = [pk for (pk, stanza) in conn.execute("SELECT pk, stanza FROM skipped") if (pk, stanza) not in keep]
        conn.executemany("DELETE FROM skipped WHERE pk = ?", [(pk,) for pk in stale])
    if gone:
        with closing(_open()) as conn:
            conn.execute("VACUUM")  # deleted text must not linger in free pages
    return len(gone)
