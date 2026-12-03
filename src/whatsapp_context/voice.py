"""Voice-note transcription on this Mac (Apple's on-device engine, through wa-transcribe).

WAExport copies the requested notes into data/audio, wa-transcribe reads them, the copies are deleted and
only the text is cached (transcripts.py). Which notes can be transcribed is transcripts.voice_state.
"""

import json
import sqlite3
import subprocess
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import paths, transcripts
from .db import connect
from .exporter import ExportError, ensure_fresh, lock, run_helper
from .policy import load_policy
from .store import ChatNotFound, Store
from .text import plural

MIN_WORK = 10  # seconds: with less left of the budget, a read does not start a copy
AUTO_BUDGET = 45  # seconds a read may spend on auto_transcribe, waiting included
TRANSCRIBE_OFF = ('Transcription is off: set [options] transcribe = "es-ES" (your language) in '
                  "config/policy.toml.")


@dataclass
class Transcription:
    """What one transcription run found and did, in voice notes."""

    locale: str
    done: int = 0
    already: int = 0
    not_downloaded: int = 0
    too_long: int = 0
    no_id: int = 0
    failed: int = 0
    stopped: int = 0

    def lines(self, this_run_only: bool = False) -> list[str]:
        """The summary; `this_run_only` leaves out the notes the messages footer lists anyway."""
        lines = [f"Transcribed {plural(self.done, 'voice note')} on this Mac ({self.locale}); "
                 f"{self.already} already had a transcript."]
        if self.not_downloaded and not this_run_only:
            lines.append(f"{plural(self.not_downloaded, 'voice note')} not downloaded on this Mac: "
                         "play them once in WhatsApp.")
        if self.too_long and not this_run_only:
            lines.append(f"{plural(self.too_long, 'voice note')} longer than "
                         f"{transcripts.TRANSCRIBE_MAX_SECONDS // 60} min skipped.")
        if self.no_id and not this_run_only:
            lines.append(f"{plural(self.no_id, 'voice note')} without a message ID in WhatsApp skipped: "
                         "they cannot be transcribed.")
        if self.failed:
            lines.append(f"{plural(self.failed, 'voice note')} could not be transcribed.")
        if self.stopped:
            lines.append(f"Stopped at the time limit: {plural(self.stopped, 'voice note')} left for next time.")
        return lines


def copy_audio(notes: dict[int, str], deadline: float | None = None) -> dict:
    """Have WAExport copy these voice notes ({Z_PK: stanza ID}) into data/audio; it re-checks each one.

    A copy that starts is not cut short: WAExport keeps its own deadline (100 s), and the copies must be done
    before anyone deletes them. With `deadline` (time.monotonic()), it waits for an export in progress only
    until then, and starts no copy with less than MIN_WORK seconds left: every note is "out of time"."""
    with lock(wait=_left(deadline)):
        if deadline is not None and _left(deadline) < MIN_WORK:
            return {"ok": True, "copied": [], "skipped": [{"pk": pk, "reason": "out of time"} for pk in notes]}
        request = {"notes": [{"pk": pk, "stanza": stanza} for pk, stanza in notes.items()]}
        paths.write_private(paths.audio_request_file(), json.dumps(request))
        try:
            return run_helper("audio")
        finally:
            paths.audio_request_file().unlink(missing_ok=True)


def _transcriber_run(args: list[str], timeout: float) -> tuple[list[dict], bool]:
    """Run wa-transcribe: (one JSON object per line it printed, whether it ran out of time)."""
    if not paths.transcriber().exists():
        raise ExportError(f"{paths.transcriber()} not found: it needs macOS 26 and Command Line Tools 26 or later "
                          f"(`softwareupdate --list`), then `make build` in {paths.REPO}.")
    try:  # on a timeout, run() kills it and waits: nothing is still reading the copies afterwards
        proc = subprocess.run([str(paths.transcriber()), *args], capture_output=True, timeout=timeout, check=False)
        out, err, code = proc.stdout, proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as exc:
        out, err, code = exc.stdout or b"", b"", None
    items = []
    for line in out.decode(errors="replace").splitlines():
        try:
            items.append(json.loads(line))
        except ValueError:
            continue
    for item in items:
        if "error" in item and "file" not in item:
            raise ExportError(f"Transcription: {item['error']}")
    if code and not items:  # it died before saying anything (code is None after a timeout)
        detail = (err or b"").decode(errors="replace").strip()[:300]
        raise ExportError(f"wa-transcribe failed (exit code {code}). {detail}".strip())
    return items, code is None


