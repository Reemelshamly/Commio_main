"""Layer ④: Process Calibration Engine.

Aggregates across all completed interviews for the organization to measure:
- intentMeasurementAlignment: correlation between interview scores and hire performance
- rubricSignalToNoiseRatio: variance of scores within a job vs. between jobs
- questionEfficacy[].discriminationIndex: for each question, difference in mean scores between top/bottom quartile candidates
"""

from __future__ import annotations

import json
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from utils.paths import org_cache_dir, org_interviews_path, org_jobs_path, org_candidates_path
from org.models import InterviewStatus, CandidateStage


@dataclass
class QuestionEfficacy:
    """Efficacy metrics for a specific interview question."""

    question_id: str
    question_text: str
    job_id: str
    job_title: str
    total_responses: int = 0
    mean_score: float = 0.0
    std_score: float = 0.0
    top_quartile_mean: float = 0.0
    bottom_quartile_mean: float = 0.0
    discrimination_index: float = 0.0  # top_quartile_mean - bottom_quartile_mean
    point_biserial_correlation: float = 0.0  # correlation with hire/no-hire outcome


@dataclass
class RubricMetrics:
    """Signal-to-noise metrics for a job's evaluation rubric."""

    job_id: str
    job_title: str
    within_job_variance: float = 0.0
    between_job_variance: float = 0.0
    signal_to_noise_ratio: float = 0.0
    criterion_reliability: dict[str, float] = field(default_factory=dict)


@dataclass
class IntentAlignment:
    """Alignment between interview intent and actual outcomes."""

    correlation_score: float = 0.0
    cv_evidence_coverage_vs_score_r: float = 0.0
    behavioral_metrics_vs_score_r: float = 0.0
    speech_metrics_vs_score_r: float = 0.0
    sample_size: int = 0


@dataclass
class CalibrationReport:
    """Complete calibration report for the organization."""

    org_id: str
    generated_at: str
    intent_measurement_alignment: IntentAlignment
    rubric_signal_to_noise: list[RubricMetrics]
    question_efficacy: list[QuestionEfficacy]
    overall_health: str  # "healthy" | "needs_attention" | "critical"


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _list_completed_interviews() -> list[dict[str, Any]]:
    """Get all completed interview sessions with their associated data."""
    interviews_data = _read_json(org_interviews_path())
    if not interviews_data:
        return []

    jobs_data = _read_json(org_jobs_path()) or []
    candidates_data = _read_json(org_candidates_path()) or []

    jobs_by_id = {j["id"]: j for j in jobs_data}
    candidates_by_id = {c["id"]: c for c in candidates_data}

    completed = []
    for interview in interviews_data:
        if interview.get("status") != InterviewStatus.COMPLETED.value:
            continue

        candidate = candidates_by_id.get(interview["candidate_id"])
        job = jobs_by_id.get(interview["job_id"])

        if not candidate or not job:
            continue

        session_dir = org_cache_dir() / "sessions" / interview["id"]
        xray_path = session_dir / "xray_report.json"
        proof_path = session_dir / "proof_engine.json"

        xray_data = _read_json(xray_path)
        proof_data = _read_json(proof_path)

        completed.append({
            "interview": interview,
            "candidate": candidate,
            "job": job,
            "xray": xray_data,
            "proof": proof_data,
            "score": candidate.get("score"),
            "match_percentage": candidate.get("match_percentage"),
            "stage": candidate.get("stage"),
            "hired": candidate.get("stage") == CandidateStage.HIRED.value,
        })

    return completed


