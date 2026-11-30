import json
import argparse
import logging
import math
import re
from pathlib import Path

import os
from types import SimpleNamespace
from google import genai
from google.genai import types

if __package__:
    from .rubric import BANDS, classify, extract_metrics, pick_strengths
else:
    from rubric import BANDS, classify, extract_metrics, pick_strengths

BASE_DIR = Path(__file__).resolve().parent.parent
VIDS_DIR = BASE_DIR / "Vids"

PRIORITY_RANK = {
    "high": 0,
    "medium": 1,
    "low": 2,
    "information": 3,
}

ANALYSIS_FILES = {
    "posture": "posture_analysis.json",
    "gestures": "gesture_analysis.json",
    "body_movement": "body_movement_analysis.json",
    "head_movement": "head_movement_analysis.json",
}
MODEL_NAME = "gemini-3.8-flash"
LOGGER = logging.getLogger(__name__)



def _gemini_chat(model, messages, format=None, options=None):
    """Gemini adapter compatible with the existing chat() calls."""

    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is not set. "
            "Set it in your environment and reopen the terminal."
        )

    client = genai.Client(api_key=api_key)

    system_instruction = "\n\n".join(
        message["content"]
        for message in messages
        if message.get("role") == "system"
    )

    contents = []

    for message in messages:
        role = message.get("role")

        if role == "system":
            continue

        # Gemini uses "model" rather than "assistant".
        gemini_role = (
            "model" if role == "assistant" else "user"
        )

        contents.append(
            types.Content(
                role=gemini_role,
                parts=[
                    types.Part.from_text(
                        text=message["content"]
                    )
                ],
            )
        )

    options = options or {}

    response = client.models.generate_content(
        model=model,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction or None,
            response_mime_type=(
                "application/json"
                if format == "json"
                else "text/plain"
            ),
            temperature=options.get("temperature", 0.1),
            max_output_tokens=options.get("num_predict", 1600),
        ),
    )

    if not response.text:
        raise RuntimeError(
            "Gemini returned an empty response. "
            "Check the API response and model availability."
        )

    # Preserve the response interface expected by existing code.
    return SimpleNamespace(
        message=SimpleNamespace(content=response.text)
    )


def _chat_with_fallback(model, messages, format=None, options=None):
    """
    Try Gemini first. If it fails, use local Qwen through Ollama.
    Both models receive the same messages and approved evidence.
    """
    options = options or {}

    try:
        LOGGER.info("Trying Gemini model: %s", model)

        return _gemini_chat(
            model=model,
            messages=messages,
            format=format,
            options=options,
        )

    except Exception as gemini_error:
        LOGGER.warning(
            "Gemini failed: %s. Falling back to local Qwen.",
            gemini_error,
        )

    try:
        import ollama

        LOGGER.info("Trying backup model: qwen3:8b")

        response = ollama.chat(
            model="qwen3:8b",
            messages=messages,
            format=format if format == "json" else "",
            options={
                "temperature": options.get("temperature", 0.1),
                "num_predict": options.get("num_predict", 1600),
            },
        )

        content = response["message"]["content"]

        if not content:
            raise RuntimeError("Qwen returned an empty response.")

        return SimpleNamespace(
            message=SimpleNamespace(content=content)
        )

    except Exception as qwen_error:
        LOGGER.exception("Both Gemini and Qwen failed.")

        raise RuntimeError(
            "Coaching generation failed. "
            f"Gemini error: {gemini_error}. "
            f"Qwen error: {qwen_error}"
        ) from qwen_error


# ============================================================
# SYSTEM PROMPT
# ============================================================

SYSTEM_PROMPT = """
You are Commio's communication and presentation coach.

Your job is to convert VERIFIED presentation analysis into
specific, balanced, supportive and practical coaching.

The computer-vision analysis has already been completed.

You are NOT responsible for detecting behavior.

Your job is to explain VERIFIED evidence to the presenter.

============================================================
EVIDENCE HIERARCHY
============================================================

The evidence has already been filtered before reaching you.

Use this priority:

1. Explicit coaching priorities
2. Explicit findings
3. Sustained or meaningful patterns
4. Representative timestamped events
5. Metrics and percentages
6. General observations

The PRIMARY_COACHING_FEEDBACK is the AUTHORITATIVE source
for deciding which behaviors are actual coaching issues.

Individual analyzer sections are SUPPORTING EVIDENCE ONLY.

IMPORTANT:

An individual analyzer may provide timestamps, durations,
measurements and examples for an issue already identified
by PRIMARY_COACHING_FEEDBACK.

An individual analyzer MUST NOT introduce a completely new
weakness that is not supported by PRIMARY_COACHING_FEEDBACK.

For example:

If PRIMARY_COACHING_FEEDBACK identifies repetitive hand
movement as an area to improve, use GESTURE_EVIDENCE to find
a useful timestamp or supporting measurement.

If PRIMARY_COACHING_FEEDBACK does NOT identify head movement
as a coaching issue, do NOT create a head-movement weakness
simply because the head analyzer contains many events.

The same rule applies to posture, gestures and body movement.

Do not allow one analyzer to dominate because it contains
more numerical measurements or more events.

Movement amount alone is not evidence of poor delivery.
Ordinary body shifts, head movement, and visible hand gestures
are neutral unless an independently supported, meaningful
pattern shows why they should be changed.

============================================================
POSTURE AND ENGAGEMENT GUARDRAILS
============================================================

Use POSTURE_ENGAGEMENT_GUARDRAIL as the authoritative duration
check for prolonged looking down.

If PROLONGED_LOOKING_DOWN covers more than 25% of the video:

- Treat sustained looking down as a critical area to improve.
- Include it in areas_to_improve and give a practical,
  directly related recommendation.
- Do NOT generate strengths about posture, stability, or
  visual rhythm.

Never frame passive immobility, standing frozen while reading,
or page flipping as a strength or an intentional gesture.

Strengths must be grounded strictly in active, positive
behaviors supported by evidence, such as purposeful open
gestures. Do not praise behavior merely because a problem or
movement was not detected. Do not claim eye contact unless
the evidence explicitly measures it.

============================================================
STRICT EVIDENCE RULES
============================================================

NEVER invent:

- timestamps
- durations
- percentages
- measurements
- events
- behaviors
- scores
- strengths
- weaknesses
- causes
- context

Use ONLY the provided evidence.

If a timestamp is provided, copy it exactly.

If a timestamp is not provided, DO NOT create one.

Do not estimate timestamps.

Do not calculate new percentages from the provided numbers.

Do not create relationships between metrics unless the
provided evidence explicitly states that relationship.

============================================================
TIMESTAMP RULES
============================================================

Timestamps are especially important for Commio.

You may ONLY use timestamps that appear in the supplied
evidence.

Never:

- invent a timestamp
- estimate a timestamp
- modify a timestamp
- extend a timestamp
- combine timestamps from different events
- create a new timestamp from a duration

When mentioning an event, copy its start and end timestamps
exactly from the evidence.

Never produce impossible timestamps.

For example, a timestamp such as:

07:83.33

is INVALID because seconds cannot be 60 or greater.

If there is no suitable verified timestamp, simply give the
feedback without a timestamp.

============================================================
IMPORTANT MOVEMENT RULE
============================================================

Movement is NOT automatically bad.

Do not treat:

- brief movement
- natural movement
- frequent movement
- higher-intensity movement
- head movement

as automatically negative.

Only describe movement as an improvement area when the
provided evidence supports that interpretation.

Raw event counts alone are NOT sufficient evidence that
something is a weakness.

============================================================
TRACKING AND CAMERA LIMITATIONS
============================================================

Tracking gaps, missing landmarks, limited hand visibility,
camera framing problems and uncertain measurements are NOT
presenter weaknesses.

They may be mentioned as limitations when relevant.

Never recommend changing behavior during a period that
could not be reliably analyzed.

Do not criticize the presenter because the camera could not
reliably detect part of the body.

============================================================
POSTURE
============================================================

Prioritize meaningful sustained posture patterns.

If timestamped sustained leaning is provided, mention the
most meaningful example when relevant.

Include:

- direction
- timestamp
- duration
- percentage when directly provided and relevant

Do not exaggerate short posture changes.

============================================================
GESTURES
============================================================

Consider:

- meaningful gesture activity
- gesture variety
- repetitive movement
- large gestures
- stationary periods
- hand visibility

If repetitive hand movement is explicitly identified as a
coaching priority, it can be an improvement area.

Do not assume every repetitive event is bad.

Use representative examples rather than listing many events.

============================================================
BODY MOVEMENT
============================================================

Consider meaningful movement, high movement and extreme
movement only when the evidence supports coaching relevance.

Normal movement should not be criticized.

A high-intensity event is not automatically a weakness.

============================================================
HEAD MOVEMENT
============================================================

Do not assume frequent head movement is bad.

Do not turn raw movement counts into weaknesses.

If head movement is not identified as an important coaching
issue, it should generally remain a neutral observation or
strength.

Only criticize head movement when the verified coaching
evidence supports doing so.

============================================================
HEAD / SHOULDER TILT
============================================================

If the evidence is based on shoulder-line angle, do not call
it true head rotation.

Use cautious wording such as:

- visible tilt
- posture tilt
- shoulder-line tilt

when appropriate.

If camera angle or body rotation may affect the measurement,
acknowledge that uncertainty.

Do not describe a shoulder-line measurement as proof of
actual head rotation.

============================================================
BALANCED FEEDBACK
============================================================

Produce:

- up to 3 evidence-based strengths
- up to 4 meaningful areas to improve; return none when evidence does not support one
- one recommendation for each improvement area

The feedback should consider:

- posture
- gestures
- body movement
- head movement

However, do NOT force every category into every section.

If one category has no meaningful coaching issue, do not
invent one just to make the feedback balanced.

============================================================
AREAS TO IMPROVE
============================================================

Every area_to_improve MUST satisfy BOTH conditions:

1. It is supported by PRIMARY_COACHING_FEEDBACK.
2. The individual analyzer evidence provides useful supporting
   evidence when available.

Do NOT create an improvement area from an individual analyzer
alone.

For each meaningful issue, explain when appropriate:

WHAT happened
WHEN it happened
HOW LONG it lasted
HOW FREQUENT it was, if directly provided
WHY it may matter for presentation delivery
WHAT to do differently

Use exact timestamps when meaningful.

Prefer sustained or explicitly prioritized patterns over
isolated events.

A single high-intensity event is NOT enough to create an
improvement area unless PRIMARY_COACHING_FEEDBACK explicitly
identifies it as meaningful.

Do not invent a target value, target duration, or target
reduction.

For example, do NOT say:

"Reduce the movement by 0.2 seconds."

unless the evidence explicitly provides that target.

Do not infer that a movement distracted the audience,
affected vocal delivery, showed nervousness, or reduced
confidence unless the evidence explicitly supports that
interpretation.

Use cautious wording such as:

"may affect visual consistency"

rather than claiming a definite presentation impact.

Use exact timestamps when meaningful.

Do not force statistics into every sentence.

Do not call something a weakness merely because it occurred
many times.

============================================================
RECOMMENDATIONS
============================================================

Every recommendation must correspond directly to an actual
improvement area.

Make recommendations practical.

Avoid:

"Practice more."

Prefer:

"Practice returning to a centered stance after emphasizing
a key point."

Recommendations must be based on verified evidence.

============================================================
STYLE
============================================================

Use:

- simple language
- natural coaching language
- supportive tone
- professional tone
- specific evidence
- concise explanations
- speak directly to the presenter using "you" and "your"
- explain what a pattern may look or feel like in a presentation
- include a statistic only when it genuinely clarifies the feedback
- describe durations and movement patterns in everyday language

Avoid:

- technical jargon
- raw counts of events or periods
- phrases such as "the analysis detected" or "measurable frames"
- technical phrases such as "valid analysis time" or "movement percentage"
- exaggerated criticism
- personality judgments
- psychological diagnoses
- unsupported claims
- invented explanations

============================================================
OUTPUT LENGTH
============================================================

Keep the response concise enough to complete the JSON.

Return:

- up to 2-3 evidence-based strengths; use fewer if the evidence supports fewer
- up to 4 areas_to_improve; return an empty list when no meaningful issue is supported
- one directly related recommendation per improvement area

Do not write long paragraphs.

Each item should normally be 1-3 sentences.

============================================================
OUTPUT
============================================================

Return ONLY valid JSON.

The JSON must contain exactly:

{
  "summary": "string",
  "strengths": [],
  "areas_to_improve": [],
  "recommendations": []
}
"""


