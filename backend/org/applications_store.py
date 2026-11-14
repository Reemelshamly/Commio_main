"""File-backed persistence for candidate Applications (separate from legacy candidates)."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from utils.paths import org_cache_dir

from org.applications_models import Application, ApplicationStatus

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_write(path: Path, data: Any) -> None:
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


def applications_path() -> Path:
    return org_cache_dir() / "applications.json"


class ApplicationStore:
    """In-memory cached facade over the applications JSON store."""

    def __init__(self) -> None:
        self._cache: list[Application] | None = None

    def _load(self) -> list[Application]:
        if self._cache is None:
            raw = _read_json(applications_path(), [])
            self._cache = [Application(**item) for item in raw]
        return self._cache

    def _save(self, applications: list[Application]) -> None:
        _atomic_write(
            applications_path(),
            [app.model_dump(mode="json") for app in applications],
        )
        self._cache = applications

    def invalidate(self) -> None:
        self._cache = None


_store = ApplicationStore()


def list_applications(job_id: str | None = None, status: str | None = None) -> list[Application]:
    apps = _store._load()
    if job_id:
        apps = [a for a in apps if a.job_id == job_id]
    if status:
        apps = [a for a in apps if a.status == status]
    return apps


def get_application(application_id: str) -> Application | None:
    for app in _store._load():
        if app.id == application_id:
            return app
    return None


def get_application_by_email_and_job(email: str, job_id: str) -> Application | None:
    email_norm = email.strip().lower()
    for app in _store._load():
        if app.email.strip().lower() == email_norm and app.job_id == job_id:
            return app
    return None


def create_application(
    *,
    job_id: str,
    candidate_name: str,
    email: str,
    phone: str = "",
    cv_file_name: str = "",
    cv_summary: str = "",
    cover_letter: str = "",
    compatibility_score: float | None = None,
    match_percentage: float | None = None,
    screening_notes: str = "",
    skill_matches: list[str] | None = None,
    skill_gaps: list[str] | None = None,
    experience_years: int | None = None,
    status: str = "applied",
) -> Application:
    apps = _store._load()
    application = Application(
        id=str(uuid.uuid4()),
        job_id=job_id,
        candidate_name=candidate_name,
        email=email,
        phone=phone,
        cv_file_name=cv_file_name,
        cv_summary=cv_summary,
        cover_letter=cover_letter,
        status=status,
        compatibility_score=compatibility_score,
        match_percentage=match_percentage,
        screening_notes=screening_notes,
        skill_matches=skill_matches or [],
        skill_gaps=skill_gaps or [],
        experience_years=experience_years,
    )
    apps.append(application)
    _store._save(apps)
    return application


def update_application(application_id: str, **changes: Any) -> Application | None:
    apps = _store._load()
    for i, app in enumerate(apps):
        if app.id == application_id:
            data = app.model_dump()
            data.update(changes)
            data["updated_at"] = _now_iso()
            updated = Application(**data)
            apps[i] = updated
            _store._save(apps)
            return updated
    return None


def delete_application(application_id: str) -> bool:
    apps = _store._load()
    for i, app in enumerate(apps):
        if app.id == application_id:
            apps.pop(i)
            _store._save(apps)
            return True
    return False


__all__ = [
    "ApplicationStore",
    "list_applications",
    "get_application",
    "get_application_by_email_and_job",
    "create_application",
    "update_application",
    "delete_application",
]