def compute_intent_measurement_alignment(completed_interviews: list[dict[str, Any]]) -> IntentAlignment:
    """Compute correlation between interview scores and hire performance proxy."""
    if len(completed_interviews) < 3:
        return IntentAlignment(
            correlation_score=0.0,
            cv_evidence_coverage_vs_score_r=0.0,
            behavioral_metrics_vs_score_r=0.0,
            speech_metrics_vs_score_r=0.0,
            sample_size=len(completed_interviews),
        )

    scores = []
    hired = []
    cv_coverage = []
    behavioral_scores = []
    speech_scores = []

    for item in completed_interviews:
        score = item.get("score")
        if score is None:
            continue

        scores.append(score)
        hired.append(1 if item.get("hired") else 0)

        xray = item.get("xray")
        if xray and xray.get("summary"):
            proven = xray["summary"].get("PROVEN", 0)
            total = sum(xray["summary"].values())
            cv_coverage.append(proven / total if total > 0 else 0)
        else:
            cv_coverage.append(0)

        interview = item.get("interview", {})
        session_id = interview.get("id")
        if session_id:
            from utils.paths import session_tips_output_dir
            output_dir = session_tips_output_dir(session_id)

            behavior_path = output_dir / "candidate_behavior_metrics.json"
            behavior = _read_json(behavior_path)
            if behavior and behavior.get("available"):
                video = behavior.get("video_metrics", {})
                gaze = video.get("mean_gaze_stability", 0)
                face = video.get("mean_face_presence_ratio", 0)
                behavioral_scores.append((gaze + face) / 2 if gaze and face else 0.5)
            else:
                behavioral_scores.append(0.5)

            speech_path = output_dir / "speech_metrics.json"
            speech = _read_json(speech_path)
            if speech:
                basic = speech.get("basic", {})
                wpm = basic.get("words_per_minute", 0)
                fillers = speech.get("fillers", {}).get("filler_count", 0)
                speech_score = 1.0
                if wpm < 90 or wpm > 175:
                    speech_score -= 0.3
                if fillers > 5:
                    speech_score -= 0.2
                speech_scores.append(max(0, speech_score))
            else:
                speech_scores.append(0.5)

    def pearson(x, y):
        if len(x) != len(y) or len(x) < 2:
            return 0.0
        try:
            return statistics.correlation(x, y)
        except statistics.StatisticsError:
            return 0.0

    cv_corr = pearson(cv_coverage, scores)
    behavior_corr = pearson(behavioral_scores, scores)
    speech_corr = pearson(speech_scores, scores)

    overall_corr = (cv_corr + behavior_corr + speech_corr) / 3

    return IntentAlignment(
        correlation_score=round(overall_corr, 3),
        cv_evidence_coverage_vs_score_r=round(cv_corr, 3),
        behavioral_metrics_vs_score_r=round(behavior_corr, 3),
        speech_metrics_vs_score_r=round(speech_corr, 3),
        sample_size=len(scores),
    )


def compute_rubric_signal_to_noise(completed_interviews: list[dict[str, Any]]) -> list[RubricMetrics]:
    """Compute signal-to-noise ratio for each job's rubric."""
    jobs_data = _read_json(org_jobs_path()) or []
    results = []

    for job in jobs_data:
        job_interviews = [i for i in completed_interviews if i["job"]["id"] == job["id"]]
        if len(job_interviews) < 2:
            continue

        scores = [i.get("score", 0) for i in job_interviews if i.get("score") is not None]
        if len(scores) < 2:
            continue

        within_var = statistics.variance(scores) if len(scores) > 1 else 0

        all_scores = []
        for other_job in jobs_data:
            other_interviews = [i for i in completed_interviews if i["job"]["id"] == other_job["id"]]
            other_scores = [i.get("score", 0) for i in other_interviews if i.get("score") is not None]
            if other_scores:
                all_scores.extend(other_scores)

        if len(all_scores) > 1:
            overall_mean = statistics.mean(all_scores)
            job_mean = statistics.mean(scores)
            between_var = (job_mean - overall_mean) ** 2
        else:
            between_var = 0

        snr = between_var / within_var if within_var > 0 else 0

        criterion_reliability = {}
        for job_item in completed_interviews:
            if job_item["job"]["id"] == job["id"]:
                xray = job_item.get("xray")
                if xray:
                    for xray_item in xray.get("items", []):
                        cat = xray_item.get("requirement_category", "unknown")
                        status = xray_item.get("status", "UNKNOWN")
                        weight = 1.0 if status == "PROVEN" else 0.5 if status == "PARTIAL" else 0
                        criterion_reliability[cat] = criterion_reliability.get(cat, 0) + weight

        total_items = sum(1 for i in completed_interviews if i["job"]["id"] == job["id"])
        if total_items > 0:
            for k in criterion_reliability:
                criterion_reliability[k] = round(criterion_reliability[k] / total_items, 2)

        results.append(RubricMetrics(
            job_id=job["id"],
            job_title=job["title"],
            within_job_variance=round(within_var, 3),
            between_job_variance=round(between_var, 3),
            signal_to_noise_ratio=round(snr, 3),
            criterion_reliability=criterion_reliability,
        ))

    return results