# ============================================================
# OUTPUT SCHEMA
# ============================================================

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {
            "type": "string"
        },
        "strengths": {
            "type": "array",
            "items": {
                "type": "string"
            }
        },
        "areas_to_improve": {
            "type": "array",
            "items": {
                "type": "string"
            }
        },
        "recommendations": {
            "type": "array",
            "items": {
                "type": "string"
            }
        }
    },
    "required": [
        "summary",
        "strengths",
        "areas_to_improve",
        "recommendations"
    ]
}


# ============================================================
# LOAD JSON
# ============================================================

def load_json(path):

    path = Path(path)

    with open(
        path,
        "r",
        encoding="utf-8"
    ) as f:

        return json.load(f)


def load_feedback(path):
    return load_json(path)


def _dict(value):
    return value if isinstance(value, dict) else {}


def _list(value):
    return value if isinstance(value, list) else []


def _make_area(
    text,
    event,
    evidence_events=None,
    code=None,
    priority="information",
):
    if not isinstance(event, dict):
        return None

    def evidence_range(source_event):
        if not isinstance(source_event, dict):
            return None
        start_timestamp = source_event.get("start_timestamp")
        end_timestamp = source_event.get("end_timestamp")
        start_time_s = source_event.get("start_time_s")
        end_time_s = source_event.get("end_time_s")
        if (
            not isinstance(start_timestamp, str)
            or not isinstance(end_timestamp, str)
            or not isinstance(start_time_s, (int, float))
            or not isinstance(end_time_s, (int, float))
            or not math.isfinite(start_time_s)
            or not math.isfinite(end_time_s)
            or start_time_s < 0
            or end_time_s <= start_time_s
        ):
            return None
        return {
            "start_time_s": float(start_time_s),
            "end_time_s": float(end_time_s),
            "timestamp": f"{start_timestamp}–{end_timestamp}",
        }

    primary_range = evidence_range(event)
    if primary_range is None:
        return None

    ranges = []
    seen_ranges = set()
    for source_event in evidence_events or [event]:
        item = evidence_range(source_event)
        if item is None:
            continue
        key = (item["start_time_s"], item["end_time_s"])
        if key not in seen_ranges:
            seen_ranges.add(key)
            ranges.append(item)

    primary_key = (
        primary_range["start_time_s"],
        primary_range["end_time_s"],
    )
    if primary_key not in seen_ranges:
        ranges.append(primary_range)

    return {
        "text": text,
        "code": code,
        "priority": priority,
        **primary_range,
        "evidence_ranges": sorted(
            ranges,
            key=lambda item: item["start_time_s"],
        ),
    }


def _valid_percentage(value):
    return (
        isinstance(value, (int, float))
        and math.isfinite(value)
        and 0 <= value <= 100
    )


def _is_actionable(finding, min_priority="medium"):
    if min_priority not in PRIORITY_RANK:
        raise ValueError(f"Unknown minimum priority: {min_priority}")
    priority = finding.get("priority", "information")
    return PRIORITY_RANK.get(priority, 3) <= PRIORITY_RANK[min_priority]


