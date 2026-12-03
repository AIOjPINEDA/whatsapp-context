"""Readers are told which voice notes lack a transcript, and auto_transcribe fills them in when a chat is read."""

import threading
import time
from datetime import UTC, datetime

import pytest
from test_cli import wa
from test_transcribe import voice_env, voice_note  # noqa: F401

from whatsapp_context import exporter, transcripts, voice
from whatsapp_context.db import connect
from whatsapp_context.store import Store
from whatsapp_context.text import to_coredata


def read(chat: str = "Grupo Proyecto") -> str:
    with connect() as conn:
        return Store(conn).messages(chat)


def test_messages_list_voice_notes_without_a_transcript(voice_env):  # noqa: F811
    voice_note(voice_env, 20, 1, "Media/111/nota.opus")
    voice_note(voice_env, 21, 1, None)  # WhatsApp never downloaded it
    voice_note(voice_env, 22, 1, "Media/111/long.opus", seconds=16 * 60)
    exporter.refresh()
    footer = read().rsplit("\n\n", 1)[1]
    assert footer == ("Voice notes: 1 voice note not transcribed: whatsapp_transcribe can transcribe them on this "
                      "Mac; 1 voice note not downloaded on this Mac (play them once in WhatsApp); 1 voice note over "
                      "15 min, not transcribed.")
    voice.transcribe("Grupo Proyecto")
    assert "not transcribed: whatsapp" not in read()


def test_the_footer_says_when_transcription_is_off(env):
    voice_note(env, 20, 1, "Media/111/nota.opus")
    exporter.refresh()
    assert "1 voice note not transcribed: transcription is off" in read()
    assert "Voice notes:" not in read("Ana Investigadora")  # no voice notes, no footer


def test_inbox_counts_voice_notes_to_transcribe(voice_env):  # noqa: F811
    now = to_coredata(datetime.now(UTC))
    voice_note(voice_env, 20, 1, "Media/111/nota.opus")
    voice_env["writer"].execute("UPDATE ZWAMESSAGE SET ZMESSAGEDATE = ? WHERE Z_PK = 20", (now,))
    voice_env["writer"].execute("UPDATE ZWACHATSESSION SET ZLASTMESSAGEDATE = ?, ZLASTMESSAGE = 20 WHERE Z_PK = 1",
                                (now,))
    voice_env["writer"].commit()
    exporter.refresh()
    with connect() as conn:
        assert "· 1 voice note not transcribed" in Store(conn).inbox(hours=1)
    voice.transcribe("Grupo Proyecto")
    with connect() as conn:
        assert "voice note not transcribed" not in Store(conn).inbox(hours=1)


def test_auto_transcribe_runs_once_when_a_chat_is_read(voice_env, capsys):  # noqa: F811
    voice_env["policy"].write_text(voice_env["policy"].read_text() + "auto_transcribe = 2\n")
    for pk in (20, 21, 22):
        voice_note(voice_env, pk, 1, f"Media/111/nota{pk}.opus")
    code, out = wa(capsys, "read", "Grupo Proyecto")
    assert code == 0 and "Transcribed 2 voice notes on this Mac (es-ES)" in out
    assert "1 voice note not transcribed" in out  # the oldest one: the limit is per read
    assert set(transcripts.load()) == {21, 22}
    code, out = wa(capsys, "read", "Grupo Proyecto")  # done notes take no slot: the older one comes next
    assert "Transcribed 1 voice note on this Mac" in out and set(transcripts.load()) == {20, 21, 22}
    code, out = wa(capsys, "read", "Grupo Proyecto")
    assert "Transcribed" not in out and voice_env["seen"].read_text().count("opus") == 3  # nothing reprocessed


def test_auto_transcribe_does_not_wait_long_for_another_run(voice_env, monkeypatch):  # noqa: F811
    voice_env["policy"].write_text(voice_env["policy"].read_text() + "auto_transcribe = 2\n")
    voice_note(voice_env, 20, 1, "Media/111/nota.opus")
    monkeypatch.setattr(voice, "AUTO_BUDGET", 0.5)
    with exporter.lock("transcribe.lock"):
        started = time.monotonic()
        note = voice.auto_transcribe("Grupo Proyecto")
    assert time.monotonic() - started < 5 and "another transcription is running" in note
    assert not transcripts.load() and not voice_env["seen"].exists()  # nothing was copied or transcribed


