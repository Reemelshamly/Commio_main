"""Candidate recording intake for org interview portal.

POST /api/org/candidate-interviews/{token}/upload
Accepts WebM blob, stores to recordings/{interview_id}_candidate.webm,
runs through existing process_recorded_session pipeline.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import UploadFile

from utils.paths import (
    recordings_dir,
    session_dir,
    org_interview_session_path,
    org_interview_session_dir,
)
from agents.recorded_interview import (
    create_session as create_recorded_session,
    process_session as process_recorded_session,
    RecordedInterviewError,
    MAX_VIDEO_BYTES,
)
from org.interview_link import resolve_token, mark_token_used
from org.store import update_interview_session


async def save_candidate_recording(token: str, video_file: UploadFile) -> dict[str, Any]:
    """Save candidate's WebM recording and start processing pipeline.

    Args:
        token: Interview access token (inv_...)
        video_file: WebM video upload from candidate

    Returns:
        Dict with session_path and interview_id for status polling.
    """
    token_data = resolve_token(token)
    interview_session = token_data.get("interview_session")
    job = token_data.get("job")
    candidate = token_data.get("candidate")

    if not interview_session:
        raise RecordedInterviewError("No interview session associated with this token")

    interview_id = interview_session["id"]
    job_id = token_data["payload"]["job_id"]
    candidate_id = token_data["payload"]["candidate_id"]

    if not job:
        raise RecordedInterviewError("Job not found")

    session_dir_path = org_interview_session_dir(interview_id)
    session_dir_path.mkdir(parents=True, exist_ok=True)

    recordings_dir().mkdir(parents=True, exist_ok=True)
    video_filename = f"{interview_id}_candidate.webm"
    video_path = recordings_dir() / video_filename

    total_bytes = 0
    try:
        with video_path.open("wb") as output:
            while chunk := await video_file.read(1024 * 1024):
                total_bytes += len(chunk)
                if total_bytes > MAX_VIDEO_BYTES:
                    video_path.unlink(missing_ok=True)
                    raise RecordedInterviewError("Video file exceeds size limit (500MB)")
                output.write(chunk)
    except Exception:
        video_path.unlink(missing_ok=True)
        raise

    if total_bytes == 0:
        video_path.unlink(missing_ok=True)
        raise RecordedInterviewError("Video file is empty")

    cv_path = session_dir_path / "cv_raw.txt"
    if not cv_path.exists():
        cv_path.write_text(candidate.get("cv_summary", "") if candidate else "", encoding="utf-8")

    jd_text = job.get("description", "") if job else ""
    jd_path = session_dir_path / "job_description.txt"
    jd_path.write_text(jd_text, encoding="utf-8")

    recorded_session_id = str(uuid.uuid4())
    recorded_session = create_recorded_session(
        session_id=recorded_session_id,
        role=job.get("title", "") if job else "",
        company="",
        job_description=jd_text,
        cv_path=cv_path,
        video_path=video_path,
    )

    session_file = session_dir(recorded_session_id) / "org_interview_link.json"
    session_file.write_text(json.dumps({
        "org_interview_id": interview_id,
        "org_job_id": job_id,
        "org_candidate_id": candidate_id,
        "token": token,
        "recorded_session_id": recorded_session_id,
        "linked_at": datetime.now(timezone.utc).isoformat(),
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    update_interview_session(
        interview_id,
        status="in_progress",
        started_at=datetime.now(timezone.utc).isoformat(),
        recording_path=str(video_path),
        recorded_session_id=recorded_session_id,
    )
    mark_token_used(token)

    process_recorded_session(recorded_session_id)

    return {
        "session_id": recorded_session_id,
        "interview_id": interview_id,
        "status": "uploaded",
        "message": "Recording uploaded successfully. Processing started.",
    }


def get_candidate_interview_status(token: str) -> dict[str, Any]:
    """Get interview status for candidate portal polling."""
    token_data = resolve_token(token)
    interview_session = token_data.get("interview_session")

    if not interview_session:
        raise RecordedInterviewError("No interview session associated with this token")

    interview_id = interview_session["id"]
    session_dir_path = org_interview_session_dir(interview_id)

    link_file = session_dir_path / "org_interview_link.json"
    recorded_session_id = None
    if link_file.exists():
        try:
            link_data = json.loads(link_file.read_text(encoding="utf-8"))
            recorded_session_id = link_data.get("recorded_session_id")
        except Exception:
            pass

    if not recorded_session_id:
        return {
            "interview_id": interview_id,
            "status": interview_session.get("status", "scheduled"),
            "message": "Waiting for recording upload",
        }

    from agents.recorded_interview import get_session as get_recorded_session, reconcile_tips_progress as reconcile_recorded_progress, session_status as recorded_session_status

    reconcile_recorded_progress(recorded_session_id)
    recorded_session = get_recorded_session(recorded_session_id)

    if not recorded_session:
        return {
            "interview_id": interview_id,
            "status": "processing",
            "message": "Processing not yet started",
        }

    return {
        "interview_id": interview_id,
        "recorded_session_id": recorded_session_id,
        "status": recorded_session.get("status", "unknown"),
        "completed_stages": recorded_session.get("completed_stages", []),
        "error": recorded_session.get("error"),
        "tips_ready": bool((recorded_session.get("handoff") or {}).get("ready")),
    }