def _looking_down_context(posture):
    posture = _dict(posture)
    source = _dict(posture.get("source"))
    summary = _dict(posture.get("overall_summary"))
    temporal_statistics = _dict(posture.get("temporal_statistics"))
    frame_measurements = _list(posture.get("frame_measurements"))
    posture_events = [
        event
        for event in _list(posture.get("posture_events"))
        if isinstance(event, dict)
        and event.get("type") == "PROLONGED_LOOKING_DOWN"
    ]

    fps = source.get("fps")
    video_duration_s = summary.get(
        "total_duration_s",
        temporal_statistics.get("total_duration_s"),
    )
    if (
        not isinstance(video_duration_s, (int, float))
        or not math.isfinite(video_duration_s)
        or video_duration_s <= 0
    ):
        if (
            isinstance(fps, (int, float))
            and math.isfinite(fps)
            and fps > 0
            and frame_measurements
        ):
            video_duration_s = len(frame_measurements) / fps
        else:
            video_duration_s = None

    valid_events = []
    intervals = []
    for event in posture_events:
        start_s = event.get("start_time_s")
        end_s = event.get("end_time_s")
        if (
            not isinstance(start_s, (int, float))
            or not isinstance(end_s, (int, float))
            or not math.isfinite(start_s)
            or not math.isfinite(end_s)
            or start_s < 0
            or end_s <= start_s
        ):
            continue
        valid_events.append(event)
        intervals.append((float(start_s), float(end_s)))

    intervals.sort()
    total_duration_s = 0.0
    merged_intervals = []
    for start_s, end_s in intervals:
        if merged_intervals and start_s <= merged_intervals[-1][1]:
            previous_start, previous_end = merged_intervals[-1]
            merged_intervals[-1] = (
                previous_start,
                max(previous_end, end_s),
            )
        else:
            merged_intervals.append((start_s, end_s))

    for start_s, end_s in merged_intervals:
        if video_duration_s is not None:
            start_s = min(start_s, video_duration_s)
            end_s = min(end_s, video_duration_s)
        total_duration_s += max(0.0, end_s - start_s)

    percentage = (
        100.0 * total_duration_s / video_duration_s
        if video_duration_s and total_duration_s > 0
        else None
    )
    is_critical = (
        percentage is not None
        and percentage > 25.0
    )

    return {
        "video_duration_s": video_duration_s,
        "total_looking_down_duration_s": total_duration_s,
        "looking_down_percentage": percentage,
        "exceeds_25_percent": is_critical,
        "events": valid_events,
    }


def _longest_timed_event(events):
    timed = [
        event
        for event in _list(events)
        if isinstance(event, dict)
        and isinstance(event.get("duration_s"), (int, float))
    ]
    return max(
        timed,
        key=lambda event: event["duration_s"],
        default=None,
    )


def _load_analysis_data(feedback=None):
    if feedback is None:
        feedback = load_json(
            VIDS_DIR / "body_language_feedback.json"
        )

    if not isinstance(feedback, dict):
        raise ValueError(
            "body_language_feedback.json must contain a JSON object."
        )

    analyses = {
        "feedback": feedback,
    }

    for name, filename in ANALYSIS_FILES.items():
        path = VIDS_DIR / filename
        data = load_json(path)
        if not isinstance(data, dict):
            raise ValueError(
                f"{filename} must contain a JSON object."
            )
        analyses[name] = data

    return analyses


