"""Mock AI CV compatibility scorer.

In a production deployment this would call an LLM / embedding model. Here we
implement a deterministic, keyword-overlap scorer so the screening pipeline is
fully functional without external API keys. The behaviour is stable across
requests which makes the feature easy to reason about and test.
"""

from __future__ import annotations

import re
from typing import Any

from org.applications_models import Application
from org.models import Job


_STOPWORDS = {
    "and", "or", "the", "a", "an", "in", "on", "at", "to", "for", "of", "with",
    "by", "from", "as", "is", "was", "were", "been", "be", "have", "has", "had",
    "do", "does", "did", "will", "would", "could", "should", "may", "might",
    "this", "that", "these", "those", "my", "your", "our", "their", "his", "her",
    "i", "you", "he", "she", "it", "we", "they", "me", "him", "us", "them",
    "but", "not", "so", "if", "then", "than", "when", "where", "why", "how",
    "also", "just", "more", "most", "very", "such", "only", "own", "same",
    "looking", " seeking", "role", "position", "candidate", "applicant",
}


def _tokenize(text: str) -> set[str]:
    words = re.findall(r"[A-Za-z][A-Za-z0-9+#.]{1,}", text.lower())
    return {w for w in words if len(w) > 2 and w not in _STOPWORDS}


def _extract_years_experience(text: str) -> int | None:
    """Best-effort extraction of years of experience from CV text."""
    patterns = [
        r"(\d+)\s*\+?\s*years?\s*(of\s*)?experience",
        r"(\d+)\s*\+?\s*years?\s*in\s",
        r"over\s*(\d+)\s*years?",
        r"more\s*than\s*(\d+)\s*years?",
    ]
    for pattern in patterns:
        match = re.search(pattern, text.lower())
        if match:
            try:
                return int(match.group(1))
            except (ValueError, IndexError):
                continue
    return None


def _score_against_requirements(cv_text: str, requirements: list[str]) -> tuple[float, list[str], list[str]]:
    """Return (coverage_ratio, matched_skills, missing_skills)."""
    cv_tokens = _tokenize(cv_text)
    if not cv_tokens or not requirements:
        return 0.0, [], []

    total_matched = 0
    total_required = 0
    matched_skills: list[str] = []
    missing_skills: list[str] = []

    for req in requirements:
        req_tokens = _tokenize(req)
        if not req_tokens:
            continue
        total_required += len(req_tokens)
        for token in req_tokens:
            if token in cv_tokens:
                total_matched += 1
                if token not in matched_skills:
                    matched_skills.append(token)
            else:
                if token not in missing_skills:
                    missing_skills.append(token)

    ratio = total_matched / total_required if total_required else 0.0
    return ratio, matched_skills, missing_skills


def _derive_screening_notes(score: float, skill_gaps: list[str], experience_years: int | None) -> str:
    if score >= 0.75:
        verdict = "Strong CV-to-job alignment."
    elif score >= 0.5:
        verdict = "Partial alignment — candidate meets core requirements but has gaps."
    else:
        verdict = "Weak alignment — significant skill gaps detected."

    notes = [verdict]
    if experience_years is not None:
        notes.append(f"Detected ~{experience_years} years of experience.")
    if skill_gaps:
        notes.append(f"Missing keywords: {', '.join(skill_gaps[:6])}.")
    return " ".join(notes)


def score_application(application: Application, job: Job) -> Application:
    """Score an application against a job using deterministic keyword overlap.

    Returns a new Application instance (with updated screening fields) — the
    caller is responsible for persisting it.
    """
    cv_text = application.cv_summary or ""
    if application.cover_letter:
        cv_text = f"{cv_text} {application.cover_letter}".strip()

    requirements = list(job.requirements or [])
    # Also consider evaluation criteria names as soft requirements
    criteria_names = [crit.name for crit in (job.evaluation_criteria or [])]
    all_requirements = requirements + criteria_names

    coverage, matched_skills, missing_skills = _score_against_requirements(cv_text, all_requirements)
    experience_years = _extract_years_experience(cv_text)

    # Weighted final score: coverage drives the base, experience provides a bonus
    base_score = coverage * 100
    experience_bonus = 0.0
    if experience_years is not None:
        # Up to 15 point bonus for 8+ years; linear below that
        experience_bonus = min(15.0, experience_years * 1.875)

    final_score = min(100.0, base_score + experience_bonus)
    match_percentage = round(final_score, 1)

    # Derive status from score
    if match_percentage >= 80:
        status = "shortlisted"
    elif match_percentage >= 50:
        status = "cv_screening"
    else:
        status = "rejected"

    screening_notes = _derive_screening_notes(coverage, missing_skills, experience_years)

    return application.model_copy(update={
        "compatibility_score": round(final_score, 1),
        "match_percentage": match_percentage,
        "screening_notes": screening_notes,
        "skill_matches": matched_skills[:12],
        "skill_gaps": missing_skills[:8],
        "experience_years": experience_years,
        "status": status,
    })


def screen_applications_for_job(job: Job, applications: list[Application]) -> list[Application]:
    """Score every application tied to a job in one pass."""
    return [score_application(app, job) for app in applications]


__all__ = ["score_application", "screen_applications_for_job"]