import json
import argparse
import math
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
VIDS_DIR = BASE_DIR / "Vids"

# ============================================================
# Helpers
# ============================================================

def load_json(path):
    """Load a JSON file."""
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def unique_append(items, text):
    """Append text only if it is not already present."""
    if text and text not in items:
        items.append(text)


def _is_actionable_finding(finding):
    return (
        isinstance(finding, dict)
        and finding.get("priority") in ("high", "medium")
    )


def _analyzer_summary(analysis):
    """Return the analyzer's summary block without reducing its metrics."""

    summary = analysis.get("summary")
    if isinstance(summary, dict):
        return summary

    summary = analysis.get("overall_summary")
    return summary if isinstance(summary, dict) else {}


def _looking_down_summary(posture):
    """Forward or derive the looking-down ratio and preserve timed events."""

    posture_summary = _analyzer_summary(posture)
    temporal = posture.get("temporal_statistics", {})
    if not isinstance(temporal, dict):
        temporal = {}

    supplied_ratio = posture_summary.get(
        "looking_down_ratio",
        temporal.get("looking_down_ratio"),
    )

    video_duration_s = posture_summary.get("total_duration_s")
    source = posture.get("source", {})
    if not isinstance(video_duration_s, (int, float)):
        video_duration_s = source.get("total_duration_s") if isinstance(source, dict) else None
    if (
        not isinstance(video_duration_s, (int, float))
        or video_duration_s <= 0
    ):
        fps = source.get("fps") if isinstance(source, dict) else None
        frames = posture.get("frame_measurements", [])
        if (
            isinstance(fps, (int, float))
            and fps > 0
            and isinstance(frames, list)
            and frames
        ):
            video_duration_s = len(frames) / fps
        else:
            video_duration_s = None

    posture_events = posture.get("posture_events", [])
    if not isinstance(posture_events, list):
        posture_events = []
    looking_down_events = [
        event
        for event in posture_events
        if isinstance(event, dict)
        and event.get("type") == "PROLONGED_LOOKING_DOWN"
    ]

    if (
        isinstance(supplied_ratio, (int, float))
        and not isinstance(supplied_ratio, bool)
    ):
        ratio = supplied_ratio
    elif video_duration_s:
        intervals = []
        for event in looking_down_events:
            start_s = event.get("start_time_s")
            end_s = event.get("end_time_s")
            if (
                isinstance(start_s, (int, float))
                and isinstance(end_s, (int, float))
                and end_s > start_s
            ):
                intervals.append(
                    (
                        max(0.0, float(start_s)),
                        min(float(video_duration_s), float(end_s)),
                    )
                )

        intervals.sort()
        merged_intervals = []
        for start_s, end_s in intervals:
            if end_s <= start_s:
                continue
            if merged_intervals and start_s <= merged_intervals[-1][1]:
                previous_start, previous_end = merged_intervals[-1]
                merged_intervals[-1] = (
                    previous_start,
                    max(previous_end, end_s),
                )
            else:
                merged_intervals.append((start_s, end_s))
        ratio = sum(
            end_s - start_s
            for start_s, end_s in merged_intervals
        ) / float(video_duration_s)
    else:
        ratio = None

    return ratio, looking_down_events


def _gesture_filter_counts(gesture):
    """Forward explicit filtered-event counts or count their source events."""

    summary = _analyzer_summary(gesture)
    counts = summary.get("non_gesture_event_counts", {})
    if not isinstance(counts, dict):
        counts = {}

    events = gesture.get("non_gesture_events", [])
    if not isinstance(events, list):
        events = []

    page_turn_count = summary.get(
        "filtered_page_turns",
        counts.get("book_page_turn"),
    )
    self_touch_count = summary.get(
        "filtered_self_touch_events",
        counts.get("self_touch"),
    )

    if page_turn_count is None and "non_gesture_events" in gesture:
        page_turn_count = sum(
            isinstance(event, dict)
            and event.get("type") == "BOOK_PAGE_TURN"
            for event in events
        )
    if self_touch_count is None and "non_gesture_events" in gesture:
        self_touch_count = sum(
            isinstance(event, dict)
            and event.get("type") == "SELF_TOUCH"
            for event in events
        )

    return page_turn_count, self_touch_count, events