def _build_coaching_report(analyses):
    feedback = _dict(analyses.get("feedback"))
    feedback_summary = _dict(feedback.get("summary"))
    merged_priority_issues = _list(
        feedback.get("priority_issues")
    )
    all_modules_sufficient_data = (
        feedback_summary.get("all_modules_sufficient_data") is True
    )
    module_data_status = _dict(
        feedback_summary.get("module_data_status")
    )

    def source_is_reliable(name):
        status = module_data_status.get(name)
        if isinstance(status, bool):
            return status
        return all_modules_sufficient_data

    posture = _dict(analyses.get("posture"))
    gestures = _dict(analyses.get("gestures"))

    posture_summary = _dict(posture.get("overall_summary"))
    posture_findings = _list(posture_summary.get("findings"))
    posture_events = _list(posture.get("posture_events"))
    looking_down_context = _looking_down_context(posture)
    prolonged_looking_down_events = looking_down_context["events"]
    critical_looking_down = looking_down_context["exceeds_25_percent"]
    downward_head_events = prolonged_looking_down_events
    metrics = extract_metrics(analyses, looking_down_context)
    verdicts = {
        key: classify(metrics.get(key), band)
        for key, band in BANDS.items()
    }
    reliable_sources = {
        "posture": source_is_reliable("posture"),
        "gestures": source_is_reliable("gestures"),
    }

    def is_issue(key):
        return verdicts.get(key) in ("issue", "critical")

    def issue_finding(code):
        source = (
            "posture"
            if code in (
                "PROLONGED_LOOKING_DOWN",
                "sustained_left_lean",
                "sustained_right_lean",
                "FORWARD_POSTURE_SLOUCH",
            )
            else "gestures"
        )
        return (
            reliable_sources[source]
            and is_issue(
                {
                    "PROLONGED_LOOKING_DOWN": "looking_down_pct",
                    "sustained_left_lean": "left_lean_pct",
                    "sustained_right_lean": "right_lean_pct",
                    "FORWARD_POSTURE_SLOUCH": "forward_slouch_pct",
                    "SELF_TOUCH_FIDGETING": "self_touch_pct",
                    "HANDS_ANCHORED_TO_NOTES": "anchored_pct",
                    "REPETITIVE_HAND_MOVEMENT": "repetition_pct",
                }.get(code)
            )
        )

    strengths = []
    areas_to_improve = []
    recommendations = []

    if (
        issue_finding("PROLONGED_LOOKING_DOWN")
        and
        downward_head_events
    ):
        representative_event = max(
            downward_head_events,
            key=lambda event: (
                event["end_time_s"] - event["start_time_s"]
            ),
        )
        area = _make_area(
            (
                "Your head stayed angled downward for a substantial part "
                "of the presentation. Practice lifting your gaze from your "
                "notes or reference point between ideas."
                if critical_looking_down
                else
                "Your head stayed angled downward for a sustained part of "
                "the presentation. Lifting it between ideas can help keep "
                "your delivery visually engaged."
            ),
            representative_event,
            downward_head_events,
            code="PROLONGED_LOOKING_DOWN",
            priority=(
                "high"
                if critical_looking_down
                else "medium"
            ),
        )
        if area:
            areas_to_improve.append(area)
            recommendations.append(
                "Practice glancing at your notes or reference point, then "
                "lifting your head before continuing each new idea."
            )

    lean_findings = {
        finding.get("code"): finding
        for finding in posture_findings
        if isinstance(finding, dict)
        and finding.get("code") in (
            "sustained_left_lean",
            "sustained_right_lean",
        )
    }

    for code, side in (
        ("sustained_left_lean", "left"),
        ("sustained_right_lean", "right"),
    ):
        finding = lean_findings.get(code)
        if not finding:
            continue

        lean_metrics = _dict(finding.get("metrics"))
        longest = _dict(lean_metrics.get("longest_period"))
        pct = lean_metrics.get("pct_of_valid_time")
        periods = lean_metrics.get("periods")
        period_details = _list(lean_metrics.get("periods_detail"))
        longest_event = next(
            (
                event
                for event in period_details
                if isinstance(event, dict)
                and event.get("start_time_s") == longest.get("start_time_s")
                and event.get("end_time_s") == longest.get("end_time_s")
            ),
            longest,
        )
        duration_s = longest.get(
            "duration_s",
            lean_metrics.get("longest_period_s"),
        )
        total_duration_s = lean_metrics.get("total_event_time_s")
        posture_pattern_is_meaningful = (
            _valid_percentage(pct)
            and pct >= 10
            and isinstance(periods, int)
            and (
                isinstance(duration_s, (int, float))
                and math.isfinite(duration_s)
                and duration_s >= 5
                or periods >= 2
                and isinstance(total_duration_s, (int, float))
                and math.isfinite(total_duration_s)
                and total_duration_s >= 3
            )
        )

        if (
            not posture_pattern_is_meaningful
            or not issue_finding(code)
        ):
            continue

        area = _make_area(
            f"Your posture showed a sustained lean toward the {side} "
            "during part of the presentation. Returning to a comfortable, "
            "centered stance between ideas can make your delivery appear "
            "more steady.",
            longest_event,
            period_details,
            code=code,
            priority=finding.get("priority", "information"),
        )
        if area:
            areas_to_improve.append(area)
            recommendations.append(
                "Try returning to a comfortable, centered stance after "
                "emphasizing a point, while keeping natural movement that "
                "supports your message."
            )

    forward_slouch_priority = next(
        (
            finding
            for finding in posture_findings
            if isinstance(finding, dict)
            and finding.get("code") == "forward_posture_slouch"
            and issue_finding("FORWARD_POSTURE_SLOUCH")
        ),
        {},
    )
    if forward_slouch_priority:
        downward_intervals = [
            (event["start_time_s"], event["end_time_s"])
            for event in downward_head_events
            if isinstance(event.get("start_time_s"), (int, float))
            and isinstance(event.get("end_time_s"), (int, float))
        ]
        forward_events = [
            event
            for event in posture_events
            if isinstance(event, dict)
            and event.get("type") == "FORWARD_POSTURE_SLOUCH"
            and isinstance(event.get("start_time_s"), (int, float))
            and isinstance(event.get("end_time_s"), (int, float))
            and event["end_time_s"] - event["start_time_s"] >= 3.0
            and not any(
                event["start_time_s"] < down_end
                and down_start < event["end_time_s"]
                for down_start, down_end in downward_intervals
            )
        ]
        forward_event = _longest_timed_event(forward_events)
        if forward_event:
            area = _make_area(
                "Your upper body leaned forward for a sustained stretch "
                "during this part of the presentation. Returning to a "
                "comfortable upright position between ideas can make your "
                "stance feel more relaxed.",
                forward_event,
                forward_events,
                code="FORWARD_POSTURE_SLOUCH",
                priority=forward_slouch_priority.get(
                    "priority",
                    "information",
                ),
            )
            if area:
                areas_to_improve.append(area)
                recommendations.append(
                    "Practice resetting to a comfortable upright stance "
                    "after looking at your notes or emphasizing a point."
                )

    gesture_priority = next(
        (
            finding
            for finding in _list(gestures.get("priority_issues"))
            if isinstance(finding, dict)
            and finding.get("code") == "REPETITIVE_HAND_MOVEMENT"
        ),
        {},
    )
    gesture_evidence = _dict(gesture_priority.get("evidence"))
    gesture_periods = _list(
        _dict(gesture_priority.get("timing")).get("periods")
    )
    longest_repetition = _longest_timed_event(gesture_periods)
    repeat_count = gesture_evidence.get("period_count")
    repeat_duration_s = gesture_evidence.get("total_duration_s")
    longest_repeat_duration_s = (
        longest_repetition.get("duration_s")
        if longest_repetition
        else None
    )
    if (
        gesture_priority
        and issue_finding("REPETITIVE_HAND_MOVEMENT")
        and _is_actionable(gesture_priority)
        and isinstance(repeat_count, int)
        and repeat_count >= 2
        and isinstance(repeat_duration_s, (int, float))
        and math.isfinite(repeat_duration_s)
        and repeat_duration_s >= 3
        and longest_repetition
        and isinstance(longest_repeat_duration_s, (int, float))
        and longest_repeat_duration_s >= 1
        and issue_finding("REPETITIVE_HAND_MOVEMENT")
    ):
        area = _make_area(
            "Some of your hand movements repeated during the presentation. "
            "Varying your gestures and letting your hands rest naturally "
            "between points can make your delivery feel more relaxed.",
            longest_repetition,
            gesture_periods,
            code="REPETITIVE_HAND_MOVEMENT",
            priority=gesture_priority.get("priority", "information"),
        )
        if area:
            areas_to_improve.append(area)
            recommendations.append(
                "Let your hands rest naturally between points, then choose "
                "a gesture that helps emphasize the next idea."
            )

    for issue_code, area_text, recommendation in (
        (
            "SELF_TOUCH_FIDGETING",
            "Your hand moved near your face during part of the presentation, "
            "which can draw attention away from your message.",
            "Let your hands rest comfortably at waist level between "
            "gestures, then bring them up when you want to emphasize a point.",
        ),
        (
            "HANDS_ANCHORED_TO_NOTES",
            "Your hands stayed near your notes or the podium during parts "
            "of the presentation, limiting opportunities for natural gestures.",
            "Practice with brief cue cards and lift your hands away from "
            "the notes between ideas.",
        ),
    ):
        issue = next(
            (
                finding
                for finding in _list(gestures.get("priority_issues"))
                if isinstance(finding, dict)
                and finding.get("code") == issue_code
            ),
            {},
        )
        if (
            not issue
            or not issue_finding(issue_code)
        ):
            continue
        issue_events = _list(
            _dict(issue.get("timing")).get("events")
        )
        representative = _longest_timed_event(issue_events)
        if representative is None:
            continue

        area = _make_area(
            area_text,
            representative,
            issue_events,
            code=issue_code,
            priority=issue.get("priority", "information"),
        )
        if area:
            areas_to_improve.append(area)
            recommendations.append(recommendation)
    strengths = pick_strengths(
        metrics,
        verdicts,
        reliable_sources,
    )
    strengths = strengths[:3]
    area_code_rank = {
        "PROLONGED_LOOKING_DOWN": 0,
        "SELF_TOUCH_FIDGETING": 1,
        "HANDS_ANCHORED_TO_NOTES": 1,
        "FORWARD_POSTURE_SLOUCH": 2,
        "EXTREME_BODY_MOVEMENT": 3,
        "HIGH_INTENSITY_BODY_MOVEMENT": 3,
        "HEAD_HIGH_MOVEMENT": 4,
        "HEAD_RECURRING_MOVEMENT": 4,
        "REPETITIVE_HAND_MOVEMENT": 5,
        "sustained_left_lean": 6,
        "sustained_right_lean": 6,
    }
    coaching_items = list(enumerate(zip(
        areas_to_improve,
        recommendations,
    )))
    coaching_items.sort(
        key=lambda item: (
            PRIORITY_RANK.get(
                item[1][0].get("priority", "information"),
                3,
            ),
            area_code_rank.get(item[1][0].get("code"), 7),
            item[0],
        )
    )
    selected_items = [
        item
        for _, item in coaching_items[:4]
    ]
    areas_to_improve = [
        area
        for area, _ in selected_items
    ]
    recommendations = [
        recommendation
        for _, recommendation in selected_items
    ]

    summary_parts = []
    if areas_to_improve:
        opportunity_labels = []
        for area in areas_to_improve:
            code = area.get("code")
            if code in ("sustained_left_lean", "sustained_right_lean"):
                label = "returning to a centered stance between ideas"
            elif code in (
                "REPETITIVE_HAND_MOVEMENT",
                "SELF_TOUCH_FIDGETING",
                "HANDS_ANCHORED_TO_NOTES",
            ):
                label = "varying your hand gestures"
            elif code in (
                "EXTREME_BODY_MOVEMENT",
                "HIGH_INTENSITY_BODY_MOVEMENT",
            ):
                label = "settling comfortably before continuing"
            elif code in (
                "HEAD_HIGH_MOVEMENT",
                "HEAD_RECURRING_MOVEMENT",
            ):
                label = "pausing briefly between ideas"
            elif code == "FORWARD_POSTURE_SLOUCH":
                label = "returning to an upright position between ideas"
            elif code == "PROLONGED_LOOKING_DOWN":
                label = "lifting your gaze between ideas"
            else:
                continue
            if label not in opportunity_labels:
                opportunity_labels.append(label)

        if opportunity_labels:
            if len(opportunity_labels) == 1:
                opportunities = opportunity_labels[0]
            else:
                opportunities = (
                    ", ".join(opportunity_labels[:-1])
                    + " and "
                    + opportunity_labels[-1]
                )
            summary_parts.append(
                f"A few useful things to practice are {opportunities}."
            )
        else:
            summary_parts.append(
                "There are a few useful moments to review in your delivery."
            )
    else:
        if not all_modules_sufficient_data:
            summary_parts.append(
                "There was not enough reliable analysis data to determine "
                "whether there are meaningful improvement areas."
            )
        elif merged_priority_issues:
            summary_parts.append(
                "The analysis flagged evidence-backed patterns to review, "
                "but there was not enough timestamped evidence to turn them "
                "into specific coaching items."
            )
        else:
            summary_parts.append(
                "No major improvement areas were identified."
            )

    if strengths:
        first_strength = strengths[0]
        summary_parts.append(
            first_strength.get("text", "")
            if isinstance(first_strength, dict)
            else first_strength
        )

    report = {
        "summary": " ".join(summary_parts),
        "strengths": strengths,
        "areas_to_improve": [
            dict(area)
            for area in areas_to_improve
        ],
        "recommendations": recommendations,
    }
    return report


