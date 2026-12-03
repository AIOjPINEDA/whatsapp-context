"""Locations, read on each call so environment overrides (used by tests) apply, and private writes."""

import os
from pathlib import Path
from urllib.parse import quote

REPO = Path(__file__).resolve().parents[2]
WHATSAPP_DB = Path("~/Library/Group Containers/group.net.whatsapp.WhatsApp.shared/ChatStorage.sqlite").expanduser()
DEFAULT_DATA_DIR = Path("~/.local/share/whatsapp-context").expanduser()


def data_dir() -> Path:
    """Folder of the export, its status and the transcript cache (WA_DATA_DIR overrides it)."""
    return Path(os.environ.get("WA_DATA_DIR") or DEFAULT_DATA_DIR).expanduser()


def policy_file() -> Path:
    """The user's policy, config/policy.toml in the repo (WA_POLICY overrides it)."""
    return Path(os.environ.get("WA_POLICY", REPO / "config" / "policy.toml")).expanduser()


def claude_file(policy: Path) -> Path:
    """Changes made from a chat (whatsapp_allow / revoke / exclude) live next to the policy."""
    return policy.with_name("policy-claude.toml")


def helper_app() -> Path:
    """The installed WAExport.app, the only app with Full Disk Access (WA_HELPER_APP overrides it)."""
    return Path(os.environ.get("WA_HELPER_APP", "/Applications/WAExport.app"))


def transcriber() -> Path:
    """The wa-transcribe binary built in the repo (WA_TRANSCRIBER overrides it)."""
    return Path(os.environ.get("WA_TRANSCRIBER") or REPO / "build" / "wa-transcribe")


def export_db() -> Path:
    """The filtered export WAExport writes."""
    return data_dir() / "wa.sqlite"


def status_file() -> Path:
    """WAExport's answer to the last export run."""
    return data_dir() / "status.json"


def selection_file() -> Path:
    """The content chats and the cutoff WAExport applies on its next export."""
    return data_dir() / "selection.json"


def audio_dir() -> Path:
    """Where WAExport puts the voice-note copies, deleted once transcribed."""
    return data_dir() / "audio"


def audio_request_file() -> Path:
    """The voice notes WAExport is asked to copy."""
    return data_dir() / "audio-request.json"


def audio_status_file() -> Path:
    """WAExport's answer to the last audio run."""
    return data_dir() / "audio.json"


def ro_uri(path: Path, immutable: bool = False) -> str:
    """SQLite URI that opens `path` read-only (quoted, so any character in it is safe)."""
    return f"file:{quote(str(path))}?mode=ro" + ("&immutable=1" if immutable else "")


def write_private(path: Path, text: str) -> None:
    """Replace `path` atomically with a file only its owner can read, 0600 from the moment it exists."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.unlink(missing_ok=True)  # O_EXCL below then never reuses a stale file or follows a planted link
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as handle:
        handle.write(text)
    tmp.replace(path)