def _module_has_sufficient_data(name, analysis):
    summary = _analyzer_summary(analysis)
    recording = analysis.get("recording", {})
    metadata = analysis.get("metadata", {})
    if not isinstance(recording, dict):
        recording = {}
    if not isinstance(metadata, dict):
        metadata = {}

    quality = summary.get("data_quality", {})
    if not isinstance(quality, dict):
        quality = {}

    duration_s = (
        quality.get("total_duration_s")
        or summary.get("total_duration_s")
        or summary.get("duration_s")
        or recording.get("duration_s")
        or metadata.get("total_duration_s")
    )
    if not isinstance(duration_s, (int, float)):
        fps = recording.get("fps") or metadata.get("fps")
        frame_count = (
            summary.get("total_frames")
            or recording.get("total_frames")
        )
        if (
            isinstance(fps, (int, float))
            and fps > 0
            and isinstance(frame_count, int)
        ):
            duration_s = frame_count / fps

    valid_percentage = summary.get(
        "valid_pose_percentage",
        summary.get("valid_head_percentage"),
    )
    if name == "posture":
        valid_ratio = quality.get("valid_frame_ratio")
        valid_percentage = (
            100.0 * valid_ratio
            if (
                isinstance(valid_ratio, (int, float))
                and not isinstance(valid_ratio, bool)
                and math.isfinite(valid_ratio)
                and 0 <= valid_ratio <= 1
            )
            else None
        )
        duration_s = (
            quality.get("valid_duration_s")
            or duration_s
        )

    return (
        isinstance(duration_s, (int, float))
        and not isinstance(duration_s, bool)
        and math.isfinite(duration_s)
        and duration_s >= 10.0
        and isinstance(valid_percentage, (int, float))
        and not isinstance(valid_percentage, bool)
        and math.isfinite(valid_percentage)
        and 0 <= valid_percentage <= 100
        and valid_percentage >= 60.0
    )


def _merge_priority_issues(analyses):
    priority_rank = {
        "high": 0,
        "medium": 1,
        "low": 2,
    }
    non_issue_codes = {
        "LARGE_GESTURES_DETECTED",
        "LIMITED_BODY_MOVEMENT",
        "GENERALLY_CENTERED",
        "STATIONARY_HAND_PERIODS",
        "DATA_QUALITY",
        "LOW_TRACKING_RELIABILITY",
        "HEAD_DOWN_TILT",
        "FREQUENT_BODY_MOVEMENT",
        "HIGH_INTENSITY_BODY_MOVEMENT",
        "EXTREME_BODY_MOVEMENT",
        "HIGH_AMPLITUDE_GESTURES",
        "HEAD_HIGH_MOVEMENT",
        "HEAD_RECURRING_MOVEMENT",
        "HEAD_TILT",
    }
    merged = {}

    for name in (
        "posture",
        "gestures",
        "body_movement",
        "head_movement",
    ):
        analysis = analyses.get(name, {})
        if not isinstance(analysis, dict):
            continue
        summary = _analyzer_summary(analysis)
        candidates = []
        candidates.extend(
            analysis.get("priority_issues", [])
            if isinstance(analysis.get("priority_issues"), list)
            else []
        )
        candidates.extend(
            summary.get("priority_issues", [])
            if isinstance(summary.get("priority_issues"), list)
            else []
        )
        candidates.extend(
            analysis.get("findings", [])
            if isinstance(analysis.get("findings"), list)
            else []
        )
        candidates.extend(
            summary.get("findings", [])
            if isinstance(summary.get("findings"), list)
            else []
        )

        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            code = candidate.get("code")
            if not isinstance(code, str) or code in non_issue_codes:
                continue

            priority = candidate.get("priority")
            severity = candidate.get("severity")
            if priority not in priority_rank:
                if severity in ("attention", "coaching"):
                    priority = "medium"
                else:
                    continue
            if priority == "low":
                continue

            key = (name, code)
            normalized = {
                "analyzer": name,
                "code": code,
                "priority": priority,
                "description": (
                    candidate.get("description")
                    or candidate.get("message")
                ),
                "evidence": (
                    candidate.get("evidence")
                    or candidate.get("metrics")
                ),
                "metrics": candidate.get("metrics"),
                "timing": candidate.get("timing"),
            }
            existing = merged.get(key)
            if (
                existing is None
                or priority_rank[priority]
                < priority_rank[existing["priority"]]
            ):
                merged[key] = normalized

    return sorted(
        merged.values(),
        key=lambda item: (
            priority_rank[item["priority"]],
            item["analyzer"],
            item["code"],
        ),
    )


