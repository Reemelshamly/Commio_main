"""Pydantic models for the organization interview section.

These models describe jobs, candidates, organization settings, and interview
sessions. They are intentionally flat and serializable: the store writes them
to JSON files under ``.tips-cache/org/``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, ConfigDict


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class JobType(str, Enum):
    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    CONTRACT = "contract"
    INTERN = "intern"
    TEMPORARY = "temporary"


class JobStatus(str, Enum):
    DRAFT = "draft"
    OPEN = "open"
    CLOSED = "closed"
    ARCHIVED = "archived"


class CandidateStage(str, Enum):
    APPLIED = "applied"
    SCREENING = "screening"
    INTERVIEW = "interview"
    OFFER = "offer"
    HIRED = "hired"
    REJECTED = "rejected"


class InterviewStatus(str, Enum):
    SCHEDULED = "scheduled"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class Role(str, Enum):
    RECRUITER = "recruiter"
    INTERVIEWER = "interviewer"
    MANAGER = "manager"
    ADMIN = "admin"


class EvaluationCriteria(BaseModel):
    """A single scored dimension of a candidate's fit for a role."""

    model_config = ConfigDict(use_enum_values=False)

    name: str
    weight: float = Field(default=1.0, ge=0.0, le=100.0)
    description: str = ""


class JobStats(BaseModel):
    """Aggregate counters for a job posting."""

    model_config = ConfigDict(use_enum_values=False)

    candidate_count: int = 0
    interview_count: int = 0
    offer_count: int = 0
    hire_count: int = 0
    reject_count: int = 0


class Job(BaseModel):
    """A job opening posted by the organization."""

    model_config = ConfigDict(use_enum_values=False)

    id: str
    title: str
    department: str = ""
    location: str = ""
    type: JobType = JobType.FULL_TIME
    status: JobStatus = JobStatus.DRAFT
    description: str = ""
    requirements: list[str] = Field(default_factory=list)
    evaluation_criteria: list[EvaluationCriteria] = Field(default_factory=list)
    stats: JobStats = Field(default_factory=JobStats)
    created_at: str = Field(default_factory=_now_iso)
    updated_at: str = Field(default_factory=_now_iso)


class Member(BaseModel):
    """A team member with access to the organization interview section."""

    model_config = ConfigDict(use_enum_values=False)

    name: str
    email: str
    role: Role = Role.RECRUITER
    status: str = "active"  # active | invited | disabled


class Candidate(BaseModel):
    """A person applying for one or more jobs."""

    model_config = ConfigDict(use_enum_values=False)

    id: str
    name: str
    email: str = ""
    phone: str = ""
    stage: CandidateStage = CandidateStage.APPLIED
    job_id: str = ""
    job_title: str = ""
    cv_file_name: str = ""
    cv_summary: str = ""
    score: float | None = None
    match_percentage: float | None = None
    tags: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=_now_iso)
    updated_at: str = Field(default_factory=_now_iso)


class EvaluationDefaults(BaseModel):
    """Default scoring dimensions applied to every new job."""

    model_config = ConfigDict(use_enum_values=False)

    name: str
    weight: float = Field(default=1.0, ge=0.0, le=100.0)
    description: str = ""


class OrgSettings(BaseModel):
    """Organization-wide configuration for the interview section."""

    model_config = ConfigDict(use_enum_values=False)

    members: list[Member] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    evaluation_defaults: list[EvaluationDefaults] = Field(default_factory=list)


class InterviewSession(BaseModel):
    """A scheduled or completed interview for a candidate against a job."""

    model_config = ConfigDict(use_enum_values=False)

    id: str
    candidate_id: str
    job_id: str
    status: InterviewStatus = InterviewStatus.SCHEDULED
    token: str = ""
    created_at: str = Field(default_factory=_now_iso)
    scheduled_at: str | None = None
    started_at: str | None = None
    completed_at: str | None = None
    recording_path: str | None = None
    recorded_session_id: str | None = None


__all__ = [
    "JobType",
    "JobStatus",
    "CandidateStage",
    "InterviewStatus",
    "Role",
    "EvaluationCriteria",
    "JobStats",
    "Job",
    "Member",
    "EvaluationDefaults",
    "OrgSettings",
    "InterviewSession",
    "Candidate",
]