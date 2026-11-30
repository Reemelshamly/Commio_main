from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Band:
    good: float
    bad: float
    critical: float | None = None
    higher_is_better: bool = False


# Initial heuristics; these thresholds are not universal standards and need
# calibration against human-reviewed presentation clips.
BANDS = {
    "looking_down_pct": Band(good=5, bad=15, critical=25),
    "self_touch_pct": Band(good=1, bad=5),
    "anchored_pct": Band(good=5, bad=20),
    "repetition_pct": Band(good=2, bad=10),
    "forward_slouch_pct": Band(good=5, bad=10, critical=25),
    "left_lean_pct": Band(good=5, bad=10, critical=25),
    "right_lean_pct": Band(good=5, bad=10, critical=25),
    "centered_pct": Band(
        good=80,
        bad=50,
        higher_is_better=True,
    ),
}


def classify(value, band):
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(value)
        or value < 0
        or value > 100
    ):
        return "unknown"

    if band.higher_is_better:
        if value >= band.good:
            return "strength"
        if value <= band.bad:
            return "issue"
    else:
        if band.critical is not None and value > band.critical:
            return "critical"
        if value <= band.good:
            return "strength"
        if value >= band.bad:
            return "issue"
    return "neutral"


def _finding(data, code):
    sections = [
        data.get("findings"),
        data.get("priority_issues"),
    ]
    summary = data.get("overall_summary")
    if isinstance(summary, dict):
        sections.append(summary.get("findings"))

    for findings in sections:
        for finding in findings if isinstance(findings, list) else []:
            if (
                isinstance(finding, dict)
                and finding.get("code") == code
            ):
                return finding
    return {}


def _evidence_pct(data, code, key):
    finding = _finding(data, code)
    evidence = finding.get("evidence")
    if not isinstance(evidence, dict):
        return None
    return evidence.get(key)


def extract_metrics(analyses, looking_down):
    gestures = analyses.get("gestures", {})
    posture = analyses.get("posture", {})
    if not isinstance(gestures, dict):
        gestures = {}
    if not isinstance(posture, dict):
        posture = {}

    gesture_summary = gestures.get("overall_summary", {})
    if not isinstance(gesture_summary, dict):
        gesture_summary = {}

    duration_s = gesture_summary.get("total_duration_s")
    repetition_finding = _finding(
        gestures,
        "REPETITIVE_HAND_MOVEMENT",
    )
    repetition_evidence = repetition_finding.get("evidence")
    if not isinstance(repetition_evidence, dict):
        repetition_evidence = {}
    repetition_time_s = gesture_summary.get(
        "total_repetition_time_s",
        repetition_evidence.get("total_duration_s"),
    )
    repetition_count = repetition_evidence.get("period_count")
    repetition_pct = (
        100 * repetition_time_s / duration_s
        if (
            isinstance(repetition_time_s, (int, float))
            and not isinstance(repetition_time_s, bool)
            and math.isfinite(repetition_time_s)
            and isinstance(duration_s, (int, float))
            and not isinstance(duration_s, bool)
            and math.isfinite(duration_s)
            and duration_s > 0
        )
        else None
    )

    temporal_statistics = posture.get("temporal_statistics", {})
    if not isinstance(temporal_statistics, dict):
        temporal_statistics = {}
    distribution = temporal_statistics.get(
        "posture_time_distribution_pct",
        {},
    )
    if not isinstance(distribution, dict):
        distribution = {}

    posture_summary = posture.get("overall_summary", {})
    if not isinstance(posture_summary, dict):
        posture_summary = {}
    posture_findings = posture_summary.get("findings", [])
    posture_by_code = {
        finding.get("code"): finding
        for finding in posture_findings
        if isinstance(finding, dict)
    } if isinstance(posture_findings, list) else {}

    def posture_pct(code):
        finding = posture_by_code.get(code, {})
        metrics = finding.get("metrics", {})
        return metrics.get("pct_of_valid_time") if isinstance(metrics, dict) else None

    return {
        "looking_down_pct": looking_down.get(
            "looking_down_percentage"
        ),
        "self_touch_pct": _evidence_pct(
            gestures,
            "SELF_TOUCH_FIDGETING",
            "self_touch_pct",
        ),
        "anchored_pct": _evidence_pct(
            gestures,
            "HANDS_ANCHORED_TO_NOTES",
            "anchored_pct",
        ),
        "repetition_pct": repetition_pct,
        "repetition_count": repetition_count,
        "forward_slouch_pct": posture_pct("forward_posture_slouch"),
        "left_lean_pct": posture_pct("sustained_left_lean"),
        "right_lean_pct": posture_pct("sustained_right_lean"),
        "large_gestures_eligible": (
            _finding(gestures, "LARGE_GESTURES_DETECTED").get(
                "strength_eligible"
            ) is True
        ),
        "hands_visible_pct": gesture_summary.get(
            "both_hands_visible_percentage"
        ),
        "gesture_active_pct": gesture_summary.get(
            "movement_detected_percentage"
        ),
        "centered_pct": distribution.get("generally_centered"),
    }


def _source_is_reliable(data_ok, source):
    if isinstance(data_ok, dict):
        return data_ok.get(source) is True
    return data_ok is True


def _valid_percentage(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and 0 <= value <= 100
    )


def pick_strengths(metrics, verdicts, data_ok):
    strengths = []
    if (
        _source_is_reliable(data_ok, "posture")
        and verdicts.get("looking_down_pct") == "strength"
    ):
        strengths.append(
            "You kept your head up and facing forward for nearly the "
            "whole presentation."
        )

    if (
        _source_is_reliable(data_ok, "posture")
        and verdicts.get("centered_pct") == "strength"
    ):
        strengths.append(
            "Your posture stayed centered for most of the presentation."
        )

    if (
        _source_is_reliable(data_ok, "gestures")
        and metrics.get("large_gestures_eligible") is True
    ):
        strengths.append(
            "You used larger hand gestures while your hands were visible."
        )

    gesture_active_pct = metrics.get("gesture_active_pct")
    hands_visible_pct = metrics.get("hands_visible_pct")
    gesture_ok = (
        _source_is_reliable(data_ok, "gestures")
        and _valid_percentage(gesture_active_pct)
        and 15 <= gesture_active_pct <= 60
        and _valid_percentage(hands_visible_pct)
        and hands_visible_pct >= 60
        and not any(
            verdicts.get(key) in ("issue", "critical")
            for key in ("self_touch_pct", "anchored_pct", "repetition_pct")
        )
    )
    if gesture_ok and not metrics.get("large_gestures_eligible"):
        strengths.append(
            "Your hands were visible and used for gestures during a "
            "meaningful part of the presentation."
        )

    return strengths