def get_posture_feedback(posture):
    """
    Convert posture analysis JSON into human-readable feedback.
    This function follows the exact schema produced by
    posture_analyzer.py.
    """

    observations = []
    strengths = []
    areas_to_improve = []
    recommendations = []
    limitations = []

    overall_summary = posture.get("overall_summary", {})
    temporal = posture.get("temporal_statistics", {})
    warnings = posture.get("warnings", [])
    # --------------------------------------------------------
    # Overall posture pattern
    # --------------------------------------------------------

    posture_pattern = overall_summary.get("posture_pattern")

    findings = overall_summary.get("findings", [])

    centered_pct = None

    for finding in findings:
        metrics = finding.get("metrics", {})

        if "centered_pct" in metrics:
            centered_pct = metrics["centered_pct"]

    if centered_pct is None:
        distribution = temporal.get(
            "posture_time_distribution_pct", {}
        )
        centered_pct = distribution.get(
            "generally_centered"
        )

    if posture_pattern == "generally_centered":

        if centered_pct is not None:
            unique_append(
                observations,
                f"Your upper-body posture was generally centered for "
                f"{centered_pct:.1f}% of the valid analysis time."
            )
        else:
            unique_append(
                observations,
                "Your upper-body posture was generally centered "
                "during the measurable portions of the presentation."
            )

        unique_append(
            strengths,
            "Your posture remained generally centered throughout most of the presentation."
        )

    # --------------------------------------------------------
    # Sustained leaning
    # --------------------------------------------------------

    posture_distribution = temporal.get(
        "posture_time_distribution_pct", {}
    )

    sustained_left = posture_distribution.get(
        "sustained_left_lean", 0.0
    )

    sustained_right = posture_distribution.get(
        "sustained_right_lean", 0.0
    )

    sustained_time = temporal.get(
        "sustained_lean_time_s", {}
    )

    left_time = sustained_time.get("left", 0.0)
    right_time = sustained_time.get("right", 0.0)

    meaningful_changes = temporal.get(
        "meaningful_posture_changes", 0
    )

    # --------------------------------------------------------
    # Actual sustained posture issue
    # --------------------------------------------------------

    if sustained_left > 0 or left_time > 0:

        unique_append(
            observations,
            f"A sustained leftward posture tendency was detected "
            f"for approximately {sustained_left:.1f}% of valid analysis time."
        )

        unique_append(
            areas_to_improve,
            "A sustained tendency to lean toward the left was detected during part of the presentation."
        )

        unique_append(
            recommendations,
            "Try to keep your upper body naturally centered when you are not intentionally moving for emphasis."
        )

    elif sustained_right > 0 or right_time > 0:

        unique_append(
            observations,
            f"A sustained rightward posture tendency was detected "
            f"for approximately {sustained_right:.1f}% of valid analysis time."
        )

        unique_append(
            areas_to_improve,
            "A sustained tendency to lean toward the right was detected during part of the presentation."
        )

        unique_append(
            recommendations,
            "Try to keep your upper body naturally centered when you are not intentionally moving for emphasis."
        )

    # --------------------------------------------------------
    # Transient movements
    # --------------------------------------------------------

    transient_count = temporal.get(
        "event_counts", {}
    ).get(
        "transient_movements", 0
    )

    if transient_count > 0:

        unique_append(
            observations,
            f"{transient_count} brief posture movement period(s) "
            f"were detected, but they were not classified as sustained posture problems."
        )

    # --------------------------------------------------------
    # Meaningful posture changes
    # --------------------------------------------------------

    if meaningful_changes > 0:

        unique_append(
            observations,
            f"{meaningful_changes} meaningful posture change(s) were detected."
        )

    # --------------------------------------------------------
    # Tracking gaps
    # --------------------------------------------------------

    event_counts = temporal.get(
        "event_counts", {}
    )

    tracking_gaps = event_counts.get(
        "tracking_gaps", 0
    )

    if tracking_gaps > 0:

        unique_append(
            limitations,
            f"{tracking_gaps} pose-tracking gap(s) were excluded from posture interpretation."
        )

    # --------------------------------------------------------
    # Upper-body fallback
    # --------------------------------------------------------

    analysis_modes = temporal.get(
        "analysis_mode_distribution_pct", {}
    )

    upper_body_pct = analysis_modes.get(
        "upper_body", 0.0
    )

    if upper_body_pct >= 99.0:

        unique_append(
            limitations,
            "Posture analysis used upper-body landmarks because the hips were not reliably visible in the camera frame."
        )

    elif upper_body_pct > 0:

        unique_append(
            limitations,
            f"Upper-body fallback was used for {upper_body_pct:.1f}% of the analysis, so full torso lean could not be measured during those periods."
        )

    # --------------------------------------------------------
    # Camera angle / baseline warning
    # --------------------------------------------------------

    for warning in warnings:

        warning_lower = warning.lower()

        if "camera roll" in warning_lower or "camera" in warning_lower:

            unique_append(
                limitations,
                "Camera angle or camera level may influence shoulder-based posture measurements."
            )

    # --------------------------------------------------------
    return {
        "observations": observations,
        "strengths": strengths,
        "areas_to_improve": areas_to_improve,
        "recommendations": recommendations,
        "limitations": limitations
    }


