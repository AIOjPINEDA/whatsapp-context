"""Readers are told which voice notes lack a transcript, and auto_transcribe fills them in when a chat is read."""

from datetime import UTC, datetime

from test_cli import wa
from test_transcribe import voice, voice_env  # noqa: F401

from whatsapp_context import exporter, transcripts
from whatsapp_context.store import Store, connect
from whatsapp_context.text import to_coredata


def read(chat: str = "Grupo Proyecto") -> str:
    with connect() as conn:
        return Store(conn).messages(chat)


def test_messages_list_voice_notes_without_a_transcript(voice_env):  # noqa: F811
    voice(voice_env, 20, 1, "Media/111/nota.opus")
    voice(voice_env, 21, 1, None)  # WhatsApp never downloaded it
    voice(voice_env, 22, 1, "Media/111/long.opus", seconds=16 * 60)
    exporter.refresh()
    footer = read().rsplit("\n\n", 1)[1]
    assert footer == ("Voice notes: 1 voice note not transcribed: whatsapp_transcribe can transcribe them on this "
                      "Mac; 1 voice note not downloaded on this Mac (play them once in WhatsApp); 1 voice note over "
                      "15 min, not transcribed.")
    exporter.transcribe("Grupo Proyecto")
    assert "not transcribed: whatsapp" not in read()


def test_the_footer_says_when_transcription_is_off(env):
    voice(env, 20, 1, "Media/111/nota.opus")
    exporter.refresh()
    assert "1 voice note not transcribed: transcription is off" in read()
    assert "Voice notes:" not in read("Ana Investigadora")  # no voice notes, no footer


def test_inbox_counts_voice_notes_to_transcribe(voice_env):  # noqa: F811
    now = to_coredata(datetime.now(UTC))
    voice(voice_env, 20, 1, "Media/111/nota.opus")
    voice_env["writer"].execute("UPDATE ZWAMESSAGE SET ZMESSAGEDATE = ? WHERE Z_PK = 20", (now,))
    voice_env["writer"].execute("UPDATE ZWACHATSESSION SET ZLASTMESSAGEDATE = ?, ZLASTMESSAGE = 20 WHERE Z_PK = 1",
                                (now,))
    voice_env["writer"].commit()
    exporter.refresh()
    with connect() as conn:
        assert "· 1 voice note not transcribed" in Store(conn).inbox(hours=1)
    exporter.transcribe("Grupo Proyecto")
    with connect() as conn:
        assert "voice note not transcribed" not in Store(conn).inbox(hours=1)


def test_auto_transcribe_runs_once_when_a_chat_is_read(voice_env, capsys):  # noqa: F811
    voice_env["policy"].write_text(voice_env["policy"].read_text() + "auto_transcribe = 2\n")
    for pk in (20, 21, 22):
        voice(voice_env, pk, 1, f"Media/111/nota{pk}.opus")
    code, out = wa(capsys, "read", "Grupo Proyecto")
    assert code == 0 and "Transcribed 2 voice notes on this Mac (es-ES)" in out
    assert "1 voice note not transcribed" in out  # the oldest one: the limit is per read
    assert set(transcripts.load()) == {21, 22}
    code, out = wa(capsys, "read", "Grupo Proyecto")
    assert "Transcribed" not in out and voice_env["seen"].read_text().count("opus") == 2  # nothing reprocessed


def test_auto_transcribe_problems_never_block_the_read(voice_env, tmp_path, monkeypatch, capsys):  # noqa: F811
    broken = tmp_path / "bin" / "broken"
    broken.write_text('#!/bin/sh\necho \'{"error":"speech model for es_ES is not installed"}\'\n')
    broken.chmod(0o755)
    monkeypatch.setenv("WA_TRANSCRIBER", str(broken))
    voice_env["policy"].write_text(voice_env["policy"].read_text() + "auto_transcribe = 5\n")
    voice(voice_env, 20, 1, "Media/111/nota.opus")
    code, out = wa(capsys, "read", "Grupo Proyecto")
    assert code == 0 and "Voice notes were not transcribed automatically: Transcription: speech model" in out
    assert "[audio 0:23 · not transcribed]" in out


def test_auto_transcribe_must_be_small_and_needs_a_language(env):
    base = env["policy"].read_text()
    for bad in ("auto_transcribe = 21\n", "auto_transcribe = true\n", "auto_transcribe = 3\n"):
        env["policy"].write_text(base + bad)  # the last one has no transcribe = "<language>"
        assert not exporter.refresh()["ok"]
