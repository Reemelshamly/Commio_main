from pathlib import Path
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

if __package__:
    from . import llm_coach
else:
    import llm_coach

load_feedback = llm_coach.load_feedback
generate_coaching = llm_coach.generate_coaching


# ============================================================
# Paths
# ============================================================

INPUT_FILE = (
    Path(__file__).resolve().parent
    / ".."
    / "Vids"
    / "body_language_feedback.json"
)


# ============================================================
# Main test
# ============================================================

def main():

    print()
    print("Testing Commio LLM Coaching")
    print("============================")
    print()

    input_path = INPUT_FILE.resolve()

    print(
        f"Input file: {input_path}"
    )

    # --------------------------------------------------------
    # Load verified feedback
    # --------------------------------------------------------

    feedback = load_feedback(
        input_path
    )

    print()
    print("Verified feedback loaded.")
    print()

    # --------------------------------------------------------
    # Ask Qwen
    # --------------------------------------------------------

    result = generate_coaching(
        feedback
    )

    # --------------------------------------------------------
    # Display result
    # --------------------------------------------------------

    print()
    print("========================================")
    print("COMMIO COACHING RESULT")
    print("========================================")
    print()

    print("SUMMARY:")
    print(result["summary"])

    print()
    print("STRENGTHS:")

    for item in result["strengths"]:
        print(f"- {item}")

    print()
    print("AREAS TO IMPROVE:")

    for item in result["areas_to_improve"]:
        print(f"- {item}")

    print()
    print("RECOMMENDATIONS:")

    for item in result["recommendations"]:
        print(f"- {item}")

    print()
    print("========================================")
    print("LLM TEST PASSED")
    print("========================================")
    print()


def _approved_report():
    evidence_range = {
        "start_time_s": 2.0,
        "end_time_s": 5.0,
        "timestamp": "00:02.00–00:05.00",
    }
    return {
        "summary": "A rule-based summary.",
        "strengths": ["You used larger hand gestures while your hands were visible."],
        "areas_to_improve": [
            {
                "code": "SELF_TOUCH_FIDGETING",
                "priority": "medium",
                "text": "Your hand moved near your face.",
                "start_time_s": 2.0,
                "end_time_s": 5.0,
                "timestamp": evidence_range["timestamp"],
                "evidence_ranges": [evidence_range],
            }
        ],
        "recommendations": ["Let your hands rest between gestures."],
    }


def _qwen_response(area_text="Your hand moved near your face during the presentation."):
    return {
        "summary": "You used clear gestures and can practice resting your hands.",
        "strengths": [
            {"id": "S1", "text": "Your larger gestures supported your delivery."}
        ],
        "areas_to_improve": [
            {"code": "SELF_TOUCH_FIDGETING", "text": area_text}
        ],
        "recommendations": [
            {
                "code": "SELF_TOUCH_FIDGETING",
                "text": "Practice resting your hands between gestures.",
            }
        ],
    }


def _qwen_chat(response):
    return Mock(
        return_value=SimpleNamespace(
            message=SimpleNamespace(
                content=json.dumps(response, ensure_ascii=False)
            )
        )
    )


