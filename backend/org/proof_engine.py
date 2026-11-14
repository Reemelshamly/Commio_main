"""Layer ③: Proof Engine - Challenge Workflow.

Generates targeted challenge questions for UNKNOWN/PARTIAL evidence items
and processes candidate responses to flip evidence status.
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from utils.paths import session_tips_output_dir
from org.xray_engine import XRayEvidenceItem, XRayReport, generate_xray_report, _read_json


@dataclass
class Challenge:
    """A targeted challenge question for an evidence gap."""

    id: str
    evidence_id: str
    requirement_text: str
    requirement_category: str
    gap_type: str  # UNKNOWN | PARTIAL
    question: str
    expected_keywords: list[str]
    context: str  # What was missing from the candidate's answer
    status: str = "pending"  # pending | sent | responded
    candidate_response: str | None = None
    response_timestamp: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@dataclass
class ChallengeResult:
    """Result of submitting a challenge response."""

    challenge_id: str
    evidence_id: str
    previous_status: str
    new_status: str
    confidence_delta: float
    matched_keywords: list[str]
    decision_confidence_score: float  # Updated overall confidence


PROOF_ENGINE_PROMPT = """You are Commio's Proof Engine, an expert interview follow-up generator.

Given a job requirement and what the candidate has NOT adequately demonstrated, generate ONE targeted challenge question that will elicit specific, verifiable evidence.

Requirement: {requirement_text}
Category: {requirement_category}
Current Status: {gap_type} - {context}
Missing Keywords: {missing_keywords}
Matched Keywords: {matched_keywords}

Generate a challenge question that:
1. Is specific and concrete (not vague)
2. Asks for a specific example, metric, or detail
3. Uses the STAR framework for behavioral/experience requirements
4. Asks for technical depth for technical requirements
5. Can be answered in 60-90 seconds
6. Does NOT repeat what was already asked

