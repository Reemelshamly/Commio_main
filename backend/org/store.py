"""File-backed persistence for the organization interview section.

Data lives under ``.tips-cache/org/`` with one JSON file per entity type.
All writes are atomic via a temporary file + ``Path.replace()`` (mirrors
``_write_session`` in ``agents.recorded_interview``).
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from utils.paths import (
    org_cache_dir,
    org_jobs_path,
    org_candidates_path,
    org_settings_path,
    org_interviews_path,
    org_interview_session_dir,
    org_interview_session_path,
    org_candidate_cv_dir,
    org_candidate_cv_path,
)

from org.models import (
    Job,
    JobStatus,
    Candidate,
    CandidateStage,
    OrgSettings,
    InterviewSession,
    InterviewStatus,
    Member,
    Role,
    EvaluationCriteria,
    JobStats,
    EvaluationDefaults,
)

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_write(path: Path, data: dict[str, Any] | list[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        logger.warning("Could not parse %s, returning default", path)
        return default


class OrgStore:
    """Facade over the four JSON stores (jobs, candidates, settings, interviews)."""

    def __init__(self) -> None:
        self._jobs_cache: list[Job] | None = None
        self._candidates_cache: list[Candidate] | None = None
        self._settings_cache: OrgSettings | None = None
        self._interviews_cache: list[InterviewSession] | None = None

    def _load_jobs(self) -> list[Job]:
        if self._jobs_cache is None:
            raw = _read_json(org_jobs_path(), [])
            self._jobs_cache = [Job(**item) for item in raw]
        return self._jobs_cache

    def _save_jobs(self, jobs: list[Job]) -> None:
        _atomic_write(org_jobs_path(), [job.model_dump(mode="json") for job in jobs])
        self._jobs_cache = jobs

    def _load_candidates(self) -> list[Candidate]:
        if self._candidates_cache is None:
            raw = _read_json(org_candidates_path(), [])
            self._candidates_cache = [Candidate(**item) for item in raw]
        return self._candidates_cache

    def _save_candidates(self, candidates: list[Candidate]) -> None:
        _atomic_write(org_candidates_path(), [c.model_dump(mode="json") for c in candidates])
        self._candidates_cache = candidates

    def _load_settings(self) -> OrgSettings:
        if self._settings_cache is None:
            raw = _read_json(org_settings_path(), {})
            self._settings_cache = OrgSettings(**raw)
        return self._settings_cache

    def _save_settings(self, settings: OrgSettings) -> None:
        _atomic_write(org_settings_path(), settings.model_dump(mode="json"))
        self._settings_cache = settings

    def _load_interviews(self) -> list[InterviewSession]:
        if self._interviews_cache is None:
            raw = _read_json(org_interviews_path(), [])
            self._interviews_cache = [InterviewSession(**item) for item in raw]
        return self._interviews_cache

    def _save_interviews(self, interviews: list[InterviewSession]) -> None:
        _atomic_write(org_interviews_path(), [i.model_dump(mode="json") for i in interviews])
        self._interviews_cache = interviews

    def invalidate_cache(self) -> None:
        self._jobs_cache = None
        self._candidates_cache = None
        self._settings_cache = None
        self._interviews_cache = None


_store = OrgStore()


def create_job(
    *,
    title: str,
    department: str = "",
    location: str = "",
    type: str = "full_time",
    status: str = "draft",
    description: str = "",
    requirements: list[str] | None = None,
    evaluation_criteria: list[dict[str, Any]] | None = None,
) -> Job:
    jobs = _store._load_jobs()
    job = Job(
        id=str(uuid.uuid4()),
        title=title,
        department=department,
        location=location,
        type=type,
        status=status,
        description=description,
        requirements=requirements or [],
        evaluation_criteria=[EvaluationCriteria(**ec) for ec in (evaluation_criteria or [])],
        stats=JobStats(),
    )
    jobs.append(job)
    _store._save_jobs(jobs)
    return job


def get_job(job_id: str) -> Job | None:
    for job in _store._load_jobs():
        if job.id == job_id:
            return job
    return None


def list_jobs(status: str | None = None) -> list[Job]:
    jobs = _store._load_jobs()
    if status:
        return [j for j in jobs if j.status == status]
    return jobs


def update_job(job_id: str, **changes: Any) -> Job | None:
    jobs = _store._load_jobs()
    for i, job in enumerate(jobs):
        if job.id == job_id:
            data = job.model_dump()
            data.update(changes)
            data["updated_at"] = _now_iso()
            updated = Job(**data)
            jobs[i] = updated
            _store._save_jobs(jobs)
            return updated
    return None


def delete_job(job_id: str) -> bool:
    jobs = _store._load_jobs()
    for i, job in enumerate(jobs):
        if job.id == job_id:
            jobs.pop(i)
            _store._save_jobs(jobs)
            return True
    return False


def create_candidate(
    *,
    name: str,
    email: str = "",
    phone: str = "",
    stage: str = "applied",
    job_id: str = "",
    job_title: str = "",
    cv_file_name: str = "",
    cv_summary: str = "",
    score: float | None = None,
    match_percentage: float | None = None,
    tags: list[str] | None = None,
) -> Candidate:
    candidates = _store._load_candidates()
    candidate = Candidate(
        id=str(uuid.uuid4()),
        name=name,
        email=email,
        phone=phone,
        stage=stage,
        job_id=job_id,
        job_title=job_title,
        cv_file_name=cv_file_name,
        cv_summary=cv_summary,
        score=score,
        match_percentage=match_percentage,
        tags=tags or [],
    )
    candidates.append(candidate)
    _store._save_candidates(candidates)
    return candidate


def get_candidate(candidate_id: str) -> Candidate | None:
    for candidate in _store._load_candidates():
        if candidate.id == candidate_id:
            return candidate
    return None


def list_candidates(job_id: str | None = None, stage: str | None = None) -> list[Candidate]:
    candidates = _store._load_candidates()
    if job_id:
        candidates = [c for c in candidates if c.job_id == job_id]
    if stage:
        candidates = [c for c in candidates if c.stage == stage]
    return candidates


def update_candidate_stage(candidate_id: str, stage: str) -> Candidate | None:
    candidates = _store._load_candidates()
    for i, candidate in enumerate(candidates):
        if candidate.id == candidate_id:
            data = candidate.model_dump()
            data["stage"] = stage
            data["updated_at"] = _now_iso()
            updated = Candidate(**data)
            candidates[i] = updated
            _store._save_candidates(candidates)
            return updated
    return None


def update_candidate_score(
    candidate_id: str,
    score: float,
    match_percentage: float,
    cv_summary: str = "",
) -> Candidate | None:
    candidates = _store._load_candidates()
    for i, candidate in enumerate(candidates):
        if candidate.id == candidate_id:
            data = candidate.model_dump()
            data["score"] = score
            data["match_percentage"] = match_percentage
            if cv_summary:
                data["cv_summary"] = cv_summary
            data["updated_at"] = _now_iso()
            updated = Candidate(**data)
            candidates[i] = updated
            _store._save_candidates(candidates)
            return updated
    return None


def delete_candidate(candidate_id: str) -> bool:
    candidates = _store._load_candidates()
    for i, candidate in enumerate(candidates):
        if candidate.id == candidate_id:
            candidates.pop(i)
            _store._save_candidates(candidates)
            return True
    return False


def get_settings() -> OrgSettings:
    return _store._load_settings()


def update_settings(**changes: Any) -> OrgSettings:
    settings = _store._load_settings()
    data = settings.model_dump()
    data.update(changes)
    updated = OrgSettings(**data)
    _store._save_settings(updated)
    return updated


def add_member(
    *,
    name: str,
    email: str,
    role: str = "recruiter",
    status: str = "active",
) -> Member:
    settings = _store._load_settings()
    member = Member(name=name, email=email, role=role, status=status)
    settings.members.append(member)
    _store._save_settings(settings)
    return member


def remove_member(email: str) -> bool:
    settings = _store._load_settings()
    for i, member in enumerate(settings.members):
        if member.email == email:
            settings.members.pop(i)
            _store._save_settings(settings)
            return True
    return False


def set_roles(roles: list[str]) -> OrgSettings:
    settings = _store._load_settings()
    settings.roles = roles
    _store._save_settings(settings)
    return settings


def set_evaluation_defaults(defaults: list[dict[str, Any]]) -> OrgSettings:
    settings = _store._load_settings()
    settings.evaluation_defaults = [EvaluationDefaults(**d) for d in defaults]
    _store._save_settings(settings)
    return settings


def create_interview_session(
    *,
    candidate_id: str,
    job_id: str,
    status: str = "scheduled",
    token: str = "",
    recording_path: str | None = None,
) -> InterviewSession:
    interviews = _store._load_interviews()
    session = InterviewSession(
        id=str(uuid.uuid4()),
        candidate_id=candidate_id,
        job_id=job_id,
        status=status,
        token=token,
        recording_path=recording_path,
    )
    interviews.append(session)
    _store._save_interviews(interviews)

    org_interview_session_dir(session.id).mkdir(parents=True, exist_ok=True)
    _atomic_write(
        org_interview_session_path(session.id),
        session.model_dump(mode="json"),
    )
    return session


def get_interview_session(interview_id: str) -> InterviewSession | None:
    for session in _store._load_interviews():
        if session.id == interview_id:
            return session
    return None


def list_interview_sessions(
    candidate_id: str | None = None,
    job_id: str | None = None,
    status: str | None = None,
) -> list[InterviewSession]:
    interviews = _store._load_interviews()
    if candidate_id:
        interviews = [i for i in interviews if i.candidate_id == candidate_id]
    if job_id:
        interviews = [i for i in interviews if i.job_id == job_id]
    if status:
        interviews = [i for i in interviews if i.status == status]
    return interviews


def update_interview_session(interview_id: str, **changes: Any) -> InterviewSession | None:
    interviews = _store._load_interviews()
    for i, session in enumerate(interviews):
        if session.id == interview_id:
            data = session.model_dump()
            data.update(changes)
            updated = InterviewSession(**data)
            interviews[i] = updated
            _store._save_interviews(interviews)
            _atomic_write(
                org_interview_session_path(interview_id),
                updated.model_dump(mode="json"),
            )
            return updated
    return None


def delete_interview_session(interview_id: str) -> bool:
    interviews = _store._load_interviews()
    for i, session in enumerate(interviews):
        if session.id == interview_id:
            interviews.pop(i)
            _store._save_interviews(interviews)
            return True
    return False


def save_candidate_cv(candidate_id: str, cv_filename: str, content: bytes) -> Path:
    cv_dir = org_candidate_cv_dir(candidate_id)
    cv_dir.mkdir(parents=True, exist_ok=True)
    cv_path = cv_dir / Path(cv_filename).name
    cv_path.write_bytes(content)
    return cv_path


def get_candidate_cv_path(candidate_id: str, cv_filename: str) -> Path:
    return org_candidate_cv_path(candidate_id, cv_filename)