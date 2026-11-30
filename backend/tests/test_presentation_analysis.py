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
