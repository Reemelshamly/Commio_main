import unittest

import numpy as np

from Presentation.BodyLanguage.llm_coach import (
    _build_coaching_report,
    _is_actionable,
    _looking_down_context,
)
from Presentation.BodyLanguage.rubric import (
    BANDS,
    classify,
    extract_metrics,
    pick_strengths,
)
from Presentation.BodyLanguage.body_movement_analyzer import (
    calculate_movement,
)
from Presentation.BodyLanguage.gesture_analyzer import (
    _large_gesture_strength_eligible,
)
from Presentation.BodyLanguage.body_language_feedback import (
    get_gesture_feedback,
    get_head_movement_feedback,
    _merge_priority_issues,
)
from Presentation.BodyLanguage.head_movement_analyzer import (
    measure_frame,
)
from Presentation.BodyLanguage.posture_analyzer import (
    FrameMeasurer,
    PostureConfig,
)


def _event(start_s, end_s):
    return {
        "start_time_s": start_s,
        "end_time_s": end_s,
        "duration_s": end_s - start_s,
        "start_timestamp": "00:00.00",
        "end_timestamp": "00:15.00",
    }


class RubricTests(unittest.TestCase):
    def test_looking_down_bands_use_inclusive_issue_and_strict_critical(self):
        band = BANDS["looking_down_pct"]
        self.assertEqual(classify(5, band), "strength")
        self.assertEqual(classify(5.1, band), "neutral")
        self.assertEqual(classify(15, band), "issue")
        self.assertEqual(classify(25, band), "issue")
        self.assertEqual(classify(25.1, band), "critical")

    def test_out_of_range_or_non_finite_percentages_are_unknown(self):
        band = BANDS["self_touch_pct"]
        for value in (-0.1, 100.1, float("nan"), float("inf"), True):
            with self.subTest(value=value):
                self.assertEqual(classify(value, band), "unknown")

    def test_no_posture_events_means_looking_down_is_unknown(self):
        context = _looking_down_context({
            "overall_summary": {"total_duration_s": 100},
            "posture_events": [],
        })
        self.assertIsNone(context["looking_down_percentage"])

    def test_actionability_respects_minimum_priority(self):
        self.assertTrue(_is_actionable({"priority": "high"}))
        self.assertTrue(_is_actionable({"priority": "medium"}))
        self.assertFalse(_is_actionable({"priority": "low"}))
        self.assertFalse(_is_actionable({"priority": "unexpected"}))

    def test_strengths_use_the_reliability_of_their_own_analyzer(self):
        metrics = {
            "looking_down_pct": 0,
            "centered_pct": 100,
            "large_gestures_eligible": True,
        }
        verdicts = {
            "looking_down_pct": "strength",
            "centered_pct": "strength",
            "self_touch_pct": "strength",
            "anchored_pct": "strength",
            "repetition_pct": "strength",
        }
        self.assertEqual(
            pick_strengths(
                metrics,
                verdicts,
                {"posture": True, "gestures": False},
            ),
            [
                "You kept your head up and facing forward for nearly the "
                "whole presentation.",
                "Your posture stayed centered for most of the presentation.",
            ],
        )
        self.assertEqual(
            pick_strengths(
                metrics,
                verdicts,
                {"posture": False, "gestures": True},
            ),
            ["You used larger hand gestures while your hands were visible."],
        )

    def test_explicit_large_gestures_can_be_a_strength(self):
        metrics = {
            "large_gestures_eligible": True,
            "gesture_active_pct": 25,
            "hands_visible_pct": 80,
        }
        verdicts = {
            "looking_down_pct": "neutral",
            "centered_pct": "unknown",
            "self_touch_pct": "unknown",
            "anchored_pct": "unknown",
            "repetition_pct": "unknown",
        }

        strengths = pick_strengths(metrics, verdicts, data_ok=True)

        self.assertEqual(
            strengths,
            ["You used larger hand gestures while your hands were visible."],
        )

    def test_incidental_low_level_gesture_findings_do_not_suppress_strength(self):
        self.assertTrue(_large_gesture_strength_eligible(0.5, 0))
        self.assertFalse(_large_gesture_strength_eligible(1.1, 0))
        self.assertFalse(_large_gesture_strength_eligible(0, 5.1))
        self.assertFalse(_large_gesture_strength_eligible(None, 0))

    def test_extract_metrics_forwards_explicit_gesture_strength_evidence(self):
        metrics = extract_metrics(
            {
                "gestures": {
                    "findings": [
                        {
                            "code": "LARGE_GESTURES_DETECTED",
                            "strength_eligible": True,
                        }
                    ],
                    "overall_summary": {},
                },
                "posture": {},
            },
            {"looking_down_percentage": None},
        )

        self.assertTrue(metrics["large_gestures_eligible"])

    def test_low_priority_gesture_findings_are_not_improvement_areas(self):
        feedback = get_gesture_feedback({
            "findings": [
                {
                    "type": "repetitive_hand_movement",
                    "code": "REPETITIVE_HAND_MOVEMENT",
                    "priority": "low",
                    "message": "A few repeated movements were measured.",
                },
                {
                    "type": "self_touch_fidgeting",
                    "code": "SELF_TOUCH_FIDGETING",
                    "priority": "low",
                },
            ],
            "warnings": [],
        })

        self.assertEqual(feedback["areas_to_improve"], [])
        self.assertEqual(feedback["recommendations"], [])

    def test_head_movement_is_not_itself_a_coaching_issue(self):
        feedback = get_head_movement_feedback({
            "findings": [
                {
                    "type": "high_head_movement",
                    "priority": "high",
                    "message": "Higher-intensity head movement was measured.",
                }
            ],
            "warnings": [],
        })

        self.assertEqual(feedback["areas_to_improve"], [])
        self.assertEqual(feedback["recommendations"], [])

    def test_generic_movement_priorities_are_not_merged_as_issues(self):
        combined = _merge_priority_issues({
            "body_movement": {
                "priority_issues": [
                    {"code": "FREQUENT_BODY_MOVEMENT", "priority": "high"},
                    {"code": "HIGH_INTENSITY_BODY_MOVEMENT", "priority": "high"},
                    {"code": "EXTREME_BODY_MOVEMENT", "priority": "high"},
                    {"code": "HIGH_AMPLITUDE_GESTURES", "priority": "medium"},
                ]
            },
            "head_movement": {
                "priority_issues": [
                    {"code": "HEAD_HIGH_MOVEMENT", "priority": "high"},
                    {"code": "HEAD_TILT", "priority": "medium"},
                ]
            },
        })

        self.assertEqual(combined, [])

    def test_merged_priority_issue_preserves_measured_evidence(self):
        metrics = {"self_touch_pct": 8, "self_touch_time_s": 8}
        timing = {"events": [_event(2, 10)]}

        combined = _merge_priority_issues({
            "gestures": {
                "priority_issues": [
                    {
                        "code": "SELF_TOUCH_FIDGETING",
                        "priority": "medium",
                        "metrics": metrics,
                        "timing": timing,
                    }
                ]
            }
        })

        self.assertEqual(combined[0]["evidence"], metrics)
        self.assertEqual(combined[0]["metrics"], metrics)
        self.assertEqual(combined[0]["timing"], timing)

    def test_low_priority_self_touch_is_not_a_coaching_area(self):
        event = _event(2, 3)
        analyses = {
            "feedback": {
                "summary": {"all_modules_sufficient_data": True},
                "priority_issues": [],
            },
            "posture": {
                "overall_summary": {"total_duration_s": 100},
                "temporal_statistics": {},
                "posture_events": [],
            },
            "gestures": {
                "overall_summary": {"total_duration_s": 100},
                "priority_issues": [
                    {
                        "code": "SELF_TOUCH_FIDGETING",
                        "priority": "low",
                        "timing": {"events": [event]},
                    }
                ],
            },
            "body_movement": {"priority_issues": []},
            "head_movement": {"priority_issues": []},
        }

        report = _build_coaching_report(analyses)

        self.assertEqual(report["areas_to_improve"], [])

    def test_rubric_issue_with_evidence_is_allowed_with_partial_analyzer_data(self):
        event = _event(2, 8)
        analyses = {
            "feedback": {
                "summary": {
                    "all_modules_sufficient_data": False,
                    "module_data_status": {
                        "posture": False,
                        "gestures": True,
                    },
                },
                "priority_issues": [],
            },
            "posture": {
                "overall_summary": {"total_duration_s": 100},
                "temporal_statistics": {},
                "posture_events": [],
            },
            "gestures": {
                "overall_summary": {"total_duration_s": 100},
                "priority_issues": [
                    {
                        "code": "SELF_TOUCH_FIDGETING",
                        "priority": "medium",
                        "evidence": {"self_touch_pct": 8},
                        "timing": {"events": [event]},
                    }
                ],
            },
            "body_movement": {},
            "head_movement": {},
        }

        report = _build_coaching_report(analyses)

        self.assertEqual(len(report["areas_to_improve"]), 1)
        self.assertIn(
            "face",
            report["areas_to_improve"][0]["text"],
        )

    def test_neutral_or_unmeasured_gesture_findings_are_not_improvements(self):
        event = _event(2, 8)
        for evidence in (
            {"self_touch_pct": 3},
            {},
        ):
            with self.subTest(evidence=evidence):
                analyses = {
                    "feedback": {
                        "summary": {
                            "all_modules_sufficient_data": True,
                        },
                        "priority_issues": [],
                    },
                    "posture": {
                        "overall_summary": {"total_duration_s": 100},
                        "temporal_statistics": {},
                        "posture_events": [],
                    },
                    "gestures": {
                        "overall_summary": {"total_duration_s": 100},
                        "priority_issues": [
                            {
                                "code": "SELF_TOUCH_FIDGETING",
                                "priority": "high",
                                "evidence": evidence,
                                "timing": {"events": [event]},
                            }
                        ],
                    },
                    "body_movement": {},
                    "head_movement": {},
                }

                report = _build_coaching_report(analyses)

                self.assertEqual(report["areas_to_improve"], [])

    def test_looking_down_events_below_15_percent_are_not_issues(self):
        posture = {
            "overall_summary": {"total_duration_s": 100},
            "temporal_statistics": {},
            "posture_events": [
                {
                    "type": "PROLONGED_LOOKING_DOWN",
                    **_event(0, 14.9),
                }
            ],
        }
        analyses = {
            "feedback": {
                "summary": {"all_modules_sufficient_data": True},
                "priority_issues": [],
            },
            "posture": posture,
            "gestures": {"overall_summary": {"total_duration_s": 100}},
            "body_movement": {"priority_issues": []},
            "head_movement": {"priority_issues": []},
        }

        report = _build_coaching_report(analyses)

        self.assertNotIn(
            "PROLONGED_LOOKING_DOWN",
            [area["code"] for area in report["areas_to_improve"]],
        )

    def test_looking_down_at_15_percent_is_an_issue(self):
        posture = {
            "overall_summary": {"total_duration_s": 100},
            "temporal_statistics": {},
            "posture_events": [
                {
                    "type": "PROLONGED_LOOKING_DOWN",
                    **_event(0, 15),
                }
            ],
        }
        analyses = {
            "feedback": {
                "summary": {"all_modules_sufficient_data": True},
                "priority_issues": [],
            },
            "posture": posture,
            "gestures": {"overall_summary": {"total_duration_s": 100}},
            "body_movement": {"priority_issues": []},
            "head_movement": {"priority_issues": []},
        }

        report = _build_coaching_report(analyses)

        self.assertEqual(len(report["areas_to_improve"]), 1)
        self.assertEqual(
            report["areas_to_improve"][0]["start_time_s"],
            0,
        )

    def test_head_analyzer_downward_event_is_not_a_lookdown_source(self):
        analyses = {
            "feedback": {
                "summary": {"all_modules_sufficient_data": True},
                "priority_issues": [],
            },
            "posture": {
                "overall_summary": {"total_duration_s": 100},
                "temporal_statistics": {},
                "posture_events": [],
            },
            "gestures": {"overall_summary": {"total_duration_s": 100}},
            "body_movement": {"priority_issues": []},
            "head_movement": {
                "priority_issues": [],
                "head_down_tilt_events": [_event(0, 30)],
            },
        }

        report = _build_coaching_report(analyses)

        self.assertEqual(report["areas_to_improve"], [])

    def test_legacy_head_down_tilt_is_not_a_combined_priority(self):
        combined = _merge_priority_issues({
            "head_movement": {
                "priority_issues": [
                    {
                        "code": "HEAD_DOWN_TILT",
                        "priority": "medium",
                    }
                ]
            }
        })
        self.assertEqual(combined, [])

    def test_recurring_head_pattern_stays_disabled_until_calibrated(self):
        analyses = {
            "feedback": {
                "summary": {"all_modules_sufficient_data": True},
                "priority_issues": [],
            },
            "posture": {
                "overall_summary": {"total_duration_s": 100},
                "temporal_statistics": {},
                "posture_events": [],
            },
            "gestures": {"overall_summary": {"total_duration_s": 100}},
            "body_movement": {"priority_issues": []},
            "head_movement": {
                "priority_issues": [
                    {
                        "code": "HEAD_RECURRING_MOVEMENT",
                        "priority": "high",
                        "metrics": {
                            "episode_count": 5,
                            "movement_percentage": 30,
                            "total_duration_s": 20,
                        },
                        "timing": {
                            "sample_periods": [_event(0, 5)],
                        },
                    }
                ]
            },
        }

        report = _build_coaching_report(analyses)

        self.assertEqual(report["areas_to_improve"], [])

    def test_high_head_movement_is_not_an_improvement_area(self):
        analyses = {
            "feedback": {
                "summary": {"all_modules_sufficient_data": True},
                "priority_issues": [],
            },
            "posture": {
                "overall_summary": {"total_duration_s": 100},
                "temporal_statistics": {},
                "posture_events": [],
            },
            "gestures": {"overall_summary": {"total_duration_s": 100}},
            "body_movement": {"priority_issues": []},
            "head_movement": {
                "priority_issues": [
                    {
                        "code": "HEAD_HIGH_MOVEMENT",
                        "priority": "high",
                        "metrics": {
                            "count": 10,
                            "percentage": 90,
                            "total_duration_s": 40,
                        },
                        "timing": {
                            "sample_periods": [_event(0, 5)],
                        },
                    }
                ]
            },
        }

        report = _build_coaching_report(analyses)

        self.assertEqual(report["areas_to_improve"], [])

    def test_pitch_proxy_uses_ear_span_and_skips_narrow_span(self):
        landmarks = [None] * 33
        landmarks[0] = {"x": 50, "y": 20, "visibility": 0.9}
        landmarks[7] = {"x": 40, "y": 10, "visibility": 0.9}
        landmarks[8] = {"x": 60, "y": 10, "visibility": 0.9}
        landmarks[11] = {"x": 30, "y": 40, "visibility": 0.9}
        landmarks[12] = {"x": 70, "y": 40, "visibility": 0.9}

        measurement = measure_frame(
            {"landmarks": landmarks},
            frame_width=100,
            frame_height=100,
        )
        self.assertEqual(measurement["head_down_pitch_proxy"], 0.5)

        landmarks[7]["x"] = 49
        landmarks[8]["x"] = 51
        turned_measurement = measure_frame(
            {"landmarks": landmarks},
            frame_width=100,
            frame_height=100,
        )
        self.assertIsNone(turned_measurement["head_down_pitch_proxy"])

    def test_posture_pitch_proxy_is_independent_of_shoulder_baseline(self):
        landmarks = np.zeros((33, 4), dtype=float)
        landmarks[:, 3] = 0.9
        landmarks[0, :2] = (0.50, 0.35)
        landmarks[7, :2] = (0.47, 0.30)
        landmarks[8, :2] = (0.53, 0.30)
        landmarks[11, :2] = (0.60, 0.50)
        landmarks[12, :2] = (0.40, 0.50)
        measurer = FrameMeasurer(
            PostureConfig(frame_width=1280, frame_height=720),
            width=1280,
            height=720,
        )

        first, reason = measurer.measure(landmarks)
        self.assertIsNone(reason)
        self.assertAlmostEqual(first["head_down_pitch_proxy"], 0.46875)

        landmarks[11, 1] = 0.70
        landmarks[12, 1] = 0.70
        shifted_shoulders, reason = measurer.measure(landmarks)
        self.assertIsNone(reason)
        self.assertAlmostEqual(
            shifted_shoulders["head_down_pitch_proxy"],
            first["head_down_pitch_proxy"],
        )
        self.assertNotEqual(
            shifted_shoulders["nose_shoulder_drop"],
            first["nose_shoulder_drop"],
        )

        landmarks[7, 0] = 0.495
        landmarks[8, 0] = 0.505
        turned_head, reason = measurer.measure(landmarks)
        self.assertIsNone(reason)
        self.assertIsNone(turned_head["head_down_pitch_proxy"])

    def test_body_movement_uses_shoulder_widths_per_second(self):
        previous = {
            "valid": True,
            "center": (0, 0),
            "shoulder_width": 10,
        }
        current = {
            "valid": True,
            "center": (5, 0),
            "shoulder_width": 10,
        }

        self.assertEqual(
            calculate_movement(previous, current, dt_s=0.5),
            1.0,
        )


if __name__ == "__main__":
    unittest.main()