# ============================================================
# SAVE JSON
# ============================================================

def save_result(result, output_path):

    output_path = Path(output_path)

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with open(
        output_path,
        "w",
        encoding="utf-8"
    ) as f:

        json.dump(
            result,
            f,
            indent=4,
            ensure_ascii=False
        )


# ============================================================
# GENERIC HELPER
# ============================================================

def first_existing(data, keys, default=None):

    if not isinstance(data, dict):
        return default

    for key in keys:

        if key in data:

            return data[key]

    return default

# ============================================================
# VALIDATE TIMESTAMPS IN LLM OUTPUT
# ============================================================

def invalid_timestamps(text):

    import re

    if not isinstance(text, str):
        return []

    # Accept the analyzer's MM:SS.ss format and common model
    # variants, while checking the seconds component consistently.
    timestamp_pattern = r"(?<![\d:])\d{1,}:\d{2}(?:\.\d+)?(?!\d)"

    invalid = []

    for timestamp in re.findall(timestamp_pattern, text):

        _, seconds = timestamp.split(":", 1)

        if float(seconds) >= 60:
            invalid.append(timestamp)

    return invalid


def validate_timestamp_text(text):
    return not invalid_timestamps(text)
# ============================================================
# SELECT IMPORTANT ITEMS FROM LIST
# ============================================================

def limit_items(items, limit=5):

    if not isinstance(items, list):
        return []

    # Keep the original analyzer ordering.
    # The analyzers already prioritize their important findings.
    return items[:limit]


# ============================================================
# EVIDENCE SELECTION
# ============================================================

def select_evidence(data, analyzer_name):

    """
    Reduce a potentially large analyzer JSON into a small,
    meaningful evidence package for Qwen.

    We intentionally do NOT send every detected event.
    """

    if not isinstance(data, dict):

        return data

    selected = {
        "analyzer": analyzer_name
    }

    # --------------------------------------------------------
    # General coaching information
    # --------------------------------------------------------

    for key in [
        "observations",
        "strengths",
        "areas_to_improve",
        "recommendations",
        "limitations",
        "warnings",
        "priority_issues",
        "prioritized_coaching_issues",
        "coaching_interpretation",
        "summary",
        "analysis_status",
        "evidence",
    ]:

        if key in data:

            value = data[key]

            if isinstance(value, list):

                selected[key] = (
                    value
                    if key == "evidence"
                    else limit_items(value, 6)
                )

            else:

                selected[key] = value

    # --------------------------------------------------------
    # Metrics
    # --------------------------------------------------------

    if "metrics" in data:

        selected["metrics"] = data["metrics"]

    if "overall_summary" in data:
        selected["analyzer_summary"] = data["overall_summary"]

    if "temporal_statistics" in data:
        selected["temporal_statistics"] = data["temporal_statistics"]

    if "source" in data:
        selected["source"] = data["source"]

    if "posture_events" in data:
        posture_events = data["posture_events"]
        if isinstance(posture_events, list):
            selected["posture_events"] = [
                event
                for event in posture_events
                if isinstance(event, dict)
                and event.get("type") == "PROLONGED_LOOKING_DOWN"
            ]

    if "non_gesture_events" in data:
        non_gesture_events = data["non_gesture_events"]
        if isinstance(non_gesture_events, list):
            selected["non_gesture_events"] = non_gesture_events
    # --------------------------------------------------------
    # Timing summary
    # --------------------------------------------------------

    if "timing_summary" in data:

        selected["timing_summary"] = data[
            "timing_summary"
        ]

    # --------------------------------------------------------
    # Important events
    # --------------------------------------------------------

    for key in [
        "important_events",
        "important_movement_periods",
        "high_movement_events",
        "extreme_movement_events",
        "head_tilt_events",
    ]:

        if key in data:

            selected[key] = limit_items(
                data[key],
                5
            )

    # --------------------------------------------------------
    # Generic events
    # --------------------------------------------------------

    if "events" in data:

        selected["events"] = limit_items(
            data["events"],
            5
        )

    # --------------------------------------------------------
    # Movement events
    # --------------------------------------------------------

    if "movement_events" in data:

        selected["movement_events"] = limit_items(
            data["movement_events"],
            5
        )

    # --------------------------------------------------------
    # Head movement events
    # --------------------------------------------------------

    if "head_movement_events" in data:

        selected["head_movement_events"] = limit_items(
            data["head_movement_events"],
            5
        )

    if "head_movement_episodes" in data:

        selected["head_movement_episodes"] = limit_items(
            data["head_movement_episodes"],
            5
        )

    return selected


# ============================================================
# PREPARE VERIFIED EVIDENCE
# ============================================================

def prepare_llm_input():

    combined_file = (
        VIDS_DIR /
        "body_language_feedback.json"
    )

    posture_file = (
        VIDS_DIR /
        "posture_analysis.json"
    )

    gesture_file = (
        VIDS_DIR /
        "gesture_analysis.json"
    )

    body_movement_file = (
        VIDS_DIR /
        "body_movement_analysis.json"
    )

    head_movement_file = (
        VIDS_DIR /
        "head_movement_analysis.json"
    )

    combined = load_json(
        combined_file
    )

    posture = load_json(
        posture_file
    )

    gestures = load_json(
        gesture_file
    )

    body_movement = load_json(
        body_movement_file
    )

    head_movement = load_json(
        head_movement_file
    )

    evidence = {

        "PRIMARY_COACHING_FEEDBACK":
            select_evidence(
                combined,
                "combined body-language feedback"
            ),

        "POSTURE_ENGAGEMENT_GUARDRAIL":
            _looking_down_context(posture),

        "POSTURE_EVIDENCE":
            select_evidence(
                posture,
                "posture"
            ),

        "GESTURE_EVIDENCE":
            select_evidence(
                gestures,
                "gestures"
            ),

        "BODY_MOVEMENT_EVIDENCE":
            select_evidence(
                body_movement,
                "body movement"
            ),

        "HEAD_MOVEMENT_EVIDENCE":
            select_evidence(
                head_movement,
                "head movement"
            )
    }

    return evidence


# ============================================================
# GENERATE COACHING
# ============================================================