def test_a_run_that_waited_skips_what_the_other_run_did(voice_env):  # noqa: F811
    voice_note(voice_env, 20, 1, "Media/111/nota.opus")
    exporter.refresh()
    result = {}
    with exporter.lock("transcribe.lock"):
        waiting = threading.Thread(target=lambda: result.update(run=voice.transcribe_notes(
            "Grupo Proyecto", None, None, 5)))
        waiting.start()
        time.sleep(0.5)  # it has chosen its notes and now waits for the lock
        with connect() as conn:
            notes = Store(conn).voice_notes("Grupo Proyecto", None, None)
        voice._transcribe(notes, "es-ES", None)
    waiting.join(10)
    assert (result["run"].done, result["run"].already) == (0, 1)
    first = result["run"].lines()[0]
    assert first.startswith("Transcribed 0 voice notes") and "1 already had" in first
    assert voice_env["seen"].read_text().count("opus") == 1


def test_auto_transcribe_problems_never_block_the_read(voice_env, tmp_path, monkeypatch, capsys):  # noqa: F811
    broken = tmp_path / "bin" / "broken"
    broken.write_text('#!/bin/sh\necho \'{"error":"speech model for es_ES is not installed"}\'\n')
    broken.chmod(0o755)
    monkeypatch.setenv("WA_TRANSCRIBER", str(broken))
    voice_env["policy"].write_text(voice_env["policy"].read_text() + "auto_transcribe = 5\n")
    voice_note(voice_env, 20, 1, "Media/111/nota.opus")
    code, out = wa(capsys, "read", "Grupo Proyecto")
    assert code == 0 and "Voice notes were not transcribed automatically: Transcription: speech model" in out
    assert "[audio 0:23 · not transcribed]" in out


def test_auto_transcribe_must_be_small_and_needs_a_language(env):
    base = env["policy"].read_text()
    for bad in ("auto_transcribe = 21\n", "auto_transcribe = true\n", "auto_transcribe = 3\n"):
        env["policy"].write_text(base + bad)  # the last one has no transcribe = "<language>"
        assert not exporter.refresh()["ok"]


def test_auto_transcribe_does_not_wait_long_for_an_export(voice_env, monkeypatch):  # noqa: F811
    voice_env["policy"].write_text(voice_env["policy"].read_text() + "auto_transcribe = 2\n")
    voice_note(voice_env, 20, 1, "Media/111/nota.opus")
    exporter.refresh()
    monkeypatch.setattr(voice, "AUTO_BUDGET", 0.5)
    monkeypatch.setattr(voice, "MIN_WORK", 0)
    with exporter.lock():  # an export in progress holds it while WAExport would copy
        started = time.monotonic()
        note = voice.auto_transcribe("Grupo Proyecto")
    assert time.monotonic() - started < 5 and "WhatsApp data is being exported" in note


def test_a_batch_cut_short_keeps_the_notes_it_finished(voice_env, tmp_path, monkeypatch):  # noqa: F811
    slow = tmp_path / "bin" / "slow"
    slow.write_text("#!/bin/sh\nshift\nprintf '{\"file\":\"%s\",\"text\":\"hola\"}\\n' \"$(basename \"$1\")\"\n"
                    "exec sleep 30\n")
    slow.chmod(0o755)
    monkeypatch.setenv("WA_TRANSCRIBER", str(slow))
    voice_env["policy"].write_text(voice_env["policy"].read_text() + "auto_transcribe = 3\n")
    for pk in (20, 21):
        voice_note(voice_env, pk, 1, f"Media/111/nota{pk}.opus")
    monkeypatch.setattr(voice, "AUTO_BUDGET", 6)
    monkeypatch.setattr(voice, "MIN_WORK", 0)
    started = time.monotonic()
    note = voice.auto_transcribe("Grupo Proyecto")
    assert time.monotonic() - started < 15
    assert "Transcribed 1 voice note" in note and "Stopped at the time limit: 1 voice note left" in note
    assert len(transcripts.load()) == 1 and not any((voice_env["data"] / "audio").iterdir())