def compute_question_efficacy(completed_interviews: list[dict[str, Any]]) -> list[QuestionEfficacy]:
    """Compute discrimination index for each question across interviews."""
    question_data = defaultdict(lambda: {
        "text": "",
        "job_id": "",
        "job_title": "",
        "scores": [],
        "hired": [],
    })

    for item in completed_interviews:
        xray = item.get("xray")
        if not xray:
            continue

        job = item["job"]
        candidate_score = item.get("score", 0)
        hired = 1 if item.get("hired") else 0

        for xray_item in xray.get("items", []):
            qid = xray_item.get("requirement_id", "")
            if not qid:
                continue

            qdata = question_data[qid]
            qdata["text"] = xray_item.get("requirement_text", "")
            qdata["job_id"] = job["id"]
            qdata["job_title"] = job["title"]
            status = xray_item.get("status", "UNKNOWN")
            weight = 1.0 if status == "PROVEN" else 0.5 if status == "PARTIAL" else 0
            qdata["scores"].append(weight)
            qdata["hired"].append(hired)

    results = []
    for qid, data in question_data.items():
        if data["total_responses"] < 3:
            continue

        scores = data["scores"]
        if len(scores) < 4:
            continue

        sorted_scores = sorted(scores)
        n = len(sorted_scores)
        q1_idx = n // 4
        q3_idx = 3 * n // 4

        bottom_quartile = sorted_scores[:q1_idx] if q1_idx > 0 else [sorted_scores[0]]
        top_quartile = sorted_scores[q3_idx:] if q3_idx < n else [sorted_scores[-1]]

        bottom_mean = statistics.mean(bottom_quartile) if bottom_quartile else 0
        top_mean = statistics.mean(top_quartile) if top_quartile else 0
        discrimination = top_mean - bottom_mean

        try:
            pb_corr = statistics.correlation(scores, data["hired"])
        except statistics.StatisticsError:
            pb_corr = 0.0

        results.append(QuestionEfficacy(
            question_id=qid,
            question_text=data["text"][:200],
            job_id=data["job_id"],
            job_title=data["job_title"],
            total_responses=len(scores),
            mean_score=round(statistics.mean(scores), 3),
            std_score=round(statistics.stdev(scores), 3) if len(scores) > 1 else 0.0,
            top_quartile_mean=round(top_mean, 3),
            bottom_quartile_mean=round(bottom_mean, 3),
            discrimination_index=round(discrimination, 3),
            point_biserial_correlation=round(pb_corr, 3),
        ))

    results.sort(key=lambda x: abs(x.discrimination_index), reverse=True)
    return results


def assess_overall_health(
    intent: IntentAlignment,
    rubric: list[RubricMetrics],
    questions: list[QuestionEfficacy],
) -> str:
    """Assess overall calibration health."""
    issues = 0

    if intent.sample_size < 5:
        issues += 1
    elif abs(intent.correlation_score) < 0.3:
        issues += 1

    for r in rubric:
        if r.signal_to_noise_ratio < 0.5:
            issues += 1
        if r.within_job_variance > 4.0:
            issues += 1

    low_discrimination = sum(1 for q in questions if abs(q.discrimination_index) < 0.1)
    if low_discrimination > len(questions) * 0.5:
        issues += 1

    if issues == 0:
        return "healthy"
    elif issues <= 2:
        return "needs_attention"
    else:
        return "critical"


def generate_calibration_report(org_id: str = "default") -> CalibrationReport:
    """Generate complete calibration report for the organization."""
    from datetime import datetime, timezone

    completed = _list_completed_interviews()

    intent = compute_intent_measurement_alignment(completed)
    rubric = compute_rubric_signal_to_noise(completed)
    questions = compute_question_efficacy(completed)
    health = assess_overall_health(intent, rubric, questions)

    return CalibrationReport(
        org_id=org_id,
        generated_at=datetime.now(timezone.utc).isoformat(),
        intent_measurement_alignment=intent,
        rubric_signal_to_noise=rubric,
        question_efficacy=questions,
        overall_health=health,
    )


def save_calibration_report(report: CalibrationReport) -> Path:
    """Save calibration report to org cache."""
    cache_dir = org_cache_dir()
    cache_dir.mkdir(parents=True, exist_ok=True)
    report_path = cache_dir / "calibration_report.json"

    def to_dict(obj):
        if hasattr(obj, "__dict__"):
            return {k: to_dict(v) for k, v in obj.__dict__.items() if not k.startswith("_")}
        elif isinstance(obj, list):
            return [to_dict(v) for v in obj]
        elif isinstance(obj, dict):
            return {k: to_dict(v) for k, v in obj.items()}
        return obj

    report_path.write_text(json.dumps(to_dict(report), ensure_ascii=False, indent=2), encoding="utf-8")
    return report_path


def get_calibration_report() -> CalibrationReport | None:
    """Load latest calibration report."""
    path = org_cache_dir() / "calibration_report.json"
    data = _read_json(path)
    if not data:
        return None
    return CalibrationReport(**data)