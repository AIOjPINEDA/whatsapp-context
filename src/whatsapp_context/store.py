"""Read-only queries over wa.sqlite (the filtered export written by WAExport).

Every query re-applies the policy, so removing a chat from config/policy.toml
hides it immediately, even before the next export.
"""

import sqlite3
from collections import Counter
from datetime import datetime, timedelta

from . import paths, transcripts
from .db import AUDIO, CAPTIONED, DOCUMENT, NOT_A_REPLY, SYSTEM, TYPES, chat_rows, last_activity, table_names
from .policy import GROUP, Identities, Selection, is_status, load_policy, resolve
from .text import LOCAL, clean, fmt, from_coredata, plural, quoted_reply, to_coredata

_SYSTEM_SQL = ",".join(map(str, sorted(SYSTEM)))
_NOT_A_REPLY_SQL = ",".join(map(str, sorted(NOT_A_REPLY)))


class ChatNotFound(LookupError):
    """No content chat (or project) matches the query, or several do."""


def _bounds(since: datetime | None, until: datetime | None) -> tuple[float, float]:
    """Core Data range for a query; a missing end is open."""
    return to_coredata(since) if since else 0, to_coredata(until) if until else 1e12


def _kind(jid: str, single: str = "1:1") -> str:
    return "group" if jid.endswith(GROUP) else single


