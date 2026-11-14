from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from agents import recorded_interview


def test_concurrent_session_writes_are_atomic_and_do_not_share_temp_file(
    tmp_path: Path, monkeypatch
) -> None:
    session_file = tmp_path / "session" / "recorded_session.json"
    monkeypatch.setattr(recorded_interview, "recorded_session_path", lambda _: session_file)

    def write_session(index: int) -> None:
        for revision in range(5):
            recorded_interview._write_session(
                "session-id",
                {"writer": index, "revision": revision, "payload": "x" * 20_000},
            )

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(write_session, range(8)))

    stored = json.loads(session_file.read_text(encoding="utf-8"))
    assert stored["writer"] in range(8)
    assert stored["revision"] == 4
    assert stored["payload"] == "x" * 20_000
    assert list(session_file.parent.glob("recorded_session.json.*.tmp")) == []


def test_session_reader_waits_for_completed_atomic_write(
    tmp_path: Path, monkeypatch
) -> None:
    session_file = tmp_path / "session" / "recorded_session.json"
    monkeypatch.setattr(recorded_interview, "recorded_session_path", lambda _: session_file)
    expected = {"status": "analyzing_speech", "payload": "ready"}
    recorded_interview._write_session("session-id", expected)

    assert recorded_interview.get_session("session-id") == expected
