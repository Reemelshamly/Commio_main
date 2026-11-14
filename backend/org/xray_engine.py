"""Layer ②: X-Ray Evidence Engine.

For each job requirement, produces an XRayEvidenceItem with status:
PROVEN | PARTIAL | UNKNOWN | CONTRADICTORY
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from utils.paths import session_tips_output_dir, session_dir
from org.models import Job


@dataclass
class XRayEvidenceItem:
    """Evidence assessment for a single job requirement."""

    requirement_id: str
    requirement_text: str
    requirement_category: str  # technical | behavioral | soft_skill | education | experience
    status: str  # PROVEN | PARTIAL | UNKNOWN | CONTRADICTORY
    confidence: float  # 0.0 - 1.0
    evidence_sources: list[str]  # e.g., ["cv", "transcript", "relevance_scores", "behavior_metrics", "speech_metrics"]
    matched_keywords: list[str] = field(default_factory=list)
    missing_keywords: list[str] = field(default_factory=list)
    contradiction_details: str | None = None
    details: str = ""


@dataclass
class XRayReport:
    """Complete X-Ray evidence matrix for a session."""

    session_id: str
    job_id: str
    items: list[XRayEvidenceItem]
    summary: dict[str, int]  # counts per status

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "job_id": self.job_id,
            "items": [
                {
                    "requirement_id": item.requirement_id,
                    "requirement_text": item.requirement_text,
                    "requirement_category": item.requirement_category,
                    "status": item.status,
                    "confidence": item.confidence,
                    "evidence_sources": item.evidence_sources,
                    "matched_keywords": item.matched_keywords,
                    "missing_keywords": item.missing_keywords,
                    "contradiction_details": item.contradiction_details,
                    "details": item.details,
                }
                for item in self.items
            ],
            "summary": self.summary,
        }


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return records
    for line in content.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return records


def _extract_cv_keywords(cv_text: str) -> set[str]:
    """Extract meaningful keywords from CV text."""
    if not cv_text:
        return set()
    words = re.findall(r"[A-Za-z][A-Za-z0-9+#.-]{2,}", cv_text)
    stopwords = {
        "and", "or", "the", "a", "an", "in", "on", "at", "to", "for", "of", "with",
        "by", "from", "as", "is", "was", "were", "been", "be", "have", "has", "had",
        "do", "does", "did", "will", "would", "could", "should", "may", "might",
        "this", "that", "these", "those", "my", "your", "our", "their", "his", "her",
        "i", "you", "he", "she", "it", "we", "they", "me", "him", "us", "them",
        "but", "not", "so", "if", "then", "than", "when", "where", "why", "how",
        "also", "just", "more", "most", "very", "such", "only", "own", "same",
    }
    return {w.lower() for w in words if len(w) > 2 and w.lower() not in stopwords}


def _extract_transcript_keywords(transcript_text: str) -> set[str]:
    """Extract meaningful keywords from interview transcript."""
    if not transcript_text:
        return set()
    words = re.findall(r"[A-Za-z][A-Za-z0-9+#.-]{2,}", transcript_text)
    stopwords = {
        "and", "or", "the", "a", "an", "in", "on", "at", "to", "for", "of", "with",
        "by", "from", "as", "is", "was", "were", "been", "be", "have", "has", "had",
        "do", "does", "did", "will", "would", "could", "should", "may", "might",
        "this", "that", "these", "those", "my", "your", "our", "their", "his", "her",
        "i", "you", "he", "she", "it", "we", "they", "me", "him", "us", "them",
        "but", "not", "so", "if", "then", "than", "when", "where", "why", "how",
        "also", "just", "more", "most", "very", "such", "only", "own", "same",
        "think", "know", "like", "really", "actually", "basically", "probably",
        "maybe", "sure", "yeah", "yes", "no", "okay", "well", "um", "uh", "hm",
    }
    return {w.lower() for w in words if len(w) > 2 and w.lower() not in stopwords}


def _classify_requirement(req: str) -> str:
    """Classify a requirement into category."""
    req_lower = req.lower()
    if any(kw in req_lower for kw in ["degree", "bachelor", "master", "phd", "education", "university", "certification", "certificate"]):
        return "education"
    if any(kw in req_lower for kw in ["experience", "years", "worked", "built", "developed", "led", "managed", "project", "role", "position"]):
        return "experience"
    if any(kw in req_lower for kw in ["python", "java", "c++", "javascript", "typescript", "go", "rust", "sql", "nosql", "aws", "gcp", "azure", "docker", "kubernetes", "pytorch", "tensorflow", "react", "node", "api", "database", "ml", "ai", "machine learning", "deep learning", "nlp", "computer vision", "algorithm", "data structure", "system design", "architecture", "scalability", "performance"]):
        return "technical"
    if any(kw in req_lower for kw in ["communication", "teamwork", "collaboration", "leadership", "mentor", "presentation", "stakeholder", "cross-functional", "agile", "scrum"]):
        return "soft_skill"
    return "behavioral"


def _check_cv_coverage(session_id: str, requirement: str, cv_keywords: set[str]) -> tuple[str, list[str], list[str], float]:
    """Check if requirement is covered in CV."""
    output_dir = session_tips_output_dir(session_id)
    cv_coverage_path = output_dir / "cv_coverage.json"
    cv_coverage = _read_json(cv_coverage_path)

    req_keywords = _extract_cv_keywords(requirement)
    matched = req_keywords & cv_keywords
    missing = req_keywords - cv_keywords

    if cv_coverage and cv_coverage.get("available"):
        for item in cv_coverage.get("items", []):
            if item.get("covered") and any(kw in item.get("label", "").lower() for kw in req_keywords):
                matched.update(_extract_cv_keywords(item.get("label", "")))

    if not req_keywords:
        return "UNKNOWN", [], [], 0.0

    coverage_ratio = len(matched) / len(req_keywords) if req_keywords else 0.0
    if coverage_ratio >= 0.7:
        status = "PROVEN"
    elif coverage_ratio >= 0.3:
        status = "PARTIAL"
    else:
        status = "UNKNOWN"

    return status, list(matched), list(missing), coverage_ratio


def _check_transcript_coverage(session_id: str, requirement: str, transcript_keywords: set[str]) -> tuple[str, list[str], list[str], float]:
    """Check if requirement is covered in interview transcript."""
    output_dir = session_tips_output_dir(session_id)

    req_keywords = _extract_transcript_keywords(requirement)
    matched = req_keywords & transcript_keywords
    missing = req_keywords - transcript_keywords

    qa_pairs_path = output_dir / "qa_pairs.json"
    qa_pairs = _read_json(qa_pairs_path)
    if qa_pairs:
        for pair in qa_pairs.get("qa_pairs", []):
            answer_text = str(pair.get("answer", {}).get("text", ""))
            answer_keywords = _extract_transcript_keywords(answer_text)
            matched.update(req_keywords & answer_keywords)

    relevance_path = output_dir / "relevance_scores.json"
    relevance = _read_jsonl(relevance_path)
    if relevance:
        for record in relevance:
            if isinstance(record, dict):
                justification = record.get("justification", "") or str(record.get("relevance_score", ""))
                just_keywords = _extract_transcript_keywords(justification)
                matched.update(req_keywords & just_keywords)

    if not req_keywords:
        return "UNKNOWN", [], [], 0.0

    coverage_ratio = len(matched) / len(req_keywords) if req_keywords else 0.0
    if coverage_ratio >= 0.6:
        status = "PROVEN"
    elif coverage_ratio >= 0.25:
        status = "PARTIAL"
    else:
        status = "UNKNOWN"

    return status, list(matched), list(missing), coverage_ratio


def _check_behavioral_coverage(session_id: str, requirement: str) -> tuple[str, list[str], float]:
    """Check behavioral requirements against behavior metrics."""
    output_dir = session_tips_output_dir(session_id)
    behavior_path = output_dir / "candidate_behavior_metrics.json"
    behavior = _read_json(behavior_path)

    if not behavior or not behavior.get("available"):
        return "UNKNOWN", [], 0.0

    req_lower = requirement.lower()
    matched = []
    confidence = 0.0

    video_metrics = behavior.get("video_metrics", {})
    audio_metrics = behavior.get("audio_metrics", {})

    if any(kw in req_lower for kw in ["eye contact", "gaze", "presence"]):
        gaze = video_metrics.get("mean_gaze_stability")
        if gaze is not None:
            if gaze > 0.8:
                status = "PROVEN"
                confidence = 0.8
            elif gaze > 0.5:
                status = "PARTIAL"
                confidence = 0.5
            else:
                status = "CONTRADICTORY"
                confidence = 0.3
            matched.append("gaze_stability")
            return status, matched, confidence

    if any(kw in req_lower for kw in ["posture", "body language", "head motion"]):
        head_motion = video_metrics.get("mean_head_motion")
        face_presence = video_metrics.get("mean_face_presence_ratio")
        if head_motion is not None and face_presence is not None:
            if face_presence > 0.8 and head_motion < 1.5:
                status = "PROVEN"
                confidence = 0.75
            elif face_presence > 0.5:
                status = "PARTIAL"
                confidence = 0.5
            else:
                status = "CONTRADICTORY"
                confidence = 0.3
            matched.extend(["face_presence", "head_motion"])
            return status, matched, confidence

    if any(kw in req_lower for kw in ["communication", "speech", "articulation", "clarity"]):
        speech_rate = audio_metrics.get("mean_speech_rate")
        pitch = audio_metrics.get("mean_pitch")
        if speech_rate is not None:
            if 90 <= speech_rate <= 175:
                status = "PROVEN"
                confidence = 0.8
            elif 60 <= speech_rate <= 200:
                status = "PARTIAL"
                confidence = 0.5
            else:
                status = "CONTRADICTORY"
                confidence = 0.3
            matched.append("speech_rate")
            return status, matched, confidence

    return "UNKNOWN", [], 0.0


def _check_speech_delivery(session_id: str, requirement: str) -> tuple[str, list[str], float]:
    """Check speech delivery requirements."""
    output_dir = session_tips_output_dir(session_id)
    speech_path = output_dir / "speech_metrics.json"
    speech = _read_json(speech_path)

    if not speech:
        return "UNKNOWN", [], 0.0

    req_lower = requirement.lower()
    matched = []

    basic = speech.get("basic", {})
    fillers = speech.get("fillers", {})
    pauses = speech.get("pauses", {})
    pacing = speech.get("pacing_windows", [])

    if any(kw in req_lower for kw in ["filler", "fluency", "smooth"]):
        filler_count = fillers.get("filler_count", 0)
        if filler_count <= 2:
            status = "PROVEN"
            confidence = 0.8
        elif filler_count <= 5:
            status = "PARTIAL"
            confidence = 0.5
        else:
            status = "CONTRADICTORY"
            confidence = 0.3
        matched.append("filler_count")
        return status, matched, confidence

    if any(kw in req_lower for kw in ["pace", "speed", "rate", "wpm"]):
        wpm = basic.get("words_per_minute", 0)
        if 90 <= wpm <= 175:
            status = "PROVEN"
            confidence = 0.8
        elif 60 <= wpm <= 200:
            status = "PARTIAL"
            confidence = 0.5
        else:
            status = "CONTRADICTORY"
            confidence = 0.3
        matched.append("words_per_minute")
        return status, matched, confidence

    if any(kw in req_lower for kw in ["pause", "silence", "hesitation"]):
        pause_count = pauses.get("pause_count", 0)
        longest_pause = pauses.get("longest_pause_seconds", 0)
        if pause_count <= 2 and longest_pause <= 3:
            status = "PROVEN"
            confidence = 0.75
        elif pause_count <= 5:
            status = "PARTIAL"
            confidence = 0.5
        else:
            status = "CONTRADICTORY"
            confidence = 0.3
        matched.extend(["pause_count", "longest_pause"])
        return status, matched, confidence

    return "UNKNOWN", [], 0.0


def _check_contradiction(cv_text: str, transcript_text: str, requirement: str) -> tuple[bool, str | None]:
    """Check if transcript contradicts CV claim for this requirement."""
    if not cv_text or not transcript_text:
        return False, None

    req_keywords = _extract_cv_keywords(requirement)
    cv_claims = set()
    for keyword in req_keywords:
        if keyword in cv_text.lower():
            idx = cv_text.lower().find(keyword)
            context = cv_text[max(0, idx-100):idx+200]
            cv_claims.add(context)

    for claim in cv_claims:
        claim_keywords = _extract_cv_keywords(claim)
        transcript_keywords = _extract_transcript_keywords(transcript_text)
        overlap = claim_keywords & transcript_keywords
        if len(overlap) < len(claim_keywords) * 0.3 and len(claim_keywords) > 2:
            negations = {"not", "never", "no", "didn't", "don't", "doesn't", "didn't", "haven't", "hasn't", "can't", "cannot", "unable", "without", "lack"}
            transcript_words = transcript_text.lower().split()
            for neg in negations:
                if neg in transcript_words and any(kw in transcript_words for kw in claim_keywords):
                    return True, f"Transcript contains negation of CV claim: '{claim[:100]}...'"

    return False, None


def generate_xray_report(session_id: str, job: Job, cv_text: str | None = None) -> XRayReport:
    """Generate the complete X-Ray evidence matrix for a session against a job."""
    output_dir = session_tips_output_dir(session_id)

    transcript_path = output_dir / "transcript.json"
    transcript_data = _read_json(transcript_path)
    transcript_text = ""
    if transcript_data:
        if isinstance(transcript_data, dict) and "segments" in transcript_data:
            transcript_text = " ".join(seg.get("text", "") for seg in transcript_data.get("segments", []))
        elif isinstance(transcript_data, list):
            transcript_text = " ".join(seg.get("text", "") for seg in transcript_data if isinstance(seg, dict))

    cv_keywords = _extract_cv_keywords(cv_text or "")
    transcript_keywords = _extract_transcript_keywords(transcript_text)

    requirements = job.requirements or []
    if job.evaluation_criteria:
        for ec in job.evaluation_criteria:
            if ec.name not in requirements:
                requirements.append(ec.name)

    items: list[XRayEvidenceItem] = []
    for i, req in enumerate(requirements):
        req_id = f"req-{i+1}"
        category = _classify_requirement(req)

        evidence_sources = []
        all_matched = []
        all_missing = []
        max_confidence = 0.0
        status = "UNKNOWN"
        details_parts = []
        contradiction_details = None

        has_contradiction, contradiction_details = _check_contradiction(cv_text or "", transcript_text, req)
        if has_contradiction:
            status = "CONTRADICTORY"
            confidence = 0.8
        else:
            if category in ("technical", "experience", "education"):
                cv_status, cv_matched, cv_missing, cv_conf = _check_cv_coverage(session_id, req, cv_keywords)
                tx_status, tx_matched, tx_missing, tx_conf = _check_transcript_coverage(session_id, req, transcript_keywords)

                evidence_sources.extend(["cv", "transcript", "relevance_scores"])
                all_matched.extend(cv_matched + tx_matched)
                all_missing.extend(cv_missing + tx_missing)

                if cv_status == "PROVEN" or tx_status == "PROVEN":
                    status = "PROVEN"
                    confidence = max(cv_conf, tx_conf)
                elif cv_status == "PARTIAL" or tx_status == "PARTIAL":
                    status = "PARTIAL"
                    confidence = max(cv_conf, tx_conf) * 0.7
                elif cv_status == "CONTRADICTORY" or tx_status == "CONTRADICTORY":
                    status = "CONTRADICTORY"
                    confidence = max(cv_conf, tx_conf)
                else:
                    status = "UNKNOWN"
                    confidence = 0.1

                if cv_status != "UNKNOWN":
                    details_parts.append(f"CV: {cv_status} ({cv_conf:.0%})")
                if tx_status != "UNKNOWN":
                    details_parts.append(f"Transcript: {tx_status} ({tx_conf:.0%})")

            elif category == "behavioral":
                beh_status, beh_matched, beh_conf = _check_behavioral_coverage(session_id, req)
                evidence_sources.append("behavior_metrics")
                all_matched.extend(beh_matched)
                status = beh_status
                confidence = beh_conf
                if beh_status != "UNKNOWN":
                    details_parts.append(f"Behavior: {beh_status} ({beh_conf:.0%})")

            elif category == "soft_skill":
                sp_status, sp_matched, sp_conf = _check_speech_delivery(session_id, req)
                evidence_sources.append("speech_metrics")
                all_matched.extend(sp_matched)
                status = sp_status
                confidence = sp_conf
                if sp_status != "UNKNOWN":
                    details_parts.append(f"Speech: {sp_status} ({sp_conf:.0%})")

            if not evidence_sources:
                status = "UNKNOWN"
                confidence = 0.0

        max_confidence = max(max_confidence, confidence)

        items.append(XRayEvidenceItem(
            requirement_id=req_id,
            requirement_text=req,
            requirement_category=category,
            status=status,
            confidence=round(max_confidence, 2),
            evidence_sources=list(set(evidence_sources)),
            matched_keywords=list(set(all_matched)),
            missing_keywords=list(set(all_missing)),
            contradiction_details=contradiction_details,
            details="; ".join(details_parts) if details_parts else "No evidence found",
        ))

    summary = {}
    for item in items:
        summary[item.status] = summary.get(item.status, 0) + 1

    return XRayReport(
        session_id=session_id,
        job_id=job.id,
        items=items,
        summary=summary,
    )


def save_xray_report(report: XRayReport) -> Path:
    """Save X-Ray report to session directory."""
    output_dir = session_tips_output_dir(report.session_id)
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / "xray_report.json"
    report_path.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return report_path