class Names:
    """Best-effort display names: group member name, address book, push name, LID name, number."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.ids = Identities(conn)
        tables = table_names(conn)
        def named(table: str, *columns: str) -> list:
            """Rows whose first column (a name) is not empty; none when the table was not exported."""
            sql = f"SELECT {', '.join(columns)} FROM {table} WHERE {columns[0]} <> ''"
            return conn.execute(sql).fetchall() if table in tables else []
        contacts = {jid: n for n, *jids in named("contacts", "ZFULLNAME", "ZWHATSAPPID", "ZLID") for jid in jids if jid}
        push = {jid: n for n, jid in named("push_names", "ZPUSHNAME", "ZJID")}
        lids = named("lid_accounts", "ZDISPLAYNAME", "ZIDENTIFIER")
        lid_names = {i if "@" in (i or "") else f"{i}@lid": n for n, i in lids}
        self.sources = (contacts, push, lid_names)  # priority order

    def name(self, jid: str | None, member_name: str | None = None) -> str:
        """Display name of a sender or chat, cleaned and on one line."""
        return " ".join(clean(self._raw(jid, member_name)).split())

    def _raw(self, jid: str | None, member_name: str | None) -> str:
        if member_name:
            return member_name
        if not jid:
            return "?"
        aliases = [jid, *sorted(self.ids.aliases(jid) - {jid})]
        for source in self.sources:
            for alias in aliases:
                if alias in source:
                    return source[alias]
        user = jid.split("@")[0]
        return f"+{user}" if jid.endswith("@s.whatsapp.net") else user


def _pick(query: str, names: list[str], kind: str) -> str | None:
    """The one name equal to `query` (ignoring case and spacing), else the one containing it."""
    wanted = " ".join(query.split()).casefold()
    found = [n for n in names if n.casefold() == wanted] or [n for n in names if wanted in n.casefold()]
    if len(found) > 1:
        raise ChatNotFound(f'"{query}" matches several {kind}s; pick one: {", ".join(found)}.')
    return found[0] if found else None


def _indent(text: str) -> str:
    """Continuation lines are indented so message text can never look like a new message line."""
    return text.replace("\n", "\n    ")


class Store:
    """Policy-aware view of the export."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.policy = load_policy(paths.policy_file())
        self.sel: Selection = resolve(conn, self.policy)
        self.names = Names(conn)
        self._chats = {chat["ZCONTACTJID"]: chat for chat in chat_rows(conn)}
        labels = Counter(self._label(self._chats[j]) for j in self.sel.content if j in self._chats)
        self._repeated = {label for label, n in labels.items() if n > 1}
        cache, skips = transcripts.load(), transcripts.skips()
        self.transcript = lambda pk, stanza: transcripts.lookup(cache, pk, stanza)
        self.voice_state = lambda note: transcripts.voice_state(
            note, self.transcript(note["Z_PK"], note["ZSTANZAID"]), skips.get((note["Z_PK"], note["ZSTANZAID"])))
        conn.create_function("transcript", 2, lambda pk, stanza: (row := self.transcript(pk, stanza)) and row["text"],
                             deterministic=True)
        conn.create_function("voice_state", 4, lambda pk, stanza, path, seconds: self.voice_state(
            {"Z_PK": pk, "ZSTANZAID": stanza, "media_path": path, "media_seconds": seconds}), deterministic=True)

    def _label(self, row: dict) -> str:
        return " ".join(clean(row["ZPARTNERNAME"]).split()) or self.names.name(row["ZCONTACTJID"])

    def chat_label(self, row: dict) -> str:
        """Chat name; homonymous content chats also show their JID, which find_chat accepts."""
        label = self._label(row)
        return f"{label} [{row['ZCONTACTJID']}]" if label in self._repeated else label

    def _tagged(self, row: dict) -> str:
        """Chat label followed by its project, if it has one."""
        project = self.sel.project_of.get(row["ZCONTACTJID"])
        return self.chat_label(row) + (f" [{project}]" if project else "")

    def content_chats(self) -> list[dict]:
        """Chats whose messages may be read, most recent activity first."""
        rows = [self._chats[j] for j in self.sel.content if j in self._chats]
        return sorted(rows, key=lambda r: -last_activity(r))

    def find_chat(self, query: str) -> dict:
        """Find a content chat by JID, exact name or substring. Other chats are never matched."""
        chats = {self.chat_label(r): r for r in self.content_chats()}
        by_jid = {r["ZCONTACTJID"]: r for r in chats.values()}
        if query.strip() in by_jid:
            return by_jid[query.strip()]
        label = _pick(query, list(chats), "chat")
        if label is None:
            raise ChatNotFound(f'No chat with allowed content matches "{query}".')
        return chats[label]

    def _render(self, row: sqlite3.Row, quotes: dict[str, str]) -> str | None:
        mtype = row["ZMESSAGETYPE"]
        text = clean(row["ZTEXT"])
        if mtype in SYSTEM and not text:
            return None
        sender = ("Me" if row["ZISFROMME"] else
                  self.names.name(row["member_jid"] or row["ZFROMJID"], clean(row["member_name"])))
        parts = []
        label = TYPES.get(mtype, f"type {mtype}")
        if mtype == DOCUMENT:
            status = "downloaded" if row["media_path"] else "not downloaded"
            parts.append(f"[document: {' '.join(text.split()) or 'untitled'} · {status}]")
            text = clean(row["media_title"])
        elif mtype == AUDIO:
            parts.append(self._audio(row))
            if (cached := self.transcript(row["Z_PK"], row["ZSTANZAID"])) and cached["text"]:
                text = clean(cached["text"])
        elif label:
            parts.append(f"[{label}]")
            if mtype in CAPTIONED:
                text = clean(row["media_title"]) or text
        quote_info = quoted_reply(row["media_meta"])
        if quote_info:
            stanza, quoted_jid, quoted_text = quote_info
            snippet = " ".join((clean(quoted_text) or quotes.get(stanza, "")).split())
            who = self.names.name(quoted_jid) if quoted_jid else "?"
            parts.append(f'(replying to {who}: "{snippet[:120]}")')
        if text:
            parts.append(_indent(text))
        return f"[{fmt(from_coredata(row['ZMESSAGEDATE']))}] {sender}: {' '.join(parts)}"

    def _audio(self, row: sqlite3.Row) -> str:
        """Voice-note label: its length and whether a transcript (third-party speech, machine-made) exists."""
        seconds = int(row["media_seconds"] or 0)
        length = f" {seconds // 60}:{seconds % 60:02d}" if seconds else ""
        cached = self.transcript(row["Z_PK"], row["ZSTANZAID"])
        if cached:
            if not cached["text"]:
                return f"[audio{length} · transcribed: no speech detected]"
            doubt = "; low confidence" if (cached["confidence"] or 1) < 0.5 else ""
            return f"[audio{length} · transcribed on this Mac, {cached['locale']}, may contain errors{doubt}]"
        label = {"missing": "not downloaded on this Mac", "too_long": "too long to transcribe",
                 "failed": "could not be transcribed", "deferred": "not transcribed yet (too slow for a read)",
                 "no_id": "cannot be transcribed (no message ID)"}
        return f"[audio{length} · {label.get(self.voice_state(row), 'not transcribed')}]"

    def voice_notes(self, chat: str, since: datetime | None, until: datetime | None) -> list[sqlite3.Row]:
        """Voice notes of one content chat, most recent first (the caller picks which to transcribe)."""
        row = self.find_chat(chat)
        return self.conn.execute(
            "SELECT m.Z_PK, m.ZSTANZAID, mi.ZMEDIALOCALPATH AS media_path, mi.ZMOVIEDURATION AS media_seconds "
            "FROM messages m LEFT JOIN media mi ON mi.Z_PK = m.ZMEDIAITEM "
            "WHERE m.ZCHATSESSION = ? AND m.ZMESSAGETYPE = ? AND m.ZMESSAGEDATE >= ? "
            "AND m.ZMESSAGEDATE < ? ORDER BY m.ZMESSAGEDATE DESC",
            (row["Z_PK"], AUDIO, *_bounds(since, until))).fetchall()

    def _messages_sql(self, where: str) -> str:
        return f"""
            SELECT m.Z_PK, m.ZCHATSESSION, m.ZMESSAGEDATE, m.ZISFROMME, m.ZMESSAGETYPE, m.ZTEXT, m.ZFROMJID,
                   m.ZSTANZAID, gm.ZMEMBERJID AS member_jid, gm.ZCONTACTNAME AS member_name,
                   mi.ZTITLE AS media_title, mi.ZMEDIALOCALPATH AS media_path, mi.ZMETADATA AS media_meta,
                   mi.ZMOVIEDURATION AS media_seconds
            FROM messages m
            LEFT JOIN group_members gm ON gm.Z_PK = m.ZGROUPMEMBER
            LEFT JOIN media mi ON mi.Z_PK = m.ZMEDIAITEM
            WHERE {where}"""

    def messages(self, chat: str, since: datetime | None = None, until: datetime | None = None,
                 limit: int = 150) -> str:
        """Messages of one content chat; `until` is exclusive."""
        row = self.find_chat(chat)
        limit = max(1, min(limit, 1000))
        rows = self.conn.execute(
            self._messages_sql("m.ZCHATSESSION = ? AND m.ZMESSAGEDATE >= ? AND m.ZMESSAGEDATE < ?")
            + " ORDER BY m.ZMESSAGEDATE DESC, m.Z_PK DESC LIMIT ?",
            (row["Z_PK"], *_bounds(since, until), limit)).fetchall()
        rows.reverse()
        quotes = {r["ZSTANZAID"]: clean(r["ZTEXT"]) for r in rows if r["ZSTANZAID"]}
        lines = [line for r in rows if (line := self._render(r, quotes))]
        header = f"## {self.chat_label(row)} ({_kind(row['ZCONTACTJID'], 'one-to-one chat')}) · "
        header += plural(len(lines), "message")
        if len(rows) == limit:
            header += " (truncated: there are more; narrow with since/until or raise limit)"
        header += "\n" + self._project_note(row["ZCONTACTJID"])
        body = "\n".join([header, *lines]) if lines else header + "\n(no messages in that range)"
        return body + self._voice_footer(rows)

    def _project_note(self, jid: str) -> str:
        """The chat's project and what the reader may do with it, or why it has none."""
        project = self.sel.project_of.get(jid)
        if jid in self.sel.conflicts:
            return (f"No project: conflict between {' | '.join(self.sel.conflicts[jid])}. Do not combine it "
                    "with any other chat or project; ask the user to assign it.")
        if not project:
            return "No project: do not use it in any project until the user assigns it."
        if jid in self.sel.via_people:
            return (f"Project: {project}{self._where(project)}. Group not assigned on its own (it came in "
                    f"through {self.sel.via_people[jid]}): do not combine it with other groups or projects; "
                    "propose where it belongs and stop.")
        rule = ("what is in this group stays in this project; do not use it in another one, even if they "
                "share people." if jid.endswith(GROUP) else
                'one-to-one chat: it may mix topics; assign each message to its project or mark it "unassigned".')
        return f"Project: {project}{self._where(project)}. One project per session: {rule}"

    def _voice_footer(self, rows: list[sqlite3.Row]) -> str:
        """Says which voice notes in these messages have no transcript, and why, so the assistant can offer one."""
        states = Counter(self.voice_state(r) for r in rows if r["ZMESSAGETYPE"] == AUDIO)
        parts = []
        if states["pending"]:
            how = ("whatsapp_transcribe can transcribe them on this Mac" if self.policy.transcribe
                   else "transcription is off ([options] transcribe in config/policy.toml)")
            parts.append(f"{plural(states['pending'], 'voice note')} not transcribed: {how}")
        if states["missing"]:
            parts.append(f"{plural(states['missing'], 'voice note')} not downloaded on this Mac "
                         "(play them once in WhatsApp)")
        if states["too_long"]:
            parts.append(f"{plural(states['too_long'], 'voice note')} over "
                         f"{transcripts.TRANSCRIBE_MAX_SECONDS // 60} min, not transcribed")
        if states["deferred"]:
            parts.append(f"{plural(states['deferred'], 'voice note')} too slow to transcribe while reading: "
                         "whatsapp_transcribe can do them")
        if states["failed"]:
            parts.append(f"{plural(states['failed'], 'voice note')} could not be transcribed (tried again tomorrow)")
        if states["no_id"]:
            parts.append(f"{plural(states['no_id'], 'voice note')} without a message ID in WhatsApp, "
                         "which cannot be transcribed")
        return "\n\nVoice notes: " + "; ".join(parts) + "." if parts else ""

    def _one_project(self, query: str) -> str:
        names = sorted(set(self.sel.project_of.values()))
        name = _pick(query, names, "project")
        if name is None:
            raise ChatNotFound(f'No project matches "{query}". Projects: {", ".join(names) or "(none)"}.')
        return name

    def _where(self, project: str) -> str:
        p = next(p for p in self.policy.projects if p.name == project)
        return (f" · context `{p.context}`" if p.context else "") + (f" · repo `{p.repo}`" if p.repo else "")

    def search(self, query: str, chat: str | None = None, since: datetime | None = None, limit: int = 50,
               project: str | None = None) -> str:
        """Search content chats; `project` restricts it to one project (substring of its name)."""
        by_pk = {r["Z_PK"]: r for r in ([self.find_chat(chat)] if chat else self.content_chats())}
        if project:
            chosen = self._one_project(project)
            by_pk = {pk: r for pk, r in by_pk.items() if self.sel.project_of.get(r["ZCONTACTJID"]) == chosen}
            if chat and not by_pk:
                raise ChatNotFound(f'"{chat}" is not in project "{chosen}".')
        pks = list(by_pk)
        if not pks or not query.strip():
            return "No results."
        pattern = "%" + query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        marks = ",".join("?" * len(pks))
        limit = max(1, min(limit, 500))
        rows = self.conn.execute(
            self._messages_sql(f"m.ZCHATSESSION IN ({marks}) AND m.ZMESSAGEDATE >= ? "
                               "AND (m.ZTEXT LIKE ? ESCAPE '\\' OR mi.ZTITLE LIKE ? ESCAPE '\\' "
                               "OR transcript(m.Z_PK, m.ZSTANZAID) LIKE ? ESCAPE '\\')")
            + " ORDER BY m.ZMESSAGEDATE DESC LIMIT ?",
            (*pks, _bounds(since, None)[0], pattern, pattern, pattern, limit)).fetchall()
        lines = [f"{self._tagged(by_pk[r['ZCHATSESSION']])} · {line}" for r in rows if (line := self._render(r, {}))]
        if len(rows) == limit:
            lines.append(f"(truncated at {plural(limit, 'result')}, most recent first: there are more; narrow "
                         "with chat/project/since or raise limit)")
        return "\n".join(lines) if lines else "No results."

    def inbox(self, hours: int = 24) -> str:
        """Recent activity: content chats with counts; other chats as metadata only."""
        since = to_coredata(datetime.now(LOCAL) - timedelta(hours=hours))
        content_lines, meta_lines = [], []
        for jid, row in sorted(self._chats.items(), key=lambda kv: -last_activity(kv[1])):
            if last_activity(row) < since or jid in self.sel.excluded or is_status(jid) or row.get("ZREMOVED"):
                continue
            last = fmt(from_coredata(last_activity(row)))
            unread = row.get("ZUNREADCOUNT")
            unread_txt = f" · {unread} unread" if unread else ""
            if jid in self.sel.content:
                new, notes = self._activity(row["Z_PK"], since)
                content_lines.append(f"- {self._tagged(row)} ({_kind(jid)}): {new} new from others, "
                                     f"last {last}{unread_txt}{notes}")
            else:
                meta_lines.append(f"- {self._label(row)} ({_kind(jid)}): last {last}{unread_txt}")
        out = [f"## Activity in the last {hours} h", "", "### Content chats (you can read them)"]
        out += content_lines or ["(none)"]
        out += ["", "### Metadata only (text cannot be read)"]
        out += meta_lines or ["(none)"]
        return "\n".join(out)

    def _activity(self, chat_pk: int, since: float) -> tuple[int, str]:
        """New messages from others since `since`, and notes: awaiting a reply, voice notes, your last message."""
        new, mine_last = self.conn.execute(
            f"SELECT count(CASE WHEN ZISFROMME = 0 AND ZMESSAGETYPE NOT IN ({_SYSTEM_SQL}) THEN 1 END), "
            "max(CASE WHEN ZISFROMME = 1 THEN ZMESSAGEDATE END) "
            "FROM messages WHERE ZCHATSESSION = ? AND ZMESSAGEDATE >= ?", (chat_pk, since)).fetchone()
        last_msg = self.conn.execute(
            f"SELECT ZISFROMME FROM messages WHERE ZCHATSESSION = ? AND ZMESSAGETYPE NOT IN ({_NOT_A_REPLY_SQL}) "
            "ORDER BY ZMESSAGEDATE DESC LIMIT 1", (chat_pk,)).fetchone()
        notes = " · awaiting your reply" if last_msg and not last_msg[0] else ""
        (voice,) = self.conn.execute(  # the same rule as the footer and transcription
            "SELECT count(*) FROM messages m LEFT JOIN media mi ON mi.Z_PK = m.ZMEDIAITEM "
            "WHERE m.ZCHATSESSION = ? AND m.ZMESSAGEDATE >= ? AND m.ZMESSAGETYPE = ? "
            "AND voice_state(m.Z_PK, m.ZSTANZAID, mi.ZMEDIALOCALPATH, mi.ZMOVIEDURATION) = 'pending'",
            (chat_pk, since, AUDIO)).fetchone()
        notes += f" · {plural(voice, 'voice note')} not transcribed" if voice else ""
        notes += f" · your last message {fmt(from_coredata(mine_last))}" if mine_last else ""
        return new, notes

    def all_chats(self, grep: str = "") -> str:
        """Every chat not excluded, to write the policy: * marks content. The JID is always shown: a name
        is third-party text and may look like another chat's JID or phone number."""
        labels = {jid: self._label(r) for jid, r in self._chats.items()  # third-party names, cleaned
                  if not is_status(jid) and jid not in self.sel.excluded}
        lines = [f"{'*' if jid in self.sel.content else ' '} {label} [{jid}]"
                 for jid, label in sorted(labels.items(), key=lambda kv: (kv[1].casefold(), kv[0]))
                 if grep.casefold() in label.casefold()]
        return "\n".join(lines) or "No chat matches."

    def chats_overview(self) -> str:
        """Content chats grouped by project, with what was exported of each, and the policy notes."""
        by_project: dict[str | None, list[str]] = {}
        for row in self.content_chats():
            jid = row["ZCONTACTJID"]
            first, count = self.conn.execute(
                "SELECT min(ZMESSAGEDATE), count(*) FROM messages WHERE ZCHATSESSION = ?", (row["Z_PK"],)).fetchone()
            via = (f" · via {self.sel.via_people[jid]}" if jid in self.sel.via_people else
                   f" · via pattern `{self.sel.via_pattern[jid]}`" if jid in self.sel.via_pattern else "")
            by_project.setdefault(self.sel.project_of.get(jid), []).append(
                f"- {self.chat_label(row)} ({_kind(jid)}): {plural(count, 'message')} exported since "
                f"{fmt(from_coredata(first))}, last {fmt(from_coredata(last_activity(row)))}{via}")
        lines = ["## Chats with allowed content, by project"] if by_project else [
            "No chats with content yet: add chats to config/policy.toml "
            "(find exact names with uv run wa chats --all --grep TEXT)."]
        for project, project_lines in sorted(by_project.items(), key=lambda kv: (kv[0] is None, kv[0] or "")):
            title = f"### {project}{self._where(project)}" if project else "### No project"
            lines += ["", title, *project_lines]
        notes = self.policy_notes()
        return "\n".join(lines + ([""] + notes if notes else []))

    def policy_notes(self) -> list[str]:
        """Policy entries that match no chat, and chats that several projects claim."""
        notes = [f"Policy entry with no match: {entry}" for entry in self.sel.unmatched]
        for jid, projects in self.sel.conflicts.items():
            name = self.chat_label(self._chats[jid]) if jid in self._chats else jid
            notes.append(f"Policy conflict: {name} is claimed by {' and '.join(projects)}; keep it in one project.")
        return notes