# ============================================================
# Gesture feedback
# ============================================================

def get_gesture_feedback(gesture):

    observations = []
    strengths = []
    areas_to_improve = []
    recommendations = []
    limitations = []

    findings = gesture.get("findings", [])
    warnings = gesture.get("warnings", [])

    # --------------------------------------------------------
    # Findings
    # --------------------------------------------------------

    repeated_periods = None
    for finding in findings:

        finding_type = finding.get("type", "")
        message = finding.get("message", "")

        if (
            "repetitive" in finding_type.lower()
            and _is_actionable_finding(finding)
        ):
            repeated_periods = message
            unique_append(
                observations,
                message
            )

        elif "large_gesture" in finding_type.lower():
            if finding.get("strength_eligible") is True:
                unique_append(
                    strengths,
                    "You used larger hand gestures while your hands were visible."
                )

        elif finding.get("code") == "HIGH_AMPLITUDE_GESTURES":
            unique_append(
                observations,
                "High-amplitude hand gestures were measured; review them "
                "in context rather than treating size alone as a problem."
            )

        elif finding.get("code") == "SELF_TOUCH_FIDGETING":
            if _is_actionable_finding(finding):
                unique_append(
                    areas_to_improve,
                    "Your hand returned to your head or hair during parts of the presentation, which can draw attention away from your message."
                )
                unique_append(
                    recommendations,
                    "Let your hands rest comfortably at waist level between gestures, then bring them up when you want to emphasize a point."
                )

        elif finding.get("code") == "HANDS_ANCHORED_TO_NOTES":
            if _is_actionable_finding(finding):
                unique_append(
                    areas_to_improve,
                    "Your hands stayed near your notes or the podium during parts of the presentation, limiting opportunities for natural gestures."
                )
                unique_append(
                    recommendations,
                    "Practice with brief cue cards and lift your hands away from the notes between ideas."
                )

    # --------------------------------------------------------
    # Areas to improve
    # --------------------------------------------------------

    if repeated_periods:

        unique_append(
            areas_to_improve,
            "Some hand movements were repeated frequently, which may make gestures feel less varied."
        )

        unique_append(
            recommendations,
            "Vary your gestures naturally and avoid repeating the same movement too frequently."
        )

    # --------------------------------------------------------
    # Warnings / limitations
    # --------------------------------------------------------

    for warning in warnings:

        warning_lower = warning.lower()

        if "outside" in warning_lower or "not visible" in warning_lower:

            unique_append(
                limitations,
                "Hand-gesture analysis was limited because the hands were frequently outside the observable camera frame."
            )

            unique_append(
                recommendations,
                "Position the camera far enough back to keep your hands visible while presenting."
            )

        elif "tracking gap" in warning_lower:

            unique_append(
                limitations,
                "Some pose-tracking gaps were excluded from hand-movement interpretation."
            )

    return {
        "observations": observations,
        "strengths": strengths,
        "areas_to_improve": areas_to_improve,
        "recommendations": recommendations,
        "limitations": limitations
    }