def test_notes_without_a_message_id_are_never_pending(voice_env):  # noqa: F811
    voice_note(voice_env, 20, 1, "Media/111/nota20.opus")
    voice_note(voice_env, 22, 1, "Media/111/nota22.opus")  # the newest one
    voice_env["writer"].execute("UPDATE ZWAMESSAGE SET ZSTANZAID = NULL WHERE Z_PK = 22")  # WAExport cannot find it
    voice_env["writer"].commit()
    exporter.refresh()
    footer = read().rsplit("\n\n", 1)[1]
    assert "1 voice note not transcribed: whatsapp_transcribe" in footer
    assert "1 voice note without a message ID in WhatsApp, which cannot be transcribed" in footer
    run = voice.transcribe_notes("Grupo Proyecto", None, None, 1)  # it must not take the only slot
    assert (run.done, run.no_id, run.failed) == (1, 1, 0) and set(transcripts.load()) == {20}
    assert "not transcribed: whatsapp_transcribe" not in read()
    voice_env["policy"].write_text(voice_env["policy"].read_text() + "auto_transcribe = 1\n")
    assert voice.auto_transcribe("Grupo Proyecto") == ""  # nothing left to do, nothing to say


def test_inbox_counts_only_notes_that_can_be_transcribed(voice_env):  # noqa: F811
    now = to_coredata(datetime.now(UTC))
    voice_note(voice_env, 20, 1, "Media/111/nota.opus")
    voice_note(voice_env, 21, 1, "Media/111/long.opus", seconds=16 * 60)
    voice_note(voice_env, 22, 1, "Media/111/sin-id.opus")
    voice_env["writer"].execute("UPDATE ZWAMESSAGE SET ZSTANZAID = NULL WHERE Z_PK = 22")
    voice_env["writer"].execute("UPDATE ZWAMESSAGE SET ZMESSAGEDATE = ? WHERE Z_PK IN (20, 21, 22)", (now,))
    voice_env["writer"].execute("UPDATE ZWACHATSESSION SET ZLASTMESSAGEDATE = ?, ZLASTMESSAGE = 20 WHERE Z_PK = 1",
                                (now,))
    voice_env["writer"].commit()
    exporter.refresh()
    with connect() as conn:
        assert "· 1 voice note not transcribed" in Store(conn).inbox(hours=1)


def test_a_read_with_little_budget_left_does_not_start_a_copy(voice_env, monkeypatch):  # noqa: F811
    voice_env["policy"].write_text(voice_env["policy"].read_text() + "auto_transcribe = 2\n")
    voice_note(voice_env, 20, 1, "Media/111/nota.opus")
    monkeypatch.setattr(voice, "AUTO_BUDGET", 3)  # under MIN_WORK
    note = voice.auto_transcribe("Grupo Proyecto")
    assert "Stopped at the time limit: 1 voice note left" in note and not voice_env["seen"].exists()


def test_notes_that_fail_are_left_alone_so_older_ones_get_their_turn(voice_env, tmp_path, monkeypatch):  # noqa: F811
    picky = tmp_path / "bin" / "picky"  # fails on nota22, transcribes the rest
    picky.write_text("#!/bin/sh\nshift\nfor f in \"$@\"; do b=$(basename \"$f\"); case $b in *22*) "
                     "printf '{\"file\":\"%s\",\"error\":\"bad audio\"}\\n' \"$b\";; *) "
                     "printf '{\"file\":\"%s\",\"text\":\"hola\"}\\n' \"$b\";; esac; done\n")
    picky.chmod(0o755)
    monkeypatch.setenv("WA_TRANSCRIBER", str(picky))
    voice_env["policy"].write_text(voice_env["policy"].read_text() + "auto_transcribe = 1\n")
    for pk in (20, 21, 22):
        voice_note(voice_env, pk, 1, f"Media/111/nota{pk}.opus")
    assert "1 voice note could not be transcribed" in voice.auto_transcribe("Grupo Proyecto")  # 22, newest
    assert "Transcribed 1 voice note" in voice.auto_transcribe("Grupo Proyecto")  # 21: 22 waits a day
    assert "Transcribed 1 voice note" in voice.auto_transcribe("Grupo Proyecto")  # 20
    assert set(transcripts.load()) == {20, 21}
    with connect() as conn:
        out = Store(conn).messages("Grupo Proyecto")
    assert "could not be transcribed (tried again tomorrow)" in out and "[audio 0:23 · could not be transcribed]" in out


def test_a_copy_that_ends_past_the_budget_starts_no_transcription(voice_env, monkeypatch):  # noqa: F811
    voice_env["policy"].write_text(voice_env["policy"].read_text() + "auto_transcribe = 2\n")
    voice_note(voice_env, 20, 1, "Media/111/nota.opus")
    real = voice.copy_audio

    def slow_copy(notes, wait=None):
        result = real(notes, wait)
        time.sleep(1.2)  # WAExport finishes after the budget is gone
        return result

    monkeypatch.setattr(voice, "copy_audio", slow_copy)
    monkeypatch.setattr(voice, "AUTO_BUDGET", 1)
    monkeypatch.setattr(voice, "MIN_WORK", 0.5)
    note = voice.auto_transcribe("Grupo Proyecto")
    assert "Stopped at the time limit: 1 voice note left" in note and not voice_env["seen"].exists()
    assert not transcripts.skips() and not any(voice.paths.audio_dir().iterdir())  # not a failure, no copies left