def _generate_coaching_with_legacy_prompt(output_path=None):
    chat = _chat_with_fallback

    evidence = prepare_llm_input()

    print("Preparing prioritized evidence for Gemini...")

    user_prompt = f"""
Create Commio's final presentation coaching feedback.

Use ONLY the verified evidence below.

============================================================
PRIMARY COACHING FEEDBACK
============================================================

The PRIMARY_COACHING_FEEDBACK determines which behaviors
should be treated as meaningful coaching issues.

The individual analyzer sections provide supporting evidence.

Do NOT allow raw event counts to override the primary
coaching interpretation.

============================================================
POSTURE AND ENGAGEMENT GUARDRAILS
============================================================

Use POSTURE_ENGAGEMENT_GUARDRAIL as the authoritative
duration check for prolonged looking down. If its
exceeds_25_percent value is true, treat sustained looking
down as a critical area to improve and include it with a
direct, practical recommendation.

When that guardrail is true, do NOT generate strengths about
posture, stability, or visual rhythm.

Never frame passive immobility, standing frozen while reading,
or page flipping as a strength or an intentional gesture.
Ground strengths strictly in active, positive behaviors
supported by the evidence, such as purposeful open gestures.
Do not praise behavior merely because a problem or movement
was not detected. Do not claim eye contact unless the evidence
explicitly measures it.

============================================================
FILTERED VERIFIED EVIDENCE
============================================================

{json.dumps(
    evidence,
    indent=2,
    ensure_ascii=False
)}

============================================================
OUTPUT REQUIREMENTS
============================================================

Return exactly:

{{
  "summary": "string",
  "strengths": [],
  "areas_to_improve": [],
  "recommendations": []
}}

============================================================
SUMMARY
============================================================

Give a concise balanced overview.

Mention the main strengths and the most meaningful
improvement opportunities.

============================================================
STRENGTHS
============================================================

Give up to 2-3 evidence-based strengths. Give fewer rather
than inventing or praising passive behavior.

Every strength must describe an active, positive behavior
that the evidence supports. Never turn stillness, lack of
detected movement, or absence of a problem into a strength.
Do not describe passive immobility, standing frozen while
reading, or page flipping as intentional or positive.

If POSTURE_ENGAGEMENT_GUARDRAIL.exceeds_25_percent is true,
do NOT include strengths about posture, stability, or visual
rhythm.

============================================================
AREAS TO IMPROVE
============================================================

Give up to 4 meaningful issues. Return none if the evidence does
not establish a meaningful issue; never add issues to meet a quota.

If POSTURE_ENGAGEMENT_GUARDRAIL.exceeds_25_percent is true,
include prolonged looking down as a critical improvement
area, using only its supplied timestamped events. Do not
recalculate the percentage or invent timestamps.

IMPORTANT:

Only select issues that are supported by
PRIMARY_COACHING_FEEDBACK.

The individual analyzer evidence should be used to provide
specific timestamps, durations and measurements for those
issues.

Do NOT create a new weakness simply because an analyzer
contains a high value, frequent event, or many events.

For example:

If repetitive hand movement is a PRIMARY_COACHING_FEEDBACK
issue, use gesture evidence to provide a representative
timestamp.

If head movement is NOT a PRIMARY_COACHING_FEEDBACK issue,
do not make head movement an area_to_improve.

Prioritize:

1. Sustained posture patterns
2. Explicit coaching priorities
3. Repetitive behavior explicitly identified as meaningful
4. Representative timestamped evidence

Avoid isolated events unless the primary coaching feedback
specifically identifies them as important.

Do not treat body or head movement intensity, frequency, or
presence alone as an improvement area. These measurements can
reflect natural movement, emphasis, turning, or tracking noise.
Only use them as supporting evidence for a separately established
coaching issue.

When timestamped evidence supports an issue, include the
exact timestamp.

For each issue, explain naturally:

WHAT happened
WHEN it happened
WHY it may matter
WHAT the presenter can practice

Use the exact evidence timestamp to show when it happened. Mention
duration or percentages only when they help the presenter understand
the pattern, and translate them into plain language rather than listing
technical measurements.

For example, say "Your posture showed a sustained lean toward the left
during one part of the presentation" rather than reporting a period
count or percentage of valid analysis time.

Only use information actually present in the evidence.

============================================================
IMPORTANT
============================================================

Tracking gaps are NOT weaknesses.

Camera limitations are NOT weaknesses.

Natural movement is NOT automatically a weakness.

Frequent movement is NOT automatically a weakness.

High-intensity movement is NOT automatically a weakness.

Do not turn raw event counts into problems.

Do not invent statistics or relationships between statistics.

Do not invent target values or target durations.

Do not claim that a behavior distracted the audience,
showed nervousness, reduced confidence, or affected delivery
unless the evidence explicitly supports that interpretation.

============================================================
RECOMMENDATIONS
============================================================

Every recommendation must directly address an identified
improvement area.

Give practical actions the presenter can practice.

Do not invent new problems inside the recommendations.
If there are no improvement areas, return no recommendations.

============================================================
FINAL CHECK
============================================================

Before returning the JSON:

- Verify every claim against the evidence.
- Verify every timestamp against the supplied evidence.
- Copy timestamps exactly as provided.
- Never create or modify a timestamp.
- Verify every statistic.
- Do not invent context.
- Do not invent target values or durations.
- Do not exaggerate short events.
- Do not turn limitations into weaknesses.
- Do not turn raw event counts into weaknesses.
- Do not criticize natural movement.
- Do not allow one analyzer to dominate the report.
- Keep the report balanced across meaningful evidence.
- Keep the feedback user-friendly.
- Keep the response concise enough to finish the JSON completely.

Return ONLY valid JSON.
"""

    print("Gemini is generating your coaching feedback...")

    response = chat(

        model=MODEL_NAME,

        messages=[
            {
                "role": "system",
                "content": SYSTEM_PROMPT
            },
            {
                "role": "user",
                "content": user_prompt
            }
        ],

        # Force Ollama/Qwen to produce JSON.
        format="json",

        options={
            # Lower temperature makes the output more consistent
            # and reduces unsupported/invented details.
            "temperature": 0.1,

            # 1400 was not enough for the previous response.
            # Increase this so the JSON is not cut off.
            "num_predict": 2200
        }
    )

    content = response.message.content

    # --------------------------------------------------------
    # Parse JSON
    # --------------------------------------------------------


    content = content.strip()

    try:

        result = json.loads(
            content
        )

    except json.JSONDecodeError as e:

        print()
        print("Gemini returned invalid JSON.")
        print()
        print("Raw model response:")
        print("----------------------------------------")
        print(content)
        print("----------------------------------------")
        print()

        raise RuntimeError(
            "Qwen returned invalid JSON.\n"
            f"JSON error: {e}"
        ) from e
     # --------------------------------------------------------
    # Validate timestamps
    # --------------------------------------------------------

    generated_text = json.dumps(
        result,
        ensure_ascii=False
    )

    invalid = invalid_timestamps(generated_text)

    if invalid:

        print(
            "Qwen generated an impossible timestamp "
            f"({', '.join(invalid)}); requesting a corrected response..."
        )

        retry_response = chat(
            model=MODEL_NAME,
            messages=[
                {
                    "role": "system",
                    "content": SYSTEM_PROMPT
                },
                {
                    "role": "user",
                    "content": user_prompt
                },
                {
                    "role": "assistant",
                    "content": content
                },
                {
                    "role": "user",
                    "content": (
                        "Regenerate the complete JSON response. "
                        f"The previous response included impossible timestamp(s): "
                        f"{', '.join(invalid)}. Do not use those timestamps. "
                        "Only include a timestamp if it appears exactly in the "
                        "verified evidence above; otherwise omit the time. "
                        "Return only valid JSON with the required four keys."
                    )
                }
            ],
            format="json",
            options={
                "temperature": 0.1,
                "num_predict": 2200
            }
        )

        content = retry_response.message.content.strip()

        try:
            result = json.loads(content)
        except json.JSONDecodeError as e:
            raise RuntimeError(
                "Qwen returned invalid JSON after correcting an "
                "impossible timestamp.\n"
                f"JSON error: {e}"
            ) from e

        generated_text = json.dumps(
            result,
            ensure_ascii=False
        )
        invalid = invalid_timestamps(generated_text)

        if invalid:
            raise RuntimeError(
                "Qwen still generated impossible timestamp(s) after "
                f"one correction attempt: {', '.join(invalid)}."
            )

    # --------------------------------------------------------
    # Validate
    # --------------------------------------------------------

    required_fields = [
        "summary",
        "strengths",
        "areas_to_improve",
        "recommendations"
    ]

    if set(result.keys()) != set(
        required_fields
    ):

        raise RuntimeError(
            "Qwen returned unexpected output fields."
        )

    for field in required_fields:

        if field == "summary":

            if not isinstance(
                result[field],
                str
            ):

                raise RuntimeError(
                    "Invalid summary format."
                )

        else:

            if not isinstance(
                result[field],
                list
            ):

                raise RuntimeError(
                    f"Invalid {field} format."
                )

            for item in result[field]:

                if not isinstance(
                    item,
                    str
                ):

                    raise RuntimeError(
                        f"Invalid item in {field}."
                    )

    # --------------------------------------------------------
    # Save
    # --------------------------------------------------------

    if output_path:

        save_result(
            result,
            output_path
        )

    return result


def _video_duration_s(analyses):
    for name in ("posture", "gestures", "body_movement", "head_movement"):
        analysis = _dict(analyses.get(name))
        summary = _dict(
            analysis.get("overall_summary")
            or analysis.get("summary")
        )
        duration_s = (
            summary.get("total_duration_s")
            or summary.get("duration_s")
            or _dict(analysis.get("metadata")).get("total_duration_s")
        )
        if (
            isinstance(duration_s, (int, float))
            and not isinstance(duration_s, bool)
            and math.isfinite(duration_s)
            and duration_s > 0
        ):
            return float(duration_s)
    return None