def install_language() -> str:
    """Ask macOS to download the speech model for the policy's language (from Apple)."""
    locale = load_policy(paths.policy_file()).transcribe
    if not locale:
        raise ValueError(TRANSCRIBE_OFF)
    _, timed_out = _transcriber_run(["--install", locale], timeout=1800)
    if timed_out:
        raise subprocess.TimeoutExpired(str(paths.transcriber()), 1800)
    return f"Speech model for {locale} is installed."


def transcribe(chat: str, since: datetime | None = None, until: datetime | None = None, limit: int = 20) -> str:
    """Transcribe the voice notes of one allowed chat on this Mac (Apple's on-device engine).

    WAExport copies only the notes still missing a transcript; the copies are deleted afterwards and only
    the text is kept. Returns a summary followed by the chat with its transcripts."""
    result = transcribe_notes(chat, since, until, limit)
    with connect() as conn:
        return "\n".join(result.lines()) + "\n\n" + Store(conn).messages(chat, since, until)


def auto_transcribe(chat: str, since: datetime | None = None, until: datetime | None = None) -> str:
    """Before a chat is read: transcribe its newest voice notes if [options] auto_transcribe asks for it.

    Returns a note for the reader ("" when there is nothing to say). It never fails the read itself, and it
    gives up after AUTO_BUDGET seconds (waiting for another transcription included): the read comes first."""
    try:
        policy = load_policy(paths.policy_file())
        if not policy.auto_transcribe:
            return ""
        result = transcribe_notes(chat, since, until, policy.auto_transcribe, budget=AUTO_BUDGET)
    except ChatNotFound:
        return ""  # the read reports it
    except (ExportError, ValueError, OSError, sqlite3.Error, subprocess.TimeoutExpired) as exc:
        return f"Voice notes were not transcribed automatically: {exc}"
    if not (result.done or result.failed or result.stopped):
        return ""
    return "\n".join(result.lines(this_run_only=True))


def transcribe_notes(chat: str, since: datetime | None, until: datetime | None, limit: int,
                     budget: float | None = None) -> Transcription:
    """Transcribe the newest `limit` voice notes of a chat that can be and still have no transcript.

    `budget` caps the seconds spent waiting for another run plus transcribing."""
    limit = max(1, min(limit, 100))
    status = ensure_fresh()  # the read needs it anyway, so it is not charged to the budget
    if not status.get("ok"):
        raise ExportError(f"Could not refresh: {status.get('error', 'unknown error')}")
    with connect() as conn:
        store = Store(conn)
        locale = store.policy.transcribe
        if not locale:
            raise ValueError(TRANSCRIBE_OFF)
        notes = store.voice_notes(chat, since, until)

    def states() -> dict[str, list]:  # newest first, read after the cache so done notes never take a slot
        cached, skips, found = transcripts.load(), transcripts.skips(), defaultdict(list)
        for n in notes:
            key = (n["Z_PK"], n["ZSTANZAID"])
            found[transcripts.voice_state(n, transcripts.lookup(cached, *key), skips.get(key))].append(n)
        return found

    found, deadline = states(), None if budget is None else time.monotonic() + budget
    result, gone = Transcription(locale), 0
    usable = ("pending",) if budget is not None else ("pending", "deferred")  # a manual run takes its time

    def todo_of(found: dict[str, list]) -> list:
        return [n for n in notes if any(n in found[state] for state in usable)][:limit]

    if todo_of(found):
        with lock("transcribe.lock", wait=_left(deadline)):  # one run at a time: they share data/audio
            found = states()  # again: the run that held the lock may have done some of them
            todo = todo_of(found)
            if todo and deadline is not None and _left(deadline) < MIN_WORK:
                result.stopped = len(todo)  # the wait used the budget up: do not start copying
            elif todo:
                done, result.failed, result.stopped, gone = _transcribe(todo, locale, deadline)
                result.done = len(done)
    result.already, result.too_long, result.no_id = len(found["done"]), len(found["too_long"]), len(found["no_id"])
    result.not_downloaded = len(found["missing"]) + gone
    result.failed += len(found["failed"]) if budget is None else 0  # a manual run says what is waiting
    return result