class CoachingValidationTests(unittest.TestCase):
    def test_qwen_cannot_add_an_unapproved_improvement_area(self):
        response = _qwen_response()
        response["areas_to_improve"].append(
            {"code": "HEAD_HIGH_MOVEMENT", "text": "Reduce head movement."}
        )

        with self.assertRaisesRegex(RuntimeError, "unsupported improvement area"):
            llm_coach._validate_llm_coaching(
                response,
                _approved_report(),
                video_duration_s=10,
            )

    def test_timestamp_must_match_source_and_fit_video_duration(self):
        report = _approved_report()
        report["areas_to_improve"][0]["end_time_s"] = 11
        report["areas_to_improve"][0]["timestamp"] = "00:02.00–00:11.00"
        report["areas_to_improve"][0]["evidence_ranges"] = [
            {
                "start_time_s": 2.0,
                "end_time_s": 11.0,
                "timestamp": "00:02.00–00:11.00",
            }
        ]
        with self.assertRaisesRegex(ValueError, "outside the video duration"):
            llm_coach._validate_approved_timestamps(report, 10)

        result = llm_coach._validate_llm_coaching(
            _qwen_response(
                "Your hand moved near your face from 00:06.00–00:08.00."
            ),
            _approved_report(),
            video_duration_s=10,
        )
        self.assertEqual(
            result["areas_to_improve"][0]["text"],
            _approved_report()["areas_to_improve"][0]["text"],
        )

    def test_matching_source_timestamps_are_allowed(self):
        result = llm_coach._validate_llm_coaching(
            _qwen_response(
                "Your hand moved near your face during 00:02.00–00:05.00."
            ),
            _approved_report(),
            video_duration_s=10,
        )
        self.assertIn(
            "00:02.00–00:05.00",
            result["areas_to_improve"][0]["text"],
        )

    def test_source_timestamp_text_must_match_numeric_event_range(self):
        report = _approved_report()
        report["areas_to_improve"][0]["timestamp"] = "00:03.00–00:05.00"
        report["areas_to_improve"][0]["evidence_ranges"][0]["timestamp"] = (
            "00:03.00–00:05.00"
        )
        with self.assertRaisesRegex(ValueError, "does not match its source times"):
            llm_coach._validate_approved_timestamps(report, 10)

    def test_qwen_report_keeps_approved_timing_and_required_schema(self):
        response = _qwen_response()
        fake_chat = _qwen_chat(response)
        result = llm_coach._generate_coaching_with_llm(
            _approved_report(),
            {
                "posture": {},
                "gestures": {
                    "overall_summary": {
                        "total_duration_s": 10,
                        "large_gesture_events": 4,
                        "both_hands_visible_percentage": 80,
                    }
                },
            },
            video_duration_s=10,
            chat=fake_chat,
        )

        self.assertEqual(
            set(result),
            {"summary", "strengths", "areas_to_improve", "recommendations"},
        )
        self.assertEqual(
            result["areas_to_improve"][0]["timestamp"],
            "00:02.00–00:05.00",
        )
        self.assertEqual(
            result["recommendations"],
            ["Practice resting your hands between gestures."],
        )

    def test_missing_analyzer_evidence_produces_no_negative_finding(self):
        empty_rule_report = {
            "summary": "Not enough reliable data.",
            "strengths": [],
            "areas_to_improve": [],
            "recommendations": [],
        }
        analyses = {
            "feedback": {"summary": {"all_modules_sufficient_data": False}},
            "posture": {},
            "gestures": {},
            "body_movement": {},
            "head_movement": {},
        }
        with (
            patch.object(llm_coach, "_load_analysis_data", return_value=analyses),
            patch.object(
                llm_coach,
                "_build_coaching_report",
                return_value=empty_rule_report,
            ),
        ):
            result = generate_coaching(
                chat=_qwen_chat({
                    "summary": "There is not enough reliable data for a judgment.",
                    "strengths": [],
                    "areas_to_improve": [],
                    "recommendations": [],
                })
            )

        self.assertEqual(result["areas_to_improve"], [])
        self.assertEqual(result["recommendations"], [])

    def test_rules_only_mode_keeps_existing_report_as_fallback(self):
        analyses = {
            "feedback": {},
            "posture": {"overall_summary": {"total_duration_s": 10}},
            "gestures": {},
            "body_movement": {},
            "head_movement": {},
        }
        rule_report = {
            "summary": "Rule-based.",
            "strengths": ["Supported strength."],
            "areas_to_improve": [
                {
                    "code": "SELF_TOUCH_FIDGETING",
                    "priority": "medium",
                    "text": "Supported issue.",
                    "start_time_s": 2.0,
                    "end_time_s": 5.0,
                    "timestamp": "00:02.00–00:05.00",
                    "evidence_ranges": [
                        {
                            "start_time_s": 2.0,
                            "end_time_s": 5.0,
                            "timestamp": "00:02.00–00:05.00",
                        }
                    ],
                }
            ],
            "recommendations": ["Practice the related action."],
        }
        with (
            patch.object(llm_coach, "_load_analysis_data", return_value=analyses),
            patch.object(
                llm_coach,
                "_build_coaching_report",
                return_value=rule_report,
            ),
        ):
            result = generate_coaching(use_llm=False)

        self.assertEqual(result["summary"], "Rule-based.")
        self.assertNotIn("code", result["areas_to_improve"][0])
        self.assertEqual(result["recommendations"], ["Practice the related action."])

    def test_recommendations_must_match_approved_areas(self):
        response = _qwen_response()
        response["recommendations"][0]["code"] = "HEAD_HIGH_MOVEMENT"

        with self.assertRaisesRegex(RuntimeError, "unapproved recommendation"):
            llm_coach._validate_llm_coaching(
                response,
                _approved_report(),
                video_duration_s=10,
            )

    def test_qwen_cannot_invent_measurements_for_an_approved_area(self):
        result = llm_coach._validate_llm_coaching(
            _qwen_response(
                "Your hand moved near your face for 12.2% of the "
                "presentation."
            ),
            _approved_report(),
            video_duration_s=10,
        )
        self.assertEqual(
            result["areas_to_improve"][0]["text"],
            _approved_report()["areas_to_improve"][0]["text"],
        )


if __name__ == "__main__":
    main()