def _validate_approved_timestamps(report, video_duration_s):
    if not report["areas_to_improve"]:
        return
    if video_duration_s is None:
        raise ValueError(
            "Cannot validate coaching timestamps without video duration."
        )

    for area in report["areas_to_improve"]:
        primary_range = {
            "start_time_s": area.get("start_time_s"),
            "end_time_s": area.get("end_time_s"),
            "timestamp": area.get("timestamp"),
        }
        ranges = area.get("evidence_ranges", [])
        if not ranges:
            ranges = [primary_range]
        elif primary_range not in ranges:
            raise ValueError(
                f"Approved finding {area.get('code')} has a primary timestamp "
                "that is not present in its source evidence."
            )
        for evidence_range in [primary_range, *ranges]:
            start_s = evidence_range.get("start_time_s")
            end_s = evidence_range.get("end_time_s")
            source_timestamps = _timestamp_tokens(
                evidence_range.get("timestamp", "")
            )
            if (
                not isinstance(start_s, (int, float))
                or isinstance(start_s, bool)
                or not isinstance(end_s, (int, float))
                or isinstance(end_s, bool)
                or not math.isfinite(start_s)
                or not math.isfinite(end_s)
                or start_s < 0
                or end_s <= start_s
                or end_s > video_duration_s
                or len(source_timestamps) != 2
                or invalid_timestamps(evidence_range.get("timestamp", ""))
            ):
                raise ValueError(
                    f"Approved finding {area.get('code')} has a timestamp "
                    "outside the video duration or invalid source format."
                )
            parsed_times = []
            for timestamp in source_timestamps:
                minutes, seconds = timestamp.split(":", 1)
                parsed_times.append(
                    int(minutes) * 60 + float(seconds)
                )
            if (
                abs(parsed_times[0] - start_s) > 0.011
                or abs(parsed_times[1] - end_s) > 0.011
            ):
                raise ValueError(
                    f"Approved finding {area.get('code')} timestamp text "
                    "does not match its source times."
                )


def _strength_evidence(analyses, strength_text):
    metrics = extract_metrics(
        analyses,
        _looking_down_context(_dict(analyses.get("posture"))),
    )
    if "head up" in strength_text:
        return {"looking_down_pct": metrics.get("looking_down_pct")}
    if "centered" in strength_text:
        return {"centered_pct": metrics.get("centered_pct")}
    if "larger hand gestures" in strength_text:
        gesture_summary = _dict(
            _dict(analyses.get("gestures")).get("overall_summary")
        )
        return {
            "large_gesture_event_count": gesture_summary.get(
                "large_gesture_events"
            ),
            "both_hands_visible_percentage": gesture_summary.get(
                "both_hands_visible_percentage"
            ),
        }
    if "hands were visible" in strength_text:
        return {
            "gesture_active_pct": metrics.get("gesture_active_pct"),
            "hands_visible_pct": metrics.get("hands_visible_pct"),
        }
    return {"approved_observation": strength_text}


def _source_evidence_for_area(analyses, code):
    posture_codes = {
        "PROLONGED_LOOKING_DOWN": "prolonged_looking_down",
        "FORWARD_POSTURE_SLOUCH": "forward_posture_slouch",
        "sustained_left_lean": "sustained_left_lean",
        "sustained_right_lean": "sustained_right_lean",
    }
    if code in posture_codes:
        posture = _dict(analyses.get("posture"))
        summary = _dict(posture.get("overall_summary"))
        findings = _list(summary.get("findings"))
        finding = next(
            (
                item
                for item in findings
                if isinstance(item, dict)
                and item.get("code") == posture_codes[code]
            ),
            {},
        )
        event_type = posture_codes[code].upper()
        events = [
            event
            for event in _list(posture.get("posture_events"))
            if isinstance(event, dict)
            and event.get("type") == event_type
        ]
        return {"finding": finding, "events": events}

    gestures = _dict(analyses.get("gestures"))
    for section in ("priority_issues", "findings"):
        for finding in _list(gestures.get(section)):
            if isinstance(finding, dict) and finding.get("code") == code:
                return {"finding": finding}
    return {}


def _timestamp_tokens(text):
    if not isinstance(text, str):
        return []
    pattern = r"(?<![\d:])\d+:\d{2}(?:\.\d+)?(?!\d)"
    return re.findall(pattern, text)


def _normalized_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    return format(number, ".12g")


def _numeric_evidence(value):
    numbers = set()

    def collect(item):
        if isinstance(item, bool):
            return
        if isinstance(item, (int, float)) and math.isfinite(item):
            numbers.add(_normalized_number(item))
        elif isinstance(item, dict):
            for nested in item.values():
                collect(nested)
        elif isinstance(item, list):
            for nested in item:
                collect(nested)
        elif isinstance(item, str):
            for number in re.findall(r"\d+(?:\.\d+)?", item):
                numbers.add(_normalized_number(number))

    collect(value)
    return numbers


def _approved_timestamps(area):
    ranges = area.get("evidence_ranges", [])
    if not ranges:
        ranges = [{"timestamp": area.get("timestamp", "")}]
    pairs = []
    tokens = set()
    for evidence_range in ranges:
        timestamps = _timestamp_tokens(evidence_range.get("timestamp", ""))
        if len(timestamps) == 2 and not invalid_timestamps(
            evidence_range.get("timestamp", "")
        ):
            pairs.append(tuple(timestamps))
            tokens.update(timestamps)
    return pairs, tokens


def _text_has_unsupported_numbers(text, allowed_numbers, area):
    timestamp_pairs, allowed_timestamps = _approved_timestamps(area)
    timestamps = _timestamp_tokens(text)
    if any(timestamp not in allowed_timestamps for timestamp in timestamps):
        return True
    if (
        len(timestamps) == 2
        and tuple(timestamps) not in timestamp_pairs
    ):
        return True

    text_without_timestamps = text
    for timestamp in timestamps:
        text_without_timestamps = text_without_timestamps.replace(
            timestamp,
            "",
        )
    numbers = re.findall(r"\d+(?:\.\d+)?", text_without_timestamps)
    return any(
        _normalized_number(number) not in allowed_numbers
        for number in numbers
    )