def test_a_copy_that_could_only_start_past_the_budget_never_starts(voice_env, monkeypatch):  # noqa: F811
    voice_note(voice_env, 20, 1, "Media/111/nota.opus")
    exporter.refresh()
    monkeypatch.setattr(voice, "run_helper", lambda verb: pytest.fail("WAExport started past the budget"))
    result = voice.copy_audio({20: "V20"}, deadline=time.monotonic() + 1)  # under MIN_WORK once the lock is held
    assert result["copied"] == [] and result["skipped"] == [{"pk": 20, "reason": "out of time"}]


def test_notes_waexport_ran_out_of_time_for_are_not_failures(voice_env, monkeypatch):  # noqa: F811
    for pk in (20, 21):
        voice_note(voice_env, pk, 1, f"Media/111/nota{pk}.opus")
    exporter.refresh()
    real = voice.copy_audio

    def half(notes, deadline=None):
        result = real({20: notes[20]}, deadline)
        return {**result, "skipped": [*result["skipped"], {"pk": 21, "reason": "out of time"}]}

    monkeypatch.setattr(voice, "copy_audio", half)
    result = voice.transcribe_notes("Grupo Proyecto", None, None, 5)
    assert (result.done, result.failed, result.stopped) == (1, 0, 1) and not transcripts.skips()


def test_finished_text_waits_for_an_export_in_progress_instead_of_being_lost(voice_env, monkeypatch):  # noqa: F811
    voice_note(voice_env, 20, 1, "Media/111/nota.opus")
    exporter.refresh()
    real, held = voice._transcriber_run, threading.Event()

    def export_starts_meanwhile(args, timeout):
        out = real(args, timeout)
        threading.Thread(target=hold_export, daemon=True).start()
        held.wait(5)
        return out

    def hold_export():
        with exporter.lock():
            held.set()
            time.sleep(1.5)

    monkeypatch.setattr(voice, "_transcriber_run", export_starts_meanwhile)
    monkeypatch.setattr(voice, "AUTO_BUDGET", 1.2)
    monkeypatch.setattr(voice, "MIN_WORK", 0)
    result = voice.transcribe_notes("Grupo Proyecto", None, None, 5, budget=1.2)
    assert result.done == 1 and set(transcripts.load()) == {20}


def test_a_note_too_slow_for_a_read_lets_older_ones_through(voice_env, tmp_path, monkeypatch):  # noqa: F811
    slow = tmp_path / "bin" / "slow22"  # hangs on nota22, transcribes the rest at once
    slow.write_text("#!/bin/sh\nshift\nfor f in \"$@\"; do b=$(basename \"$f\"); "
                    "case $b in *22*) exec sleep 30;; esac; "
                    "printf '{\"file\":\"%s\",\"text\":\"hola\"}\\n' \"$b\"; done\n")
    slow.chmod(0o755)
    monkeypatch.setenv("WA_TRANSCRIBER", str(slow))
    voice_env["policy"].write_text(voice_env["policy"].read_text() + "auto_transcribe = 1\n")
    for pk in (21, 22):
        voice_note(voice_env, pk, 1, f"Media/111/nota{pk}.opus")
    monkeypatch.setattr(voice, "AUTO_BUDGET", 3)
    monkeypatch.setattr(voice, "MIN_WORK", 0)
    assert "Stopped at the time limit: 1 voice note" in voice.auto_transcribe("Grupo Proyecto")  # 22 hangs
    assert "Transcribed 1 voice note" in voice.auto_transcribe("Grupo Proyecto")  # 21 gets its turn
    with connect() as conn:
        assert "too slow to transcribe while reading: whatsapp_transcribe" in Store(conn).messages("Grupo Proyecto")
    taken = []
    monkeypatch.setattr(voice, "_transcribe", lambda todo, locale, deadline: (taken.extend(todo), ([], 0, 0, 0))[1])
    voice.transcribe_notes("Grupo Proyecto", None, None, 5)  # whatsapp_transcribe still takes it
    assert [n["Z_PK"] for n in taken] == [22]