# ============================================================
# Body movement feedback
# ============================================================

def get_body_movement_feedback(body_movement):

    observations = []
    strengths = []
    areas_to_improve = []
    recommendations = []
    limitations = []

    warnings = body_movement.get("warnings", [])

    # --------------------------------------------------------
    # Warnings
    # --------------------------------------------------------

    for warning in warnings:

        warning_lower = warning.lower()

        if "landmark" in warning_lower:

            unique_append(
                limitations,
                "Some video frames did not contain enough reliable body landmarks for movement measurement."
            )

        elif "camera" in warning_lower:

            unique_append(
                limitations,
                warning
            )

    return {
        "observations": observations,
        "strengths": strengths,
        "areas_to_improve": areas_to_improve,
        "recommendations": recommendations,
        "limitations": limitations
    }


# ============================================================
# Head movement feedback
# ============================================================

def get_head_movement_feedback(head_movement):

    observations = []
    strengths = []
    areas_to_improve = []
    recommendations = []
    limitations = []

    warnings = head_movement.get(
        "warnings", []
    )

    findings = head_movement.get(
        "findings", []
    )

    # --------------------------------------------------------
    # Findings
    # --------------------------------------------------------

    for finding in findings:

        finding_type = finding.get(
            "type",
            ""
        ).lower()

        message = finding.get(
            "message",
            ""
        )

        if message:

            unique_append(
                observations,
                message
            )

        if (
            "high" in finding_type
            or "intense" in finding_type
        ):

            unique_append(
                observations,
                "Higher-intensity head movement was measured; its meaning "
                "depends on whether it supports the presentation in context."
            )

    # --------------------------------------------------------
    # Warnings
    # --------------------------------------------------------

    for warning in warnings:

        warning_lower = warning.lower()

        if "nose" in warning_lower or "shoulder" in warning_lower:

            unique_append(
                limitations,
                "Some frames did not contain enough reliable nose and shoulder landmarks for head analysis."
            )

        elif "tracking" in warning_lower:

            unique_append(
                limitations,
                warning
            )

    return {
        "observations": observations,
        "strengths": strengths,
        "areas_to_improve": areas_to_improve,
        "recommendations": recommendations,
        "limitations": limitations
    }


# ============================================================
# Main feedback generator
# ============================================================

