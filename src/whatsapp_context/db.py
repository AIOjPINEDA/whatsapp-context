"""The export's schema: message types, the columns the Python side needs, and the shared low-level queries."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta

from . import paths
from .text import LOCAL, from_coredata, to_coredata

# ZMESSAGETYPE values (jonathanhowell/whatsapp-mcp docs/SCHEMA.md, MIT); None = plain text.
TYPES = {0: None, 1: "image", 2: "video", 3: "audio", 4: "contact", 5: "location", 6: "group event",
         7: None, 8: "document", 10: "notice", 11: "GIF", 14: "deleted message", 15: "sticker",
         46: "poll", 54: "video note", 59: "call", 66: "album"}
CAPTIONED = {1, 2, 3, 11, 15, 54}
AUDIO = 3
DOCUMENT = 8
SYSTEM = {6, 10}
NOT_A_REPLY = SYSTEM | {14}

# Columns this package reads. WAExport copies tables with SELECT *, so a WhatsApp update that
# renames one of these is caught here and fixed in Python, without rebuilding the helper.
REQUIRED = {
    "chats": {"Z_PK", "ZCONTACTJID", "ZPARTNERNAME", "ZLASTMESSAGEDATE"},
    "messages": {"Z_PK", "ZCHATSESSION", "ZMESSAGEDATE", "ZISFROMME", "ZMESSAGETYPE", "ZTEXT", "ZFROMJID",
                 "ZGROUPMEMBER", "ZMEDIAITEM", "ZSTANZAID"},
    "media": {"Z_PK", "ZTITLE", "ZMEDIALOCALPATH", "ZMETADATA", "ZMOVIEDURATION"},
    "group_members": {"Z_PK", "ZCHATSESSION", "ZMEMBERJID", "ZCONTACTNAME"},
}
# Tables that may be missing from an export, checked only when present (Names and Identities read them).
OPTIONAL = {
    "contacts": {"ZFULLNAME", "ZWHATSAPPID", "ZLID"},
    "push_names": {"ZPUSHNAME", "ZJID"},
    "lid_accounts": {"ZDISPLAYNAME", "ZIDENTIFIER", "ZPHONENUMBER"},
}

NO_EXPORT = "No export yet: run uv run wa refresh"


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Open the export read-only, rows by column name (FileNotFoundError when there is none yet)."""
    db = paths.export_db()
    if not db.exists():
        raise FileNotFoundError(NO_EXPORT)
    # The export is replaced atomically, so each open sees one consistent file.
    conn = sqlite3.connect(paths.ro_uri(db, immutable=True), uri=True)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def check_schema(conn: sqlite3.Connection) -> list[str]:
    """Missing tables or columns, as 'table.column' strings (empty when all is well)."""
    missing = []
    for table, needed in (REQUIRED | OPTIONAL).items():
        present = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if present:
            missing += [f"{table}.{c}" for c in sorted(needed - present)]
        elif table in REQUIRED:
            missing.append(table)
    return missing


def table_names(conn: sqlite3.Connection) -> set[str]:
    """Tables present in the export (the optional ones may be missing)."""
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def exported_at(conn: sqlite3.Connection) -> str | None:
    """When WAExport wrote this export (ISO 8601), as recorded inside it."""
    row = conn.execute("SELECT value FROM meta WHERE key = 'exported_at'").fetchone()
    return row[0] if row else None


def chat_rows(conn: sqlite3.Connection) -> list[dict]:
    """Every chat of the index as a dict: optional WhatsApp columns are read with .get()."""
    cursor = conn.cursor()
    cursor.row_factory = sqlite3.Row  # whatever the connection uses
    return [dict(r) for r in cursor.execute("SELECT * FROM chats WHERE ZCONTACTJID IS NOT NULL")]


def chat_index(conn: sqlite3.Connection) -> list[tuple[int, str, str]]:
    """(Z_PK, JID, name) of every chat in the export."""
    return [(r["Z_PK"], r["ZCONTACTJID"], r["ZPARTNERNAME"] or "") for r in chat_rows(conn)]


def last_activity(chat: dict) -> float:
    """Real date of the last message; ZLASTMESSAGEDATE is pushed into the future for pinned chats."""
    if chat.get("last_message_date"):
        return chat["last_message_date"]
    sort_date = chat["ZLASTMESSAGEDATE"] or 0
    return 0 if sort_date > to_coredata(datetime.now(LOCAL) + timedelta(days=1)) else sort_date


def latest_message(conn: sqlite3.Connection) -> datetime | None:
    """Most recent message in any chat: shows whether WhatsApp for Mac is still syncing."""
    return max((from_coredata(last_activity(c)) for c in chat_rows(conn) if last_activity(c)), default=None)