Return ONLY the challenge question as plain text. No markdown, no extra commentary."""


def _get_groq_client():
    """Get Groq client for LLM calls."""
    try:
        from openai import OpenAI
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            return None
        return OpenAI(
            api_key=api_key,
            base_url="https://api.groq.com/openai/v1",
        )
    except Exception:
        return None


def _generate_challenge_question(
    requirement_text: str,
    requirement_category: str,
    gap_type: str,
    context: str,
    missing_keywords: list[str],
    matched_keywords: list[str],
) -> str:
    """Generate a challenge question using Groq LLM."""
    client = _get_groq_client()
    if not client:
        return _fallback_challenge_question(requirement_text, requirement_category, gap_type, missing_keywords)

    prompt = PROOF_ENGINE_PROMPT.format(
        requirement_text=requirement_text,
        requirement_category=requirement_category,
        gap_type=gap_type,
        context=context,
        missing_keywords=", ".join(missing_keywords) if missing_keywords else "none",
        matched_keywords=", ".join(matched_keywords) if matched_keywords else "none",
    )

    try:
        model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
        response = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=200,
            temperature=0.7,
        )
        question = response.choices[0].message.content.strip()
        if question.startswith("```"):
            question = question.split("```")[1]
            if question.startswith("text"):
                question = question[4:]
        return question.strip()
    except Exception:
        return _fallback_challenge_question(requirement_text, requirement_category, gap_type, missing_keywords)


def _fallback_challenge_question(
    requirement_text: str,
    requirement_category: str,
    gap_type: str,
    missing_keywords: list[str],
) -> str:
    """Fallback challenge question when LLM is unavailable."""
    templates = {
        "technical": [
            f"Can you walk me through a specific project where you used {{keywords}}? What was the scale, and what challenges did you solve?",
            f"Describe a time you had to optimize or debug a system involving {{keywords}}. What metrics did you improve?",
        ],
        "experience": [
            f"Tell me about a specific situation where you {{requirement}}. What was your role, what actions did you take, and what was the measurable result?",
            f"Give me a concrete example of when you demonstrated {{requirement}}. What was the outcome?",
        ],
        "education": [
            f"What specific coursework or research during your {{requirement}} is most relevant to this role?",
            f"Describe a project from your {{requirement}} where you applied theory to a real problem.",
        ],
        "behavioral": [
            f"Describe a situation where you had to demonstrate strong {{requirement}}. What did you do and what was the outcome?",
        ],
        "soft_skill": [
            f"Tell me about a time you had to {{requirement}} with a difficult stakeholder or team member. How did you handle it?",
        ],
    }

    cat_templates = templates.get(requirement_category, templates["experience"])
    import random
    template = random.choice(cat_templates)

    keywords_str = ", ".join(missing_keywords[:3]) if missing_keywords else requirement_text.lower()
    return template.format(keywords=keywords_str, requirement=requirement_text.lower())


def _get_proof_engine_path(session_id: str) -> Path:
    """Get path to proof engine state file."""
    return session_tips_output_dir(session_id) / "proof_engine.json"


def _load_proof_engine(session_id: str) -> dict[str, Any]:
    """Load proof engine state."""
    path = _get_proof_engine_path(session_id)
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"challenges": [], "decision_confidence_score": 0.5}


def _save_proof_engine(session_id: str, state: dict[str, Any]) -> None:
    """Save proof engine state atomically."""
    path = _get_proof_engine_path(session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def generate_challenges(session_id: str, job_id: str, xray_report: XRayReport | None = None) -> list[Challenge]:
    """Generate challenges for all UNKNOWN/PARTIAL evidence items."""
    from org import get_job
    job = get_job(job_id)
    if not job:
        raise ValueError(f"Job {job_id} not found")

    if xray_report is None:
        cv_path = session_tips_output_dir(session_id).parent / "cv_raw.txt"
        cv_text = cv_path.read_text(encoding="utf-8") if cv_path.exists() else None
        xray_report = generate_xray_report(session_id, job, cv_text)

    state = _load_proof_engine(session_id)
    challenges: list[Challenge] = []

    for item in xray_report.items:
        if item.status in ("UNKNOWN", "PARTIAL"):
            gap_type = item.status
            missing = item.missing_keywords if item.missing_keywords else ["specific details", "concrete examples"]
            matched = item.matched_keywords

            context = item.details or f"No {gap_type.lower()} evidence found in interview"

            question = _generate_challenge_question(
                requirement_text=item.requirement_text,
                requirement_category=item.requirement_category,
                gap_type=gap_type,
                context=context,
                missing_keywords=missing,
                matched_keywords=matched,
            )

            challenge = Challenge(
                id=str(uuid.uuid4()),
                evidence_id=item.requirement_id,
                requirement_text=item.requirement_text,
                requirement_category=item.requirement_category,
                gap_type=gap_type,
                question=question,
                expected_keywords=missing,
                context=context,
                status="pending",
            )
            challenges.append(challenge)
            state["challenges"].append({
                "id": challenge.id,
                "evidence_id": challenge.evidence_id,
                "requirement_text": challenge.requirement_text,
                "requirement_category": challenge.requirement_category,
                "gap_type": challenge.gap_type,
                "question": challenge.question,
                "expected_keywords": challenge.expected_keywords,
                "context": challenge.context,
                "status": challenge.status,
                "candidate_response": challenge.candidate_response,
                "response_timestamp": challenge.response_timestamp,
                "created_at": challenge.created_at,
            })

    _save_proof_engine(session_id, state)
    return challenges


def get_challenges(session_id: str) -> list[Challenge]:
    """Get all challenges for a session."""
    state = _load_proof_engine(session_id)
    challenges = []
    for c in state.get("challenges", []):
        challenge = Challenge(**c)
        challenges.append(challenge)
    return challenges


def submit_challenge_response(
    session_id: str,
    challenge_id: str,
    response: str,
    job_id: str,
    cv_text: str | None = None,
) -> ChallengeResult:
    """Process a candidate's response to a challenge and re-evaluate evidence."""
    state = _load_proof_engine(session_id)

    challenge_data = None
    challenge_idx = -1
    for i, c in enumerate(state.get("challenges", [])):
        if c["id"] == challenge_id:
            challenge_data = c
            challenge_idx = i
            break

    if not challenge_data:
        raise ValueError(f"Challenge {challenge_id} not found")

    if challenge_data["status"] == "responded":
        raise ValueError("Challenge already responded to")

    challenge_data["status"] = "responded"
    challenge_data["candidate_response"] = response
    challenge_data["response_timestamp"] = datetime.now(timezone.utc).isoformat()

    from org import get_job
    job = get_job(job_id)
    if not job:
        raise ValueError(f"Job {job_id} not found")

    output_dir = session_tips_output_dir(session_id)
    transcript_path = output_dir / "transcript.json"
    transcript_data = _read_json(transcript_path)
    transcript_text = ""
    if transcript_data:
        if isinstance(transcript_data, dict) and "segments" in transcript_data:
            transcript_text = " ".join(seg.get("text", "") for seg in transcript_data.get("segments", []))
        elif isinstance(transcript_data, list):
            transcript_text = " ".join(seg.get("text", "") for seg in transcript_data if isinstance(seg, dict))

    transcript_text += " " + response

    from org.xray_engine import _extract_transcript_keywords
    response_keywords = _extract_transcript_keywords(response)
    expected_keywords = set(challenge_data.get("expected_keywords", []))

    matched_new = response_keywords & expected_keywords
    missing_remaining = expected_keywords - response_keywords

    previous_status = challenge_data["gap_type"]
    coverage = len(matched_new) / len(expected_keywords) if expected_keywords else 0

    if coverage >= 0.7:
        new_status = "PROVEN"
    elif coverage >= 0.3:
        new_status = "PARTIAL"
    else:
        new_status = "UNKNOWN"

    confidence_delta = 0.0
    if new_status == "PROVEN" and previous_status in ("UNKNOWN", "PARTIAL"):
        confidence_delta = 0.3
    elif new_status == "PARTIAL" and previous_status == "UNKNOWN":
        confidence_delta = 0.15

    xray_report = generate_xray_report(session_id, job, cv_text)
    proven_count = sum(1 for item in xray_report.items if item.status == "PROVEN")
    partial_count = sum(1 for item in xray_report.items if item.status == "PARTIAL")
    total = len(xray_report.items)
    decision_confidence = (proven_count + partial_count * 0.5) / total if total > 0 else 0.5

    state["decision_confidence_score"] = round(decision_confidence, 2)
    _save_proof_engine(session_id, state)

    return ChallengeResult(
        challenge_id=challenge_id,
        evidence_id=challenge_data["evidence_id"],
        previous_status=previous_status,
        new_status=new_status,
        confidence_delta=confidence_delta,
        matched_keywords=list(matched_new),
        decision_confidence_score=decision_confidence,
    )


def get_decision_confidence(session_id: str) -> float:
    """Get current decision confidence score."""
    state = _load_proof_engine(session_id)
    return state.get("decision_confidence_score", 0.5)