def generate_feedback(
    posture,
    gesture,
    body_movement,
    head_movement
):

    posture_feedback = get_posture_feedback(
        posture
    )

    gesture_feedback = get_gesture_feedback(
        gesture
    )

    body_feedback = get_body_movement_feedback(
        body_movement
    )

    head_feedback = get_head_movement_feedback(
        head_movement
    )

    posture_summary = _analyzer_summary(posture)
    gesture_summary = _analyzer_summary(gesture)
    looking_down_ratio, looking_down_events = _looking_down_summary(
        posture
    )
    filtered_page_turns, filtered_self_touch_events, filtered_events = (
        _gesture_filter_counts(gesture)
    )
    module_analyses = {
        "posture": posture,
        "gestures": gesture,
        "body_movement": body_movement,
        "head_movement": head_movement,
    }
    priority_issues = _merge_priority_issues(module_analyses)
    module_data_status = {
        name: _module_has_sufficient_data(name, analysis)
        for name, analysis in module_analyses.items()
    }
    all_modules_sufficient_data = all(
        module_data_status.values()
    )

    # --------------------------------------------------------
    # Combine all feedback
    # --------------------------------------------------------

    all_strengths = []
    all_areas = []
    all_recommendations = []
    all_limitations = []

    sections = [
        posture_feedback,
        gesture_feedback,
        body_feedback,
        head_feedback
    ]

    for section in sections:

        for item in section["strengths"]:
            unique_append(
                all_strengths,
                item
            )

        for item in section["areas_to_improve"]:
            unique_append(
                all_areas,
                item
            )

        for item in section["recommendations"]:
            unique_append(
                all_recommendations,
                item
            )

        for item in section["limitations"]:
            unique_append(
                all_limitations,
                item
            )

    # --------------------------------------------------------
    # Overall observation
    # --------------------------------------------------------

    if not all_modules_sufficient_data:
        overall_observation = (
            "There was not enough reliable visual information in every "
            "analysis area to assess the full presentation. Review the "
            "available feedback alongside the video."
        )
    elif priority_issues:
        overall_observation = (
            "The analysis identified a few evidence-backed patterns to "
            "review across posture, gestures, body movement, and head "
            "movement."
        )
    else:
        overall_observation = (
            "The analysis found no prioritized improvement patterns across "
            "posture, gestures, body movement, or head movement."
        )

    # --------------------------------------------------------
    # Final output
    # --------------------------------------------------------

    return {

        "schema_version": "2.0",

        "analysis_type": "body_language",

        "summary": {
            "posture": posture_summary,
            "gestures": gesture_summary,
            "looking_down_ratio": looking_down_ratio,
            "filtered_page_turns": filtered_page_turns,
            "filtered_self_touch_events": filtered_self_touch_events,
            "all_modules_sufficient_data": all_modules_sufficient_data,
            "module_data_status": module_data_status,
        },

        "priority_issues": priority_issues,

        "evidence": (
            looking_down_events
            + filtered_events
        ),

        "overall": {

            "overall_observation":
                overall_observation,

            "strengths":
                all_strengths,

            "areas_to_improve":
                all_areas,

            "recommendations":
                all_recommendations,

            "limitations":
                all_limitations
        },

        "posture":
            posture_feedback,

        "gestures":
            gesture_feedback,

        "body_movement":
            body_feedback,

        "head_movement":
            head_feedback
    }


# ============================================================
# Command-line interface
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description="Generate structured body-language feedback."
    )

    parser.add_argument(
        "--posture",
        default=VIDS_DIR / "posture_analysis.json",
        help="Path to posture analysis JSON."
    )

    parser.add_argument(
        "--gesture",
        default=VIDS_DIR / "gesture_analysis.json",
        help="Path to gesture analysis JSON."
    )

    parser.add_argument(
        "--body-movement",
        default=VIDS_DIR / "body_movement_analysis.json",
        help="Path to body movement analysis JSON."
    )

    parser.add_argument(
        "--head-movement",
        default=VIDS_DIR / "head_movement_analysis.json",
        help="Path to head movement analysis JSON."
    )

    parser.add_argument(
        "-o",
        "--output",
        default=VIDS_DIR / "body_language_feedback.json",
        help="Output JSON path."
    )

    args = parser.parse_args()

    # --------------------------------------------------------
    # Load analyzer outputs
    # --------------------------------------------------------

    posture = load_json(
        args.posture
    )

    gesture = load_json(
        args.gesture
    )

    body_movement = load_json(
        args.body_movement
    )

    head_movement = load_json(
        args.head_movement
    )

    # --------------------------------------------------------
    # Generate feedback
    # --------------------------------------------------------

    feedback = generate_feedback(
        posture,
        gesture,
        body_movement,
        head_movement
    )

    # --------------------------------------------------------
    # Save
    # --------------------------------------------------------

    output_path = Path(args.output)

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
            feedback,
            f,
            indent=4,
            ensure_ascii=False
        )

    # --------------------------------------------------------
    # Console summary
    # --------------------------------------------------------

    print()
    print("Body Language Feedback Complete")
    print("--------------------------------")
    print(
        f"Strengths: "
        f"{len(feedback['overall']['strengths'])}"
    )

    print(
        f"Areas to improve: "
        f"{len(feedback['overall']['areas_to_improve'])}"
    )

    print(
        f"Recommendations: "
        f"{len(feedback['overall']['recommendations'])}"
    )

    print(
        f"Limitations: "
        f"{len(feedback['overall']['limitations'])}"
    )

    print()
    print(
        f"Output saved to: {output_path}"
    )


if __name__ == "__main__":
    main()