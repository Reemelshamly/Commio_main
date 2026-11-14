"""Token service for candidate interview portal.

Generates and resolves interview access tokens (inv_<name>_<random>).
Tokens are stored in .tips-cache/org/tokens/{token}.json with 7-day expiry.
"""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from utils.paths import (
    org_cache_dir,
    org_interview_token_path,
    org_interview_session_path,
    org_interview_session_dir,
)
from org.models import InterviewSession
from org.store import get_job, get_candidate, get_interview_session


class TokenError(ValueError):
    """Token-related error."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _expiry_iso(days: int = 7) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def generate_token(job_id: str, candidate_id: str) -> str:
    """Generate a new interview access token.

    Format: inv_<candidate_name_slug>_<random8>
    Stored in .tips-cache/org/tokens/{token}.json with expiresAt (7 days).
    """
    job = get_job(job_id)
    if not job:
        raise TokenError(f"Job {job_id} not found")

    candidate = get_candidate(candidate_id)
    if not candidate:
        raise TokenError(f"Candidate {candidate_id} not found")

    if candidate.job_id != job_id:
        raise TokenError("Candidate is not associated with this job")

    name_slug = "".join(c.lower() for c in candidate.name if c.isalnum())[:12]
    random_part = secrets.token_urlsafe(8).replace("-", "").replace("_", "")[:8]
    token = f"inv_{name_slug}_{random_part}"

    token_dir = org_cache_dir() / "tokens"
    token_dir.mkdir(parents=True, exist_ok=True)
    token_path = token_dir / f"{token}.json"

    payload = {
        "token": token,
        "job_id": job_id,
        "candidate_id": candidate_id,
        "interview_id": None,
        "created_at": _now_iso(),
        "expires_at": _expiry_iso(7),
        "used_at": None,
        "status": "active",
    }

    token_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    interview = create_interview_session(
        candidate_id=candidate_id,
        job_id=job_id,
        status="scheduled",
        token=token,
    )

    payload["interview_id"] = interview.id
    token_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    return token


def resolve_token(token: str) -> dict[str, Any]:
    """Resolve a token to its payload.

    Returns dict with job, candidate, interview_session, and token payload.
    Raises TokenError if token not found, expired, or already used.
    """
    token_path = org_interview_token_path(token)
    if not token_path.exists():
        raise TokenError("Invalid or expired interview link")

    try:
        payload = json.loads(token_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise TokenError("Invalid token data")

    if payload.get("status") != "active":
        raise TokenError("This interview link has already been used or is inactive")

    expires_at = datetime.fromisoformat(payload["expires_at"].replace("Z", "+00:00"))
    if datetime.now(timezone.utc) > expires_at:
        payload["status"] = "expired"
        token_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        raise TokenError("This interview link has expired")

    job = get_job(payload["job_id"])
    candidate = get_candidate(payload["candidate_id"])
    interview = None
    if payload.get("interview_id"):
        interview = get_interview_session(payload["interview_id"])

    if not job or not candidate:
        raise TokenError("Associated job or candidate not found")

    return {
        "token": token,
        "job": job.model_dump(mode="json") if job else None,
        "candidate": candidate.model_dump(mode="json") if candidate else None,
        "interview_session": interview.model_dump(mode="json") if interview else None,
        "payload": payload,
    }


def mark_token_used(token: str) -> None:
    """Mark token as used after candidate starts interview."""
    token_path = org_interview_token_path(token)
    if not token_path.exists():
        return
    try:
        payload = json.loads(token_path.read_text(encoding="utf-8"))
        payload["status"] = "used"
        payload["used_at"] = _now_iso()
        token_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        if payload.get("interview_id"):
            update_interview_session(payload["interview_id"], status="in_progress")
    except Exception:
        pass


def get_token_status(token: str) -> dict[str, Any] | None:
    """Get token status without validation."""
    token_path = org_interview_token_path(token)
    if not token_path.exists():
        return None
    try:
        return json.loads(token_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def list_tokens(job_id: str | None = None, candidate_id: str | None = None) -> list[dict[str, Any]]:
    """List all tokens, optionally filtered."""
    token_dir = org_cache_dir() / "tokens"
    if not token_dir.exists():
        return []

    tokens = []
    for token_file in token_dir.glob("*.json"):
        try:
            payload = json.loads(token_file.read_text(encoding="utf-8"))
            if job_id and payload.get("job_id") != job_id:
                continue
            if candidate_id and payload.get("candidate_id") != candidate_id:
                continue
            tokens.append(payload)
        except Exception:
            continue

    tokens.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return tokens


def revoke_token(token: str) -> bool:
    """Revoke a token (mark as revoked)."""
    token_path = org_interview_token_path(token)
    if not token_path.exists():
        return False
    try:
        payload = json.loads(token_path.read_text(encoding="utf-8"))
        payload["status"] = "revoked"
        token_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    except Exception:
        return False


def create_interview_session(
    *,
    candidate_id: str,
    job_id: str,
    status: str = "scheduled",
    token: str = "",
    recording_path: str | None = None,
) -> InterviewSession:
    """Create an interview session (re-export from store for convenience)."""
    from org.store import create_interview_session as _create_interview_session
    return _create_interview_session(
        candidate_id=candidate_id,
        job_id=job_id,
        status=status,
        token=token,
        recording_path=recording_path,
    )


def update_interview_session(interview_id: str, **changes: Any) -> InterviewSession | None:
    """Update an interview session (re-export from store for convenience)."""
    from org.store import update_interview_session as _update_interview_session
    return _update_interview_session(interview_id, **changes)