def _left(deadline: float | None, floor: float = 0.0) -> float | None:
    return None if deadline is None else max(floor, deadline - time.monotonic())


def _transcribe(todo: list, locale: str, deadline: float | None) -> tuple[list[dict], int, int, int]:
    """Copy, transcribe, delete, save: returns (transcribed, failed, stopped by the deadline, not downloaded).

    Notes finished before the deadline are kept even when the batch is cut short. Notes that could not be
    copied or transcribed are recorded so that later runs leave them alone for a while."""
    done: list[dict] = []
    skipped: dict[tuple[int, str], str] = {}
    audio, timed_out, files, late = paths.audio_dir(), False, {}, 0
    try:
        _empty(audio)  # leftovers of an interrupted run
        copy = copy_audio({n["Z_PK"]: n["ZSTANZAID"] for n in todo}, deadline)
        if not copy.get("ok"):
            raise ExportError(f"WAExport could not copy the voice notes: {copy.get('error', 'unknown error')}")
        files = {c["file"]: (c["pk"], c["stanza"]) for c in copy.get("copied", [])}
        by_pk = {n["Z_PK"]: n["ZSTANZAID"] for n in todo}
        for s in copy.get("skipped", []):  # path but no file, unsupported, too large, unreadable, out of time
            if s.get("reason") == "out of time":
                late += 1  # never reached: the next read tries again
            elif s.get("pk") in by_pk:
                skipped[(s["pk"], by_pk[s["pk"]])] = "missing" if s.get("reason") == "not downloaded" else "failed"
        if files and deadline is not None and _left(deadline) < MIN_WORK:
            timed_out = True  # the copy used the budget up: these wait for the next read, not a failure
        elif files:
            timeout = 60 + sum(n["media_seconds"] or 0 for n in todo) / 5
            if deadline is not None:
                timeout = min(timeout, _left(deadline))
            items, timed_out = _transcriber_run([locale, *(str(audio / f) for f in files)], timeout)
            for item in items:
                if item.get("file") not in files:
                    continue
                pk, stanza = files.pop(item["file"])  # as WAExport found it, not as the export last saw it
                if "text" in item:
                    done.append({"locale": locale, **item, "pk": pk, "stanza": stanza})
                else:
                    skipped[(pk, stanza)] = "failed"
            if not timed_out:  # it finished without a word on these: failed too
                skipped.update({key: "failed" for key in files.values()})
            elif files and deadline is not None:  # the note it was on is too slow for a read: let others pass
                skipped[next(iter(files.values()))] = "deferred"
    finally:
        _empty(audio)
    # A revoke exported meanwhile must win: keep only what is still there. This waits for an export in
    # progress however long it takes, like the read that follows would: giving up would lose finished text.
    with lock(), connect() as conn:
        done = transcripts.save(done, conn, skipped)
    gone = sum(why == "missing" for why in skipped.values())
    failed = sum(why == "failed" for why in skipped.values())
    return done, failed, late + (len(files) if timed_out else 0), gone


def _empty(folder: Path) -> None:
    """Delete the copied audio files (only regular files; the folder itself stays, private)."""
    if folder.is_dir() and not folder.is_symlink():
        for item in folder.iterdir():
            if item.is_file() and not item.is_symlink():
                item.unlink(missing_ok=True)
