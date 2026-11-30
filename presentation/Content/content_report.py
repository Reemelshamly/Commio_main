"""Calculate the Content & Structure score and assemble the report."""

from __future__ import annotations

from datetime import datetime, timezone

from content_rubric import RUBRIC_VERSION


def build_report(evidence: dict, evaluation: dict) -> dict:
    criteria = evaluation["criteria"]
    assessable = [c for c in criteria if c["assessable"] and c["score_1_to_5"] is not None]
    total_weight = sum(c["weight"] for c in assessable)

    score = None
    if assessable and total_weight:
        normalized = [
            ((c["score_1_to_5"] - 1) / 4) * 100 * c["weight"]
            for c in assessable
        ]
        score = round(sum(normalized) / total_weight)

    coverage = round(len(assessable) / len(criteria) * 100) if criteria else 0
    expected_topics = evaluation.get("expected_topics", [])
    topic_coverage = evaluation.get("topic_coverage", [])
    topics_assessed = sum(
        1 for item in topic_coverage
        if item.get("status") in {
            "fully_covered",
            "partially_covered",
            "not_covered",
        }
    )
    report_limitations = list(evaluation.get("limitations", []))
    if coverage < 100:
        report_limitations.append(
            f"Only {len(assessable)} of {len(criteria)} criteria were assessable. "
            "Interpret the score alongside the coverage percentage."
        )
    if not evidence["context"].get("topic"):
        report_limitations.append("No presentation topic was supplied.")
    if not evidence["context"].get("objectives"):
        report_limitations.append("No presentation objectives were supplied.")
    if not evidence["context"].get("slides") and not evidence["context"].get("speaker_notes") \
            and not evidence["context"].get("script") and not evidence["context"].get("reference_material"):
        report_limitations.append(
            "No slides, speaker notes, script, or reference material were supplied; "
            "completeness judgments may be limited."
        )
    if any(
        segment.get("source") == "video_speech_transcription"
        for segment in evidence["transcript_segments"]
    ):
        report_limitations.append(
            "The transcript was generated automatically from video audio and "
            "may contain speech-recognition errors."
        )
    if any(
        segment.get("start") is None or segment.get("end") is None
        for segment in evidence["transcript_segments"]
    ):
        report_limitations.append(
            "Some transcript segments have no timestamps; their exact quotes "
            "are shown with the timestamp marked unavailable."
        )
    report_limitations.append(
        "AI-generated evaluations may vary between runs and are guidance, "
        "not verified conclusions. Check the cited transcript evidence."
    )

    transcription_metadata = {}
    for segment in evidence["transcript_segments"]:
        if segment.get("transcription_provider"):
            transcription_metadata = {
                "provider": segment["transcription_provider"],
                "model": segment.get("transcription_model", ""),
                "temperature": segment.get("transcription_temperature"),
            }
            break

    return {
        "category": "Content & Structure",
        "rubric_version": RUBRIC_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "score": score,
        "quality_score": score,
        "score_scale": "0-100",
        "score_status": "available" if score is not None else "insufficient_evidence",
        "assessable_criteria": len(assessable),
        "total_criteria": len(criteria),
        "criteria_coverage_percent": coverage,
        "topic_coverage_score": evaluation.get("topic_coverage_score"),
        "topic_coverage_assessment_percent": evaluation.get(
            "topic_coverage_assessment_percent",
            0,
        ),
        "topics_assessed": topics_assessed,
        "total_topics": len(expected_topics),
        "summary": evaluation.get("overall_summary", ""),
        "quality_summary": evaluation.get("quality_summary", ""),
        "topic_coverage_summary": evaluation.get(
            "topic_coverage_summary",
            "",
        ),
        "evaluation_metadata": evaluation.get("evaluation_metadata", {}),
        "transcription_metadata": transcription_metadata,
        "transcript_segments": evidence["transcript_segments"],
        "criteria": criteria,
        "expected_topics": expected_topics,
        "topic_coverage": topic_coverage,
        "strengths": evaluation.get("strengths", []),
        "areas_to_improve": evaluation.get("areas_to_improve", []),
        "finding_diagnostics": evaluation.get("finding_diagnostics", {}),
        "deterministic_metrics": evidence["deterministic_metrics"],
        "context_used": {
            "presentation_type": evidence["context"].get(
                "presentation_type",
                "General speech",
            ),
            "topic_provided": bool(evidence["context"].get("topic")),
            "objectives_provided": bool(evidence["context"].get("objectives")),
            "slides_provided": bool(evidence["context"].get("slides")),
            "speaker_notes_provided": bool(evidence["context"].get("speaker_notes")),
            "script_provided": bool(evidence["context"].get("script")),
            "reference_material_provided": bool(evidence["context"].get("reference_material")),
        },
        "limitations": list(dict.fromkeys(report_limitations + [
            "This category does not verify factual accuracy.",
            "Evidence references are checked against transcript segments, but semantic support still requires human validation.",
        ])),
    }
