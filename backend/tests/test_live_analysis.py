from __future__ import annotations

import json
from pathlib import Path

import pytest

from org.live_analysis import (
    LiveAnalysisError,
    _build_summary_report,
    _normalize_transcript,
)


def test_normalize_transcript_sorts_segments_and_requires_questions():
    transcript = _normalize_transcript(
        json.dumps(
            {
                "interviewer": [
                    {"start_sec": 5, "end_sec": 6, "text": "Second question"},
                    {"start_sec": 1, "end_sec": 2, "text": "First question"},
                ],
                "candidate": [],
            }
        ),
        "session-1",
    )

    assert transcript["dataset_id"] == "session-1"
    assert [segment["text"] for segment in transcript["interviewer"]] == [
        "First question",
        "Second question",
    ]


def test_normalize_transcript_rejects_missing_interviewer_questions():
    with pytest.raises(LiveAnalysisError, match="include the interviewer's questions"):
        _normalize_transcript(json.dumps({"interviewer": [], "candidate": []}), "session-1")


def test_build_summary_report_maps_tips_artifacts_to_portal_report(tmp_path: Path):
    (tmp_path / "qa_pairs.json").write_text(
        json.dumps(
            {
                "qa_pairs": [
                    {
                        "question_id": "Q1",
                        "question_text": "Describe a system you built.",
                        "category": "System design",
                        "answer": {"text": "I built a scalable service."},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "candidate_behavior_metrics.json").write_text(
        json.dumps(
            {
                "segments": [
                    {"video_metrics": {"face_presence_ratio": 0.8}},
                    {"video_metrics": {"face_presence_ratio": 1.0}},
                ],
                "visual_analysis": {"body_language_score": 0.7, "eye_contact_score": 0.6},
                "communication_analysis": {"delivery_score": 0.8},
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "candidate_score_timeline.json").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "checkpoint_entry": {
                            "relevance_score": 0.75,
                            "reason": "Good technical evidence.",
                            "competency_scores": {
                                "communication_clarity": 0.7,
                                "technical_depth": 0.8,
                                "system_design": 0.6,
                                "production_experience": 0.5,
                            },
                        }
                    }
                ),
                json.dumps(
                    {
                        "final_verdict": {
                            "verdict": "HIRE",
                            "confidence": "HIGH",
                            "overall_score": 0.76,
                            "reason": "Strong evidence.",
                        }
                    }
                ),
            ]
        ),
        encoding="utf-8",
    )
    (tmp_path / "relevance_scores.json").write_text(
        json.dumps(
            {
                "qa_id": "Q1",
                "relevance_score": 0.9,
                "justification": "The answer matched the role.",
            }
        ),
        encoding="utf-8",
    )

    report = _build_summary_report(tmp_path)

    assert report["overall_score"] == 7.6
    assert report["summary"] == "Verdict: HIRE (high confidence). Strong evidence."
    assert report["tips_verdict"] == {
        "verdict": "HIRE",
        "confidence": "high",
        "reason": "Strong evidence.",
    }
    assert report["kpi_scores"]["technical_relevance"] == 8
    assert report["kpi_scores"]["body_language"] == 7
    assert report["questions_analysis"][0]["question"] == "Describe a system you built."
    assert report["questions_analysis"][0]["category"] == "System design"
    assert report["questions_analysis"][0]["candidate_answer"] == "I built a scalable service."
    assert report["questions_analysis"][0]["ai_feedback"] == "Good technical evidence."


def test_build_summary_report_does_not_infer_missing_scores_or_question_categories(
    tmp_path: Path,
):
    (tmp_path / "qa_pairs.json").write_text(
        json.dumps(
            {
                "qa_pairs": [
                    {
                        "question_id": "Q12",
                        "question_text": "Tell me about a time you handled conflict.",
                        "answer": {"text": "I listened and resolved it."},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "candidate_behavior_metrics.json").write_text("{}", encoding="utf-8")
    (tmp_path / "candidate_score_timeline.json").write_text("", encoding="utf-8")
    (tmp_path / "relevance_scores.json").write_text("", encoding="utf-8")

    report = _build_summary_report(tmp_path)

    assert report["overall_score"] is None
    assert all(value is None for value in report["kpi_scores"].values())
    assert report["strengths"] == []
    assert report["improvements"] == []
    assert report["coaching_recommendations"] == []
    question = report["questions_analysis"][0]
    assert question["category"] == "Interview question"
    assert question["communication_score"] is None
    assert question["content_score"] is None
    assert question["technical_relevance_score"] is None
    assert question["ai_feedback"] == ""
