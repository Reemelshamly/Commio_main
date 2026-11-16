"""Filesystem layout helpers for the Commio cache.

Everything is resolved from the repository root so no machine-specific path is
ever hardcoded. ``COMMIO_PROJECT_ROOT`` overrides the auto-detected root (used by
tests and by deployments that relocate the cache).
"""

from __future__ import annotations

import os
from pathlib import Path

__all__ = [
    "project_root",
    "tips_cache_dir",
    "recordings_dir",
    "sessions_dir",
    "results_dir",
    "session_dir",
    "session_tips_output_dir",
    "session_result_path",
    "candidate_audio_path",
    "interviewer_audio_path",
    "video_path",
    "transcript_path",
    "speech_metrics_path",
    "speech_timeline_path",
    "unified_analysis_path",
    "recorded_session_path",
    "live_transcript_path",
    "org_cache_dir",
    "org_jobs_path",
    "org_candidates_path",
    "org_settings_path",
    "org_interviews_path",
    "org_interview_session_dir",
    "org_interview_session_path",
    "org_candidate_cv_dir",
    "org_candidate_cv_path",
    "org_interview_token_path",
]


def project_root() -> Path:
    """Return the Commio project root (the directory holding ``.tips-cache``)."""
    override = os.getenv("COMMIO_PROJECT_ROOT", "").strip()
    if override:
        return Path(override).expanduser().resolve()

    # utils/paths.py -> utils -> backend -> <root>
    return Path(__file__).resolve().parents[2]


def tips_cache_dir() -> Path:
    return project_root() / ".tips-cache"


def recordings_dir() -> Path:
    return tips_cache_dir() / "recordings"


def sessions_dir() -> Path:
    return tips_cache_dir() / "sessions"


def results_dir() -> Path:
    return tips_cache_dir() / "results"


def session_dir(session_id: str) -> Path:
    return sessions_dir() / session_id


def session_tips_output_dir(session_id: str) -> Path:
    return session_dir(session_id) / "tips_output"


def session_result_path(session_id: str) -> Path:
    return results_dir() / session_id / "result.json"


def candidate_audio_path(session_id: str) -> Path:
    return recordings_dir() / f"{session_id}_candidate_audio.wav"


def interviewer_audio_path(session_id: str) -> Path:
    return recordings_dir() / f"{session_id}_interviewer_audio.wav"


def video_path(session_id: str) -> Path:
    return recordings_dir() / f"{session_id}.mp4"


def transcript_path(session_id: str) -> Path:
    return session_tips_output_dir(session_id) / "transcript.json"


def speech_metrics_path(session_id: str) -> Path:
    return session_tips_output_dir(session_id) / "speech_metrics.json"


def speech_timeline_path(session_id: str) -> Path:
    return session_tips_output_dir(session_id) / "speech_timeline.json"


def unified_analysis_path(session_id: str) -> Path:
    return session_tips_output_dir(session_id) / "unified_analysis.json"


def recorded_session_path(session_id: str) -> Path:
    return session_dir(session_id) / "recorded_session.json"


def live_transcript_path(session_id: str) -> Path:
    """Transcript handed to TIPS; live sessions and recorded uploads both use it."""
    return session_dir(session_id) / "live_transcript.json"


def org_cache_dir() -> Path:
    return tips_cache_dir() / "org"


def org_jobs_path() -> Path:
    return org_cache_dir() / "jobs.json"


def org_candidates_path() -> Path:
    return org_cache_dir() / "candidates.json"


def org_settings_path() -> Path:
    return org_cache_dir() / "settings.json"


def org_interviews_path() -> Path:
    return org_cache_dir() / "interviews.json"


def org_interview_session_dir(interview_id: str) -> Path:
    return org_cache_dir() / "sessions" / interview_id


def org_interview_session_path(interview_id: str) -> Path:
    return org_interview_session_dir(interview_id) / "interview_session.json"


def org_candidate_cv_dir(candidate_id: str) -> Path:
    return org_cache_dir() / "candidates" / candidate_id / "cv"


def org_candidate_cv_path(candidate_id: str, cv_filename: str) -> Path:
    return org_candidate_cv_dir(candidate_id) / Path(cv_filename).name


def org_interview_token_path(token: str) -> Path:
    return org_cache_dir() / "tokens" / f"{token}.json"
