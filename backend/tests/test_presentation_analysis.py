from agents.presentation_analysis import _build_body_categories


def test_body_categories_include_timestamped_video_evidence_by_analyzer() -> None:
    posture_period = {
        "start_time_s": 6.0,
        "end_time_s": 9.0,
        "start_timestamp": "00:06.00",
        "end_timestamp": "00:09.00",
    }
    gesture_event = {
        "start_time_s": 12.0,
        "end_time_s": 13.5,
        "start_timestamp": "00:12.00",
        "end_timestamp": "00:13.50",
        "description": "Hand moved near the face.",
    }
    movement_event = {
        "start_time_s": 15.0,
        "end_time_s": 16.0,
        "start_timestamp": "00:15.00",
        "end_timestamp": "00:16.00",
        "intensity": "moderate",
        "type": "movement",
        "description": "Moderate body movement occurred.",
    }
    head_event = {
        "start_time_s": 17.0,
        "end_time_s": 18.0,
        "start_timestamp": "00:17.00",
        "end_timestamp": "00:18.00",
        "type": "high_head_movement",
    }
    feedback = {
        "summary": {
            "posture": {
                "findings": [
                    {
                        "description": "Head remained angled downward.",
                        "metrics": {"periods_detail": [posture_period]},
                    }
                ]
            }
        },
        "priority_issues": [
            {
                "analyzer": "gestures",
                "description": "Repeated hand movement near the face.",
                "timing": {"events": [gesture_event]},
            }
        ],
    }
    analyzer_outputs = {
        "posture": {
            "posture_events": [
                {
                    **posture_period,
                    "description": "Shoulders were uneven.",
                }
            ]
        },
        "body_movement": {"movement_events": [movement_event]},
        "head_movement": {"movement_events": [head_event]},
    }

    categories = _build_body_categories(feedback, analyzer_outputs)

    assert categories["posture"]["evidence"] == [
        {
            "start_time_s": 6.0,
            "end_time_s": 9.0,
            "start_timestamp": "00:06.00",
            "end_timestamp": "00:09.00",
            "text": "Head remained angled downward.",
        },
        {
            "start_time_s": 6.0,
            "end_time_s": 9.0,
            "start_timestamp": "00:06.00",
            "end_timestamp": "00:09.00",
            "text": "Shoulders were uneven.",
        },
    ]
    assert categories["gestures"]["evidence"] == [
        {
            "start_time_s": 12.0,
            "end_time_s": 13.5,
            "start_timestamp": "00:12.00",
            "end_timestamp": "00:13.50",
            "text": "Hand moved near the face.",
        }
    ]
    assert categories["body_movement"]["evidence"] == [
        {
            "start_time_s": 15.0,
            "end_time_s": 16.0,
            "start_timestamp": "00:15.00",
            "end_timestamp": "00:16.00",
            "text": "Moderate body movement occurred.",
        }
    ]
    assert categories["head_movement"]["evidence"] == [
        {
            "start_time_s": 17.0,
            "end_time_s": 18.0,
            "start_timestamp": "00:17.00",
            "end_timestamp": "00:18.00",
            "text": "High head movement detected.",
        }
    ]


def test_body_categories_do_not_invent_video_evidence() -> None:
    categories = _build_body_categories({})

    assert categories["posture"]["evidence"] == []
    assert categories["gestures"]["evidence"] == []
    assert categories["body_movement"]["evidence"] == []
    assert categories["head_movement"]["evidence"] == []


def test_body_category_evidence_preserves_only_explicit_priority_metadata() -> None:
    critical_event = {
        "start_time_s": 8.0,
        "end_time_s": 10.0,
        "description": "Repeated hand movement near the face.",
    }
    ordinary_event = {
        "start_time_s": 12.0,
        "end_time_s": 13.0,
        "severity": "information",
        "description": "A brief hand movement occurred.",
    }
    critical_severity_event = {
        "start_time_s": 14.0,
        "end_time_s": 15.0,
        "severity": "critical",
        "description": "A critical gesture moment occurred.",
    }
    extreme_movement = {
        "start_time_s": 20.0,
        "end_time_s": 21.0,
    }
    feedback = {
        "gestures": {"gesture_events": [critical_event]},
        "priority_issues": [
            {
                "analyzer": "gestures",
                "priority": "high",
                "description": "Repeated hand movement near the face.",
                "timing": {"events": [critical_event]},
            }
        ]
    }
    analyzer_outputs = {
        "gestures": {
            "gesture_events": [critical_event, ordinary_event, critical_severity_event],
        },
        "body_movement": {
            "priority_issues": [
                {
                    "priority": "high",
                    "description": "Very high body displacement was detected.",
                    "timing": {"periods": [extreme_movement]},
                }
            ]
        },
    }

    categories = _build_body_categories(feedback, analyzer_outputs)

    assert categories["gestures"]["evidence"] == [
        {
            "start_time_s": 8.0,
            "end_time_s": 10.0,
            "start_timestamp": "",
            "end_timestamp": "",
            "text": "Repeated hand movement near the face.",
            "priority": "high",
        },
        {
            "start_time_s": 12.0,
            "end_time_s": 13.0,
            "start_timestamp": "",
            "end_timestamp": "",
            "text": "A brief hand movement occurred.",
        },
        {
            "start_time_s": 14.0,
            "end_time_s": 15.0,
            "start_timestamp": "",
            "end_timestamp": "",
            "text": "A critical gesture moment occurred.",
            "priority": "critical",
        },
    ]
    assert categories["body_movement"]["evidence"] == [
        {
            "start_time_s": 20.0,
            "end_time_s": 21.0,
            "start_timestamp": "",
            "end_timestamp": "",
            "text": "Very high body displacement was detected.",
            "priority": "high",
        }
    ]