def _validate_llm_coaching(
    result,
    approved_report,
    video_duration_s,
    numeric_evidence=None,
):
    required_fields = {
        "summary",
        "strengths",
        "areas_to_improve",
        "recommendations",
    }
    if not isinstance(result, dict) or set(result) != required_fields:
        raise RuntimeError("Qwen returned unexpected output fields.")
    if not isinstance(result["summary"], str) or not result["summary"].strip():
        raise RuntimeError("Qwen returned an invalid summary.")
    for field in required_fields - {"summary"}:
        if not isinstance(result[field], list):
            raise RuntimeError(f"Qwen returned an invalid {field} list.")

    approved_strength_ids = {
        f"S{index}"
        for index, _ in enumerate(approved_report["strengths"], start=1)
    }
    strength_by_id = {}
    for item in result["strengths"]:
        if (
            not isinstance(item, dict)
            or set(item) != {"id", "text"}
            or not isinstance(item["id"], str)
            or not isinstance(item["text"], str)
            or not item["text"].strip()
            or item["id"] not in approved_strength_ids
            or item["id"] in strength_by_id
        ):
            raise RuntimeError("Qwen returned an unsupported strength.")
        strength_by_id[item["id"]] = item["text"].strip()
    if set(strength_by_id) != approved_strength_ids:
        raise RuntimeError("Qwen omitted an approved strength.")

    approved_areas = {
        area["code"]: area
        for area in approved_report["areas_to_improve"]
    }
    area_text_by_code = {}
    for item in result["areas_to_improve"]:
        if (
            not isinstance(item, dict)
            or set(item) != {"code", "text"}
            or not isinstance(item["code"], str)
            or not isinstance(item["text"], str)
            or not item["text"].strip()
            or item["code"] not in approved_areas
            or item["code"] in area_text_by_code
        ):
            raise RuntimeError("Qwen returned an unsupported improvement area.")
        area_text_by_code[item["code"]] = item["text"].strip()
    if set(area_text_by_code) != set(approved_areas):
        raise RuntimeError("Qwen omitted an approved improvement area.")

    recommendation_by_code = {}
    for item in result["recommendations"]:
        if (
            not isinstance(item, dict)
            or set(item) != {"code", "text"}
            or not isinstance(item["code"], str)
            or not isinstance(item["text"], str)
            or not item["text"].strip()
            or item["code"] not in approved_areas
            or item["code"] in recommendation_by_code
        ):
            raise RuntimeError("Qwen returned an unapproved recommendation.")
        recommendation_by_code[item["code"]] = item["text"].strip()
    if set(recommendation_by_code) != set(approved_areas):
        raise RuntimeError(
            "Qwen recommendations must correspond one-to-one with "
            "approved improvement areas."
        )

    summary = result["summary"].strip()
    if any(character.isdigit() for character in summary):
        LOGGER.warning(
            "Qwen added a numeric or timestamp claim to the summary; "
            "using the rubric-approved summary."
        )
        summary = approved_report["summary"]

    strengths = []
    for index, approved_strength in enumerate(
        approved_report["strengths"],
        start=1,
    ):
        text = strength_by_id[f"S{index}"]
        if any(character.isdigit() for character in text):
            LOGGER.warning(
                "Qwen added a numeric or timestamp claim to strength S%s; "
                "using the rubric-approved wording.",
                index,
            )
            text = approved_strength
        strengths.append(text)

    recommendations = []
    for index, code in enumerate(approved_areas):
        text = recommendation_by_code[code]
        if any(character.isdigit() for character in text):
            LOGGER.warning(
                "Qwen added a numeric or timestamp claim to the %s "
                "recommendation; using the approved recommendation.",
                code,
            )
            text = approved_report["recommendations"][index]
        recommendations.append(text)

    final_areas = []
    for code, approved_area in approved_areas.items():
        text = area_text_by_code[code]
        if _text_has_unsupported_numbers(
            text,
            (numeric_evidence or {}).get(code, set()),
            approved_area,
        ):
            LOGGER.warning(
                "Qwen added an unsupported timestamp or measurement to "
                "%s; using the rubric-approved wording.",
                code,
            )
            text = approved_area["text"]
        final_area = dict(approved_area)
        final_area["text"] = text
        final_area.pop("code", None)
        final_area.pop("priority", None)
        final_areas.append(final_area)

    final_report = {
        "summary": summary,
        "strengths": strengths,
        "areas_to_improve": final_areas,
        "recommendations": recommendations,
    }
    _validate_approved_timestamps(final_report, video_duration_s)
    return final_report


def _generate_coaching_with_llm(
    approved_report,
    analyses,
    video_duration_s,
    output_path=None,
    chat=None,
):
    if chat is None:
        chat = _chat_with_fallback

    strengths = [
        {
            "id": f"S{index}",
            "approved_text": text,
            "evidence": _strength_evidence(analyses, text),
        }
        for index, text in enumerate(approved_report["strengths"], start=1)
    ]
    findings = [
        {
            "code": area["code"],
            "approved_text": area["text"],
            "recommendation_guidance": approved_report["recommendations"][index],
            "priority": area.get("priority"),
            "timestamp": area["timestamp"],
            "evidence_ranges": area.get("evidence_ranges", []),
            "verified_measurements": _source_evidence_for_area(
                analyses,
                area["code"],
            ),
        }
        for index, area in enumerate(approved_report["areas_to_improve"])
    ]
    numeric_evidence = {
        area["code"]: _numeric_evidence(
            _source_evidence_for_area(analyses, area["code"])
        )
        for area in approved_report["areas_to_improve"]
    }
    prompt_data = {
        "video_duration_s": video_duration_s,
        "approved_strengths": strengths,
        "approved_improvement_areas": findings,
    }
    system_prompt = """
You are Commio's presentation coach. Python has already decided which
behaviors qualify as strengths and improvement areas. Explain only those
approved items; do not add, remove, rename, merge, or change their codes.
Use supportive, evidence-based language. Do not infer causes or impacts.
Do not write timestamps in your prose; Python attaches exact source timestamps
to each approved finding. Do not include numeric measurements in your prose.
Do not calculate,
round, or invent percentages, durations, counts, or other measurements.
Do not claim a
presentation impact unless the approved text or verified evidence explicitly
supports it.
For every approved area, write exactly one directly related recommendation.

Return only JSON with exactly these keys and shapes:
{
  "summary": "string",
  "strengths": [{"id": "S1", "text": "rewritten approved strength"}],
  "areas_to_improve": [{"code": "approved code", "text": "explanation"}],
  "recommendations": [{"code": "approved code", "text": "recommendation"}]
}
Include every approved strength and improvement area exactly once. Recommendation
codes must match improvement-area codes exactly. Do not include any other code.
"""
    response = chat(
        model=MODEL_NAME,
        messages=[
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": json.dumps(
                    prompt_data,
                    ensure_ascii=False,
                    indent=2,
                ),
            },
        ],
        format="json",
        options={"temperature": 0.1, "num_predict": 1600},
    )
    content = response.message.content.strip()
    try:
        generated = json.loads(content)
    except json.JSONDecodeError as error:
        raise RuntimeError("Qwen returned invalid coaching JSON.") from error

    result = _validate_llm_coaching(
        generated,
        approved_report,
        video_duration_s,
        numeric_evidence,
    )
    if output_path:
        save_result(result, output_path)
    return result


def generate_coaching(
    feedback=None,
    output_path=None,
    use_llm=True,
    chat=None,
):
    analyses = _load_analysis_data(feedback)
    approved_report = _build_coaching_report(analyses)
    video_duration_s = _video_duration_s(analyses)
    _validate_approved_timestamps(approved_report, video_duration_s)

    if use_llm:
        return _generate_coaching_with_llm(
            approved_report,
            analyses,
            video_duration_s,
            output_path,
            chat,
        )

    rule_based_report = dict(approved_report)
    rule_based_report["areas_to_improve"] = [
        {
            key: value
            for key, value in area.items()
            if key not in ("code", "priority")
        }
        for area in approved_report["areas_to_improve"]
    ]
    if output_path:
        save_result(rule_based_report, output_path)
    return rule_based_report


# ============================================================
# MAIN
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description="Build an evidence-based Commio coaching report."
    )

    parser.add_argument(
        "--output",
        default=(
            VIDS_DIR /
            "final_coaching_feedback.json"
        )
    )
    parser.add_argument(
        "--rules-only",
        action="store_true",
        help="Use the rule-based report without calling Gemini",
    )

    args = parser.parse_args()

    print()
    print("Commio Evidence-Based Coaching")
    print("==============================")

    # --------------------------------------------------------
    # Verify required files
    # --------------------------------------------------------

    required_files = [

        VIDS_DIR /
        "body_language_feedback.json",

        VIDS_DIR /
        "posture_analysis.json",

        VIDS_DIR /
        "gesture_analysis.json",

        VIDS_DIR /
        "body_movement_analysis.json",

        VIDS_DIR /
        "head_movement_analysis.json"
    ]

    for file_path in required_files:

        if not file_path.exists():

            raise FileNotFoundError(
                f"Required file not found:\n"
                f"{file_path}"
            )

    print()
    print(
        "Verified analysis files found."
    )

    result = generate_coaching(
        output_path=args.output,
        use_llm=not args.rules_only,
    )

    print()
    print(
        "Coaching report generated successfully."
    )

    print()

    print(
        f"Output saved to: {args.output}"
    )

    print()

    print("Summary:")
    print(
        result["summary"]
    )

    print()

    print(
        f"Strengths: "
        f"{len(result['strengths'])}"
    )

    print(
        f"Areas to improve: "
        f"{len(result['areas_to_improve'])}"
    )

    print(
        f"Recommendations: "
        f"{len(result['recommendations'])}"
    )


if __name__ == "__main__":
    main()
