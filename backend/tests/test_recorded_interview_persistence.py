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


def test_session_status_backfills_facial_timeline_for_legacy_summary(
    tmp_path: Path, monkeypatch
) -> None:
    session_id = "legacy-session"
    session_directory = tmp_path / session_id
    facial_directory = session_directory / "facial_analysis"
    facial_directory.mkdir(parents=True)
    session_file = session_directory / "recorded_session.json"
    monkeypatch.setattr(recorded_interview, "session_dir", lambda _: session_directory)
    monkeypatch.setattr(recorded_interview, "recorded_session_path", lambda _: session_file)

    csv_contents = {
        "blendshapes.csv": "face_detected,jawOpen\nTrue,0.2\n",
        "eye_landmarks.csv": (
            "face_detected,left_eye_opening,right_eye_opening\nTrue,0.3,0.4\n"
        ),
        "gaze.csv": (
            "timestamp,gaze_state,blink_event,blink_signal\n"
            "0,CAMERA,True,0.8\n0.04,CAMERA,True,0.9\n"
        ),
        "expressions.csv": (
            "timestamp,face_detected,smile_activity,brow_activity,"
            "facial_expressiveness,smile_active,brow_raise_active\n"
            "0,True,0.2,0.1,0.2,False,False\n"
        ),
    }
    for filename, contents in csv_contents.items():
        (facial_directory / filename).write_text(contents, encoding="utf-8")

    session = {
        "session_id": session_id,
        "status": "completed",
        "completed_stages": ["completed"],
        "context": {"video": {"facial_analysis": {"status": "completed"}}},
    }
    recorded_interview._write_session(session_id, session)

    status = recorded_interview.session_status(session)
    stored = json.loads(session_file.read_text(encoding="utf-8"))

    assert status["facial_analysis"]["timeline_version"] == 2
    assert status["facial_analysis"]["events"][0]["category"] == "blink"
    assert stored["context"]["video"]["facial_analysis"]["events"]
    assert json.loads(
        (facial_directory / "summary.json").read_text(encoding="utf-8")
    )["events"]
