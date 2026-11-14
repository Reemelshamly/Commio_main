"""Pydantic model for a candidate application tied to a job posting."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, ConfigDict


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ApplicationStatus(str, Enum):
    """Stage in the automated screening pipeline."""

    APPLIED = "applied"
    CV_SCREENING = "cv_screening"
    SHORTLISTED = "shortlisted"
    INTERVIEW = "interview"
    OFFER = "offer"
    HIRED = "hired"
    REJECTED = "rejected"


class Application(BaseModel):
    """A candidate's application to a specific job, with AI screening results."""

    model_config = ConfigDict(use_enum_values=False)

    id: str
    job_id: str
    candidate_name: str
    email: str
    phone: str = ""
    cv_file_name: str = ""
    cv_summary: str = ""
    cover_letter: str = ""

    # AI screening results (populated by the mock CV scorer)
    status: ApplicationStatus = ApplicationStatus.APPLIED
    compatibility_score: float | None = None
    match_percentage: float | None = None
    screening_notes: str = ""
    skill_matches: list[str] = Field(default_factory=list)
    skill_gaps: list[str] = Field(default_factory=list)
    experience_years: int | None = None

    created_at: str = Field(default_factory=_now_iso)
    updated_at: str = Field(default_factory=_now_iso)


__all__ = ["Application", "ApplicationStatus"]