import argparse
import json
import math
from pathlib import Path
from statistics import median


# ============================================================
# CONFIGURATION
# ============================================================

DEFAULT_FPS = 24.0

MIN_VISIBILITY = 0.50
MIN_SHOULDER_WIDTH = 0.04

# Movement thresholds are shoulder-widths per second, translated from the
# former per-frame values at DEFAULT_FPS until reference-video calibration.
MOVEMENT_THRESHOLD_REFERENCE_FPS = DEFAULT_FPS
MOVEMENT_ENTER = 0.025 * MOVEMENT_THRESHOLD_REFERENCE_FPS
MOVEMENT_EXIT = 0.015 * MOVEMENT_THRESHOLD_REFERENCE_FPS

# Higher movement threshold.
HIGH_MOVEMENT_THRESHOLD = 0.08 * MOVEMENT_THRESHOLD_REFERENCE_FPS

# Very high movement threshold.
EXTREME_MOVEMENT_THRESHOLD = 0.20 * MOVEMENT_THRESHOLD_REFERENCE_FPS

MIN_HIGH_MOVEMENT_DURATION = 0.50
MIN_EXTREME_MOVEMENT_DURATION = 0.20

# Used to smooth short frame-to-frame noise.
SMOOTHING_WINDOW_S = 0.40

# Ignore very small gaps when creating events.
MERGE_GAP_S = 0.50

MAX_TRACKING_GAP_S = 1.0

# Minimum normal movement event.
MIN_MOVEMENT_EVENT_S = 0.20

# Used when deciding whether a pattern is meaningful.
SIGNIFICANT_MOVEMENT_PERCENTAGE = 10.0
HIGH_MOVEMENT_SIGNIFICANT_PERCENTAGE = 5.0


# ============================================================
# LANDMARKS
# MediaPipe Pose landmark indices
# ============================================================

LANDMARKS = {
    "nose": 0,

    "left_shoulder": 11,
    "right_shoulder": 12,

    "left_elbow": 13,
    "right_elbow": 14,

    "left_wrist": 15,
    "right_wrist": 16,

    "left_hip": 23,
    "right_hip": 24,

    "left_knee": 25,
    "right_knee": 26,

    "left_ankle": 27,
    "right_ankle": 28,
}


# ============================================================
# BASIC HELPERS
# ============================================================

def _format_timestamp(seconds):
    """
    Convert seconds into a presentation-friendly timestamp.

    Examples:
        4.25   -> 00:04.25
        74.20  -> 01:14.20
        366.50 -> 06:06.50
    """

    if seconds is None:
        return "unknown"

    seconds = max(0.0, float(seconds))

    minutes = int(seconds // 60)

    remaining = seconds - (
        minutes * 60
    )

    return (
        f"{minutes:02d}:"
        f"{remaining:05.2f}"
    )


def _round(value, digits=3):
    """
    Safely round numeric values.
    """

    if value is None:
        return None

    try:
        return round(float(value), digits)
    except (TypeError, ValueError):
        return None


def get_landmark(frame, index):
    """
    Return one landmark from a frame.

    Supports both:
        {"landmarks": [...]}

    and directly:
        [...]
    """

    if isinstance(frame, dict):
        landmarks = frame.get("landmarks", frame)
    else:
        landmarks = frame

    if not isinstance(landmarks, list):
        return None

    if index < 0 or index >= len(landmarks):
        return None

    return landmarks[index]


def get_visibility(landmark):
    if landmark is None:
        return 0.0

    try:
        return float(
            landmark.get(
                "visibility",
                0.0
            )
        )

    except (TypeError, ValueError):
        return 0.0


def is_visible(landmark):
    return (
        landmark is not None
        and get_visibility(landmark)
        >= MIN_VISIBILITY
    )


def get_xy(landmark):
    if landmark is None:
        return None

    try:
        return (
            float(landmark["x"]),
            float(landmark["y"])
        )

    except (
        KeyError,
        TypeError,
        ValueError
    ):
        return None


def distance_2d(p1, p2):
    if p1 is None or p2 is None:
        return None

    return math.sqrt(
        (p1[0] - p2[0]) ** 2 +
        (p1[1] - p2[1]) ** 2
    )


def midpoint(p1, p2):
    if p1 is None or p2 is None:
        return None

    return (
        (p1[0] + p2[0]) / 2.0,
        (p1[1] + p2[1]) / 2.0
    )


def get_frame_timestamp_s(frame):
    if not isinstance(frame, dict):
        return None

    try:
        timestamp_s = float(frame["timestamp_ms"]) / 1000.0
    except (KeyError, TypeError, ValueError):
        return None

    return timestamp_s if math.isfinite(timestamp_s) else None


def infer_frame_rate(frames, fallback_fps):
    timed_frames = []
    for index, frame in enumerate(frames):
        timestamp_s = get_frame_timestamp_s(frame)
        if timestamp_s is None:
            continue

        try:
            frame_number = int(frame.get("frame", index))
        except (TypeError, ValueError):
            frame_number = index
        timed_frames.append((frame_number, timestamp_s))

    if len(timed_frames) < 2:
        return fallback_fps

    frame_delta = timed_frames[-1][0] - timed_frames[0][0]
    time_delta = timed_frames[-1][1] - timed_frames[0][1]
    if frame_delta <= 0 or time_delta <= 0:
        return fallback_fps

    return round(frame_delta / time_delta, 2)


# ============================================================
# LOAD LANDMARKS
# ============================================================

def load_landmarks(path):
    with open(
        path,
        "r",
        encoding="utf-8"
    ) as f:

        data = json.load(f)

    if isinstance(data, list):
        return data

    if isinstance(data, dict):

        for key in (
            "frames",
            "landmarks",
            "results",
            "pose_landmarks"
        ):

            if (
                key in data
                and isinstance(data[key], list)
            ):

                return data[key]

    raise ValueError(
        "Could not find a frame/landmark list "
        "in the input JSON."
    )


# ============================================================
# BODY CENTER
# ============================================================

def get_body_center(frame, use_hips=True):
    """
    Calculate a stable body center.

    Preferred:
        shoulder center + hip center (when use_hips is True and hips are visible)

    Fallback:
        shoulder center

    This allows the analyzer to continue working when
    the lower body is outside the camera frame.
    """

    ls_lm = get_landmark(frame, LANDMARKS["left_shoulder"])
    rs_lm = get_landmark(frame, LANDMARKS["right_shoulder"])
    left_shoulder = get_xy(ls_lm) if is_visible(ls_lm) else None
    right_shoulder = get_xy(rs_lm) if is_visible(rs_lm) else None

    shoulder_center = midpoint(
        left_shoulder,
        right_shoulder
    )

    if use_hips:
        lh_lm = get_landmark(frame, LANDMARKS["left_hip"])
        rh_lm = get_landmark(frame, LANDMARKS["right_hip"])
        left_hip = get_xy(lh_lm) if is_visible(lh_lm) else None
        right_hip = get_xy(rh_lm) if is_visible(rh_lm) else None

        hip_center = midpoint(
            left_hip,
            right_hip
        )

        # Full-body center when both shoulders and hips are visible.
        if (
            shoulder_center is not None
            and hip_center is not None
        ):

            return (
                midpoint(
                    shoulder_center,
                    hip_center
                ),
                "full_body"
            )

    # Upper-body fallback.
    if shoulder_center is not None:
        return (
            shoulder_center,
            "upper_body"
        )

    return None, "unavailable"


# ============================================================
# BODY SCALE
# ============================================================

def get_shoulder_width(frame):
    ls_lm = get_landmark(frame, LANDMARKS["left_shoulder"])
    rs_lm = get_landmark(frame, LANDMARKS["right_shoulder"])
    left = get_xy(ls_lm) if is_visible(ls_lm) else None
    right = get_xy(rs_lm) if is_visible(rs_lm) else None

    width = distance_2d(
        left,
        right
    )

    if (
        width is None
        or width < MIN_SHOULDER_WIDTH
    ):

        return None

    return width


# ============================================================
# FRAME MEASUREMENT
# ============================================================

def measure_frame(frame, use_hips=True):
    """
    Extract the body center and body scale from one frame.
    """

    center, mode = get_body_center(
        frame,
        use_hips=use_hips
    )

    shoulder_width = get_shoulder_width(
        frame
    )

    valid = (
        center is not None
        and shoulder_width is not None
    )

    return {
        "center": center,
        "analysis_mode": mode,
        "shoulder_width": shoulder_width,
        "valid": valid
    }


# ============================================================
# MOVEMENT CALCULATION
# ============================================================

def calculate_movement(
    previous,
    current,
    dt_s=1.0 / DEFAULT_FPS,
):
    """
    Calculate normalized body-center displacement per second.

    Dividing by shoulder width reduces camera-distance dependence, and
    dividing by elapsed time removes the frame-rate dependence.
    """

    if (
        not previous["valid"]
        or not current["valid"]
        or not isinstance(dt_s, (int, float))
        or isinstance(dt_s, bool)
        or not math.isfinite(dt_s)
        or dt_s <= 0
    ):

        return None

    previous_center = previous["center"]
    current_center = current["center"]

    shoulder_width = current[
        "shoulder_width"
    ]

    if (
        previous_center is None
        or current_center is None
        or shoulder_width is None
        or shoulder_width <= 0
    ):

        return None

    displacement = distance_2d(
        previous_center,
        current_center
    )

    if displacement is None:
        return None

    return displacement / shoulder_width / dt_s


# ============================================================
# SMOOTHING
# ============================================================

def smooth_values(
    values,
    window_frames
):
    """
    Median smoothing to reduce frame-level noise.
    """

    if window_frames <= 1:
        return values[:]

    result = []

    half = window_frames // 2

    for i in range(len(values)):

        start = max(
            0,
            i - half
        )

        end = min(
            len(values),
            i + half + 1
        )

        window = [
            v
            for v in values[start:end]
            if v is not None
        ]

        if not window:
            result.append(None)

        else:
            result.append(
                median(window)
            )

    return result


# ============================================================
# EVENT HELPERS
# ============================================================

def finish_event(
    events,
    event_type,
    start_index,
    end_index,
    values,
    fps,
    frame_count
):
    """
    Create a detailed movement event.

    Each event contains:
        - frame range
        - timestamps
        - duration
        - mean movement
        - peak movement
        - intensity
    """

    if (
        start_index is None
        or end_index is None
    ):

        return

    if end_index < start_index:
        return

    duration = (
        end_index
        - start_index
        + 1
    ) / fps

    if duration <= 0:
        return

    valid_values = [
        v
        for v in values[
            start_index:end_index + 1
        ]
        if v is not None
    ]

    if not valid_values:
        return

    mean_movement = (
        sum(valid_values)
        / len(valid_values)
    )

    peak_movement = max(
        valid_values
    )

    if event_type == "extreme_movement":
        intensity = "extreme"

    elif event_type == "high_movement":
        intensity = "high"

    else:
        intensity = "moderate"

    event = {

        "event_id": None,

        "type": event_type,

        "intensity": intensity,

        "start_frame": int(
            start_index
        ),

        "end_frame": int(
            end_index
        ),

        "frame_span": int(
            end_index
            - start_index
            + 1
        ),

        "start_time_s": _round(
            start_index / fps,
            3
        ),

        "end_time_s": _round(
            (end_index + 1) / fps,
            3
        ),

        "start_timestamp": _format_timestamp(
            start_index / fps
        ),

        "end_timestamp": _format_timestamp(
            (end_index + 1) / fps
        ),

        "duration_s": _round(
            duration,
            2
        ),

        "duration_timestamp": _format_timestamp(
            duration
        ),

        "mean_movement": _round(
            mean_movement,
            4
        ),

        "peak_movement": _round(
            peak_movement,
            4
        ),
    }

    events.append(
        event
    )


def merge_events(events):
    """
    Merge events of the same type when they are separated
    by only a short gap.

    The merged event keeps:
        - earliest start
        - latest end
        - highest peak
        - weighted-ish mean based on event means
    """

    if not events:
        return []

    events = sorted(
        events,
        key=lambda e: e[
            "start_time_s"
        ]
    )

    merged = [
        events[0].copy()
    ]

    for event in events[1:]:

        previous = merged[-1]

        gap = (
            event["start_time_s"]
            - previous["end_time_s"]
        )

        if (
            event["type"]
            == previous["type"]
            and gap <= MERGE_GAP_S
        ):

            previous_start = (
                previous["start_time_s"]
            )

            previous_end = (
                previous["end_time_s"]
            )

            event_start = (
                event["start_time_s"]
            )

            event_end = (
                event["end_time_s"]
            )

            previous_duration = max(
                previous_end
                - previous_start,
                0.001
            )

            event_duration = max(
                event_end
                - event_start,
                0.001
            )

            total_duration = (
                previous_duration
                + event_duration
            )

            previous["end_frame"] = (
                event["end_frame"]
            )

            previous["frame_span"] = (
                previous["end_frame"]
                - previous["start_frame"]
                + 1
            )

            previous["end_time_s"] = (
                event["end_time_s"]
            )

            previous["end_timestamp"] = (
                event["end_timestamp"]
            )

            previous["duration_s"] = _round(
                previous["end_time_s"]
                - previous["start_time_s"],
                2
            )

            previous["duration_timestamp"] = (
                _format_timestamp(
                    previous["duration_s"]
                )
            )

            previous["mean_movement"] = _round(
                (
                    previous["mean_movement"]
                    * previous_duration
                    +
                    event["mean_movement"]
                    * event_duration
                )
                / total_duration,
                4
            )

            previous["peak_movement"] = max(
                previous["peak_movement"],
                event["peak_movement"]
            )

        else:

            merged.append(
                event.copy()
            )

    return merged


def assign_event_ids(events, prefix="BM"):
    """
    Give every event a stable human-readable ID.
    """

    for index, event in enumerate(
        events,
        start=1
    ):

        event["event_id"] = (
            f"{prefix}_{index:03d}"
        )

    return events


# ============================================================
# EVENT DESCRIPTIONS
# ============================================================

def describe_event(event):
    """
    Generate a concise explanation of a movement event.
    """

    intensity = event.get(
        "intensity",
        "moderate"
    )

    duration = event.get(
        "duration_s",
        0
    )

    mean_movement = event.get(
        "mean_movement",
        0
    )

    peak_movement = event.get(
        "peak_movement",
        0
    )

    start = event.get(
        "start_timestamp",
        "unknown"
    )

    end = event.get(
        "end_timestamp",
        "unknown"
    )

    if intensity == "extreme":

        return (
            f"Very high body displacement occurred "
            f"from {start} to {end} "
            f"({duration:.2f}s), with a peak normalized "
            f"movement of {peak_movement:.3f}. "
            f"This was substantially above the normal "
            f"movement threshold."
        )

    if intensity == "high":

        return (
            f"Higher-intensity body movement occurred "
            f"from {start} to {end} "
            f"({duration:.2f}s), with mean normalized "
            f"movement of {mean_movement:.3f} and peak "
            f"movement of {peak_movement:.3f}."
        )

    return (
        f"Moderate body movement occurred "
        f"from {start} to {end} "
        f"({duration:.2f}s), with mean normalized "
        f"movement of {mean_movement:.3f}."
    )


# ============================================================
# PRIORITY
# ============================================================

def calculate_priority(
    movement_percentage,
    high_percentage,
    extreme_percentage,
    event_count
):
    """
    Determine coaching priority.

    This is intentionally conservative.

    Movement is not automatically considered a problem.
    Priority increases when:
        - movement occupies a meaningful amount of time
        - higher intensity movement is frequent
        - extreme movement is present
    """

    if (
        extreme_percentage >= 1.0
        or extreme_percentage >= 0.5
        and event_count >= 3
    ):

        return "high"

    if (
        high_percentage >= 10.0
        or movement_percentage >= 35.0
        or event_count >= 10
    ):

        return "medium"

    return "low"


# ============================================================
# MAIN ANALYSIS
# ============================================================

def analyze_body_movement(
    frames,
    fps
):

    total_frames = len(
        frames
    )

    if total_frames == 0:
        raise ValueError(
            "No frames found."
        )

    if fps <= 0:
        raise ValueError(
            "FPS must be greater than zero."
        )

    requested_fps = fps
    fps = infer_frame_rate(
        frames,
        fps
    )

    # --------------------------------------------------------
    # Frame measurements
    # --------------------------------------------------------

    # Determine use_hips once per video (hips visible in >= 80% of frames)
    hip_visible_count = 0
    for frame in frames:
        lh = get_landmark(frame, LANDMARKS["left_hip"])
        rh = get_landmark(frame, LANDMARKS["right_hip"])
        if is_visible(lh) and is_visible(rh):
            hip_visible_count += 1
    use_hips = (hip_visible_count / total_frames) >= 0.80

    measurements = [
        measure_frame(frame, use_hips=use_hips)
        for frame in frames
    ]

    raw_movement = [
        None
    ] * total_frames

    for i in range(
        1,
        total_frames
    ):

        previous_time = get_frame_timestamp_s(frames[i - 1])
        current_time = get_frame_timestamp_s(frames[i])
        dt_s = (
            current_time - previous_time
            if (
                previous_time is not None
                and current_time is not None
                and current_time > previous_time
            )
            else 1.0 / fps
        )
        raw_movement[i] = (
            calculate_movement(
                measurements[i - 1],
                measurements[i],
                dt_s,
            )
        )

    # --------------------------------------------------------
    # Smooth movement
    # --------------------------------------------------------

    smoothing_frames = max(
        1,
        int(
            round(
                SMOOTHING_WINDOW_S
                * fps
            )
        )
    )

    smoothed_movement = (
        smooth_values(
            raw_movement,
            smoothing_frames
        )
    )

    # --------------------------------------------------------
    # Basic statistics
    # --------------------------------------------------------

    valid_movement = [
        v
        for v in smoothed_movement
        if v is not None
    ]

    valid_frames = sum(
        1
        for m in measurements
        if m["valid"]
    )

    full_body_frames = sum(
        1
        for m in measurements
        if (
            m["valid"]
            and
            m["analysis_mode"]
            == "full_body"
        )
    )

    upper_body_frames = sum(
        1
        for m in measurements
        if (
            m["valid"]
            and
            m["analysis_mode"]
            == "upper_body"
        )
    )

    unavailable_frames = sum(
        1
        for m in measurements
        if (
            not m["valid"]
            or
            m["analysis_mode"]
            == "unavailable"
        )
    )

    # --------------------------------------------------------
    # Movement percentage
    # --------------------------------------------------------

    movement_frames = sum(
        1
        for v in smoothed_movement
        if (
            v is not None
            and v >= MOVEMENT_ENTER
        )
    )

    high_movement_frames = sum(
        1
        for v in smoothed_movement
        if (
            v is not None
            and v >= HIGH_MOVEMENT_THRESHOLD
        )
    )

    extreme_movement_frames = sum(
        1
        for v in smoothed_movement
        if (
            v is not None
            and
            v >= EXTREME_MOVEMENT_THRESHOLD
        )
    )

    total_valid_movement_frames = (
        len(valid_movement)
    )

    movement_percentage = (
        100.0
        * movement_frames
        / total_valid_movement_frames
        if total_valid_movement_frames
        else 0.0
    )

    high_movement_percentage = (
        100.0
        * high_movement_frames
        / total_valid_movement_frames
        if total_valid_movement_frames
        else 0.0
    )

    extreme_movement_percentage = (
        100.0
        * extreme_movement_frames
        / total_valid_movement_frames
        if total_valid_movement_frames
        else 0.0
    )

    # --------------------------------------------------------
    # Events
    # --------------------------------------------------------

    events = []

    current_type = None
    start_index = None

    for i, value in enumerate(
        smoothed_movement
    ):

        if value is None:

            if current_type is not None:

                finish_event(
                    events,
                    current_type,
                    start_index,
                    i - 1,
                    smoothed_movement,
                    fps,
                    total_frames
                )

                current_type = None
                start_index = None

            continue

        # Determine movement category.
        if (
            value
            >= EXTREME_MOVEMENT_THRESHOLD
        ):

            new_type = (
                "extreme_movement"
            )

        elif (
            value
            >= HIGH_MOVEMENT_THRESHOLD
        ):

            new_type = (
                "high_movement"
            )

        elif (
            value
            >= MOVEMENT_ENTER
        ):

            new_type = (
                "movement"
            )

        else:

            new_type = None

        # Start event.
        if current_type is None:

            if new_type is not None:

                current_type = new_type
                start_index = i

        # Continue / change event.
        else:

            if new_type != current_type:

                finish_event(
                    events,
                    current_type,
                    start_index,
                    i - 1,
                    smoothed_movement,
                    fps,
                    total_frames
                )

                if new_type is not None:

                    current_type = new_type
                    start_index = i

                else:

                    current_type = None
                    start_index = None

    # Finish final event.
    if current_type is not None:

        finish_event(
            events,
            current_type,
            start_index,
            total_frames - 1,
            smoothed_movement,
            fps,
            total_frames
        )

    # --------------------------------------------------------
    # Filter short events
    # --------------------------------------------------------

    filtered_events = []

    for event in events:

        if (
            event["type"]
            == "high_movement"
        ):

            if (
                event["duration_s"]
                >= MIN_HIGH_MOVEMENT_DURATION
            ):

                filtered_events.append(
                    event
                )

        elif (
            event["type"]
            == "extreme_movement"
        ):

            if (
                event["duration_s"]
                >= MIN_EXTREME_MOVEMENT_DURATION
            ):

                filtered_events.append(
                    event
                )

        else:

            if (
                event["duration_s"]
                >= MIN_MOVEMENT_EVENT_S
            ):

                filtered_events.append(
                    event
                )

    events = merge_events(
        filtered_events
    )

    events = assign_event_ids(
        events,
        prefix="BM"
    )

    # Add event descriptions.
    for event in events:

        event["description"] = (
            describe_event(event)
        )

    # --------------------------------------------------------
    # Event groups
    # --------------------------------------------------------

    high_events = [
        e
        for e in events
        if e["type"]
        in (
            "high_movement",
            "extreme_movement"
        )
    ]

    extreme_events = [
        e
        for e in events
        if e["type"]
        == "extreme_movement"
    ]

    normal_movement_events = [
        e
        for e in events
        if e["type"]
        == "movement"
    ]

    # --------------------------------------------------------
    # Movement intensity statistics
    # --------------------------------------------------------

    if valid_movement:

        mean_movement = (
            sum(valid_movement)
            / len(valid_movement)
        )

        median_movement = median(
            valid_movement
        )

        peak_movement = max(
            valid_movement
        )

    else:

        mean_movement = 0.0
        median_movement = 0.0
        peak_movement = 0.0

    # --------------------------------------------------------
    # Analysis mode
    #
    # IMPORTANT:
    # Percentages are calculated only from valid frames.
    # This prevents impossible values such as >100%.
    # --------------------------------------------------------

    if valid_frames > 0:

        full_body_percentage = (
            100.0
            * full_body_frames
            / valid_frames
        )

        upper_body_percentage = (
            100.0
            * upper_body_frames
            / valid_frames
        )

    else:

        full_body_percentage = 0.0
        upper_body_percentage = 0.0

    # --------------------------------------------------------
    # Valid movement duration
    # --------------------------------------------------------

    valid_movement_duration_s = (
        total_valid_movement_frames
        / fps
        if fps > 0
        else 0.0
    )

    total_duration_s = (
        total_frames / fps
    )

    # --------------------------------------------------------
    # Longest events
    # --------------------------------------------------------

    longest_event = (
        max(
            events,
            key=lambda e:
                e["duration_s"]
        )
        if events
        else None
    )

    longest_high_event = (
        max(
            high_events,
            key=lambda e:
                e["duration_s"]
        )
        if high_events
        else None
    )

    # --------------------------------------------------------
    # Event time totals
    # --------------------------------------------------------

    total_event_time_s = sum(
        e["duration_s"]
        for e in events
    )

    total_high_event_time_s = sum(
        e["duration_s"]
        for e in high_events
    )

    total_extreme_event_time_s = sum(
        e["duration_s"]
        for e in extreme_events
    )

    # --------------------------------------------------------
    # Warnings
    # --------------------------------------------------------

    warnings = []

    if upper_body_percentage > 50.0:

        warnings.append(
            "Most valid frames used upper-body movement "
            "because the hips were not reliably visible. "
            "Body movement measurements therefore mainly "
            "represent upper-body movement."
        )

    if unavailable_frames > 0:

        warnings.append(
            f"{unavailable_frames} frame(s) did not contain "
            "enough reliable body landmarks for movement "
            "measurement."
        )

    if movement_percentage < 5.0:

        warnings.append(
            "Observed body movement was limited during the "
            "measurable portions of the recording. This "
            "should be interpreted together with camera "
            "framing and presentation style."
        )

    if valid_frames < total_frames * 0.80:

        warnings.append(
            "Less than 80% of the recording contained "
            "reliable body measurements. Movement findings "
            "should therefore be interpreted cautiously."
        )

    if upper_body_percentage > 80.0:

        warnings.append(
            "The lower body was rarely visible, so this "
            "analysis should be interpreted primarily as "
            "upper-body movement rather than full-body "
            "movement."
        )

    # ========================================================
    # FINDINGS
    # ========================================================

    findings = []

    # --------------------------------------------------------
    # Frequent movement
    # --------------------------------------------------------

    if (
        movement_percentage
        >= SIGNIFICANT_MOVEMENT_PERCENTAGE
    ):

        priority = calculate_priority(
            movement_percentage,
            high_movement_percentage,
            extreme_movement_percentage,
            len(events)
        )

        findings.append({

            "type": "body_movement_pattern",

            "code": "FREQUENT_BODY_MOVEMENT",

            "severity": (
                "attention"
                if priority in (
                    "high",
                    "medium"
                )
                else "information"
            ),

            "priority": priority,

            "message": (
                "Body movement occurred during a "
                "meaningful portion of the measurable "
                "recording."
            ),

            "description": (
                f"Movement was detected during "
                f"{movement_percentage:.1f}% of the "
                f"measurable frames. This indicates "
                f"noticeable body repositioning or "
                f"movement during the presentation, "
                f"but movement itself is not automatically "
                f"a presentation weakness."
            ),

            "evidence": {
                "movement_percentage": round(
                    movement_percentage,
                    2
                ),

                "high_movement_percentage": round(
                    high_movement_percentage,
                    2
                ),

                "extreme_movement_percentage": round(
                    extreme_movement_percentage,
                    2
                ),

                "event_count": len(events),

                "total_event_time_s": round(
                    total_event_time_s,
                    2
                ),

                "total_event_time": _format_timestamp(
                    total_event_time_s
                )
            }
        })

    # --------------------------------------------------------
    # Higher-intensity movement
    # --------------------------------------------------------

    if (
        high_movement_percentage
        >= HIGH_MOVEMENT_SIGNIFICANT_PERCENTAGE
        or high_events
    ):

        priority = calculate_priority(
            movement_percentage,
            high_movement_percentage,
            extreme_movement_percentage,
            len(high_events)
        )

        sample_periods = []

        for event in high_events[:8]:

            sample_periods.append({

                "event_id": event[
                    "event_id"
                ],

                "start_frame": event[
                    "start_frame"
                ],

                "end_frame": event[
                    "end_frame"
                ],

                "start_time_s": event[
                    "start_time_s"
                ],

                "end_time_s": event[
                    "end_time_s"
                ],

                "start_timestamp": event[
                    "start_timestamp"
                ],

                "end_timestamp": event[
                    "end_timestamp"
                ],

                "duration_s": event[
                    "duration_s"
                ],

                "mean_movement": event[
                    "mean_movement"
                ],

                "peak_movement": event[
                    "peak_movement"
                ],

                "intensity": event[
                    "intensity"
                ]
            })

        findings.append({

            "type": "higher_intensity_movement",

            "code": "HIGH_INTENSITY_BODY_MOVEMENT",

            "severity": (
                "attention"
                if priority
                in (
                    "high",
                    "medium"
                )
                else "information"
            ),

            "priority": priority,

            "message": (
                f"{len(high_events)} higher-intensity "
                f"body movement period(s) were detected."
            ),

            "description": (
                f"Higher-intensity movement was detected "
                f"during {high_movement_percentage:.1f}% "
                f"of measurable frames. "
                f"{len(high_events)} distinct higher-intensity "
                f"period(s) were identified."
            ),

            "metrics": {

                "high_movement_percentage": round(
                    high_movement_percentage,
                    2
                ),

                "extreme_movement_percentage": round(
                    extreme_movement_percentage,
                    2
                ),

                "event_count": len(
                    high_events
                ),

                "total_event_time_s": round(
                    total_high_event_time_s,
                    2
                ),

                "longest_period_s": (
                    longest_high_event[
                        "duration_s"
                    ]
                    if longest_high_event
                    else 0.0
                )
            },

            "timing": {
                "periods": sample_periods
            },

            "evidence": (
                "These periods represent body-center "
                "displacement above the higher-intensity "
                "threshold. They are useful examples to "
                "review when deciding whether movement "
                "looks intentional and supportive or "
                "unnecessary and distracting."
            )
        })

    # --------------------------------------------------------
    # Extreme movement
    # --------------------------------------------------------

    if extreme_events:

        extreme_priority = "high"

        extreme_periods = []

        for event in extreme_events:

            extreme_periods.append({

                "event_id": event[
                    "event_id"
                ],

                "start_timestamp": event[
                    "start_timestamp"
                ],

                "end_timestamp": event[
                    "end_timestamp"
                ],

                "start_time_s": event[
                    "start_time_s"
                ],

                "end_time_s": event[
                    "end_time_s"
                ],

                "duration_s": event[
                    "duration_s"
                ],

                "mean_movement": event[
                    "mean_movement"
                ],

                "peak_movement": event[
                    "peak_movement"
                ]
            })

        findings.append({

            "type": "extreme_body_movement",

            "code": "EXTREME_BODY_MOVEMENT",

            "severity": "attention",

            "priority": extreme_priority,

            "message": (
                f"{len(extreme_events)} very high-intensity "
                f"body movement period(s) were detected."
            ),

            "description": (
                "Very high body displacement was detected "
                "during specific periods of the recording. "
                "These moments are worth reviewing because "
                "large repositioning can become distracting "
                "if it is not intentional or connected to "
                "the presentation."
            ),

            "metrics": {

                "event_count": len(
                    extreme_events
                ),

                "extreme_movement_percentage": round(
                    extreme_movement_percentage,
                    2
                ),

                "total_event_time_s": round(
                    total_extreme_event_time_s,
                    2
                ),

                "total_event_time": (
                    _format_timestamp(
                        total_extreme_event_time_s
                    )
                )
            },

            "timing": {
                "periods": extreme_periods
            },

            "evidence": (
                "Extreme movement is based on normalized "
                "body-center displacement relative to "
                "shoulder width. It is not a direct judgment "
                "of presentation quality."
            )
        })

    # --------------------------------------------------------
    # Longest movement period
    # --------------------------------------------------------

    if (
        longest_event is not None
        and longest_event[
            "duration_s"
        ] >= 2.0
    ):

        findings.append({

            "type": "prolonged_body_movement",

            "code": "PROLONGED_BODY_MOVEMENT",

            "severity": "information",

            "priority": "low",

            "message": (
                "A prolonged body-movement period was "
                "detected."
            ),

            "description": (
                f"The longest detected movement period "
                f"lasted {longest_event['duration_s']:.2f}s, "
                f"from "
                f"{longest_event['start_timestamp']} "
                f"to "
                f"{longest_event['end_timestamp']}."
            ),

            "metrics": {

                "duration_s": longest_event[
                    "duration_s"
                ],

                "mean_movement": longest_event[
                    "mean_movement"
                ],

                "peak_movement": longest_event[
                    "peak_movement"
                ]
            },

            "timing": {

                "event_id": longest_event[
                    "event_id"
                ],

                "start_timestamp": longest_event[
                    "start_timestamp"
                ],

                "end_timestamp": longest_event[
                    "end_timestamp"
                ],

                "start_time_s": longest_event[
                    "start_time_s"
                ],

                "end_time_s": longest_event[
                    "end_time_s"
                ]
            },

            "evidence": (
                "A long movement period can represent "
                "natural repositioning, walking, emphasis, "
                "or unnecessary shifting. Review the "
                "timestamp in the original video before "
                "treating it as a coaching issue."
            )
        })

    # --------------------------------------------------------
    # Natural/moderate movement note
    # --------------------------------------------------------

    if (
        movement_percentage >= 5.0
        and not high_events
        and not extreme_events
    ):

        findings.append({

            "type": "moderate_movement",

            "code": "MODERATE_BODY_MOVEMENT",

            "severity": "positive",

            "priority": "low",

            "message": (
                "Body movement was detected without "
                "higher-intensity movement periods."
            ),

            "description": (
                "The measurable movement was mainly within "
                "the normal movement range, with no "
                "higher-intensity periods meeting the "
                "event criteria."
            ),

            "evidence": {

                "movement_percentage": round(
                    movement_percentage,
                    2
                ),

                "high_movement_events": 0,

                "extreme_movement_events": 0
            }
        })

    # --------------------------------------------------------
    # Limited movement
    # --------------------------------------------------------

    if (
        movement_percentage < 5.0
        and valid_movement
    ):

        findings.append({

            "type": "limited_body_movement",

            "code": "LIMITED_BODY_MOVEMENT",

            "severity": "information",

            "priority": "low",

            "message": (
                "Limited body movement was observed."
            ),

            "description": (
                f"Only {movement_percentage:.1f}% of "
                f"measurable frames showed movement above "
                f"the movement threshold. This should not "
                f"automatically be interpreted as poor "
                f"presentation because a stationary delivery "
                f"can be intentional and effective."
            ),

            "evidence": {
                "movement_percentage": round(
                    movement_percentage,
                    2
                ),

                "valid_movement_duration_s": round(
                    valid_movement_duration_s,
                    2
                )
            }
        })

    # ========================================================
    # PRIORITIZED COACHING ISSUES
    # ========================================================

    issue_findings = [
        f
        for f in findings
        if f.get(
            "type"
        ) not in (
            "moderate_movement",
            "limited_body_movement"
        )
    ]

    priority_order = {
        "high": 0,
        "medium": 1,
        "low": 2,
    }

# ========================================================
# SORT PRIORITY ISSUES SAFELY
# ========================================================

    def get_finding_percentage(finding):
        """
        Safely extract the most relevant percentage used
        for sorting findings.

        Some findings store evidence as a dictionary,
        while others may store evidence as text.
        """

        metrics = finding.get(
            "metrics"
        )

        if isinstance(metrics, dict):

            value = metrics.get(
                "high_movement_percentage"
            )

            if value is None:

                value = metrics.get(
                    "extreme_movement_percentage"
                )

            if value is not None:

                try:
                    return float(value)

                except (
                    TypeError,
                    ValueError
                ):
                    pass

        evidence = finding.get(
            "evidence"
        )

        if isinstance(evidence, dict):

            value = evidence.get(
                "movement_percentage",
                0
            )

            try:
                return float(value)

            except (
                TypeError,
                ValueError
            ):
                return 0.0

        # Evidence may be a text explanation.
        return 0.0


    issue_findings.sort(
        key=lambda f: (
            priority_order.get(
                f.get(
                    "priority",
                    "low"
                ),
                3
            ),

            -get_finding_percentage(f)
        )
    )

    priority_issues = []

    for finding in issue_findings:

        priority_issues.append({

            "code": finding.get(
                "code"
            ),

            "priority": finding.get(
                "priority",
                "low"
            ),

            "description": finding.get(
                "description"
            ),

            "message": finding.get(
                "message"
            ),

            "evidence": finding.get(
                "evidence"
            ),

            "timing": finding.get(
                "timing"
            ),

            "metrics": finding.get(
                "metrics"
            )
        })

    # ========================================================
    # COACHING INTERPRETATION
    # ========================================================

    coaching_interpretation = []

    if high_events:

        first_high = high_events[
            0
        ]

        coaching_interpretation.append({

            "issue": (
                "Higher-intensity body movement"
            ),

            "what_it_means": (
                "The body center moved substantially "
                "relative to shoulder width during "
                "specific periods."
            ),

            "presentation_impact": (
                "Intentional movement can add energy and "
                "emphasis, but repeated or unnecessary "
                "large movements may draw attention away "
                "from the speaker's message."
            ),

            "suggested_action": (
                "Review the highlighted periods and keep "
                "large movements when they clearly support "
                "a point. For unnecessary movement, "
                "practice returning to a stable neutral "
                "position between points."
            ),

            "evidence": {
                "event_count": len(
                    high_events
                ),

                "high_movement_percentage": round(
                    high_movement_percentage,
                    2
                ),

                "first_example": {

                    "event_id": first_high[
                        "event_id"
                    ],

                    "start_timestamp": first_high[
                        "start_timestamp"
                    ],

                    "end_timestamp": first_high[
                        "end_timestamp"
                    ]
                }
            }
        })

    if extreme_events:

        coaching_interpretation.append({

            "issue": (
                "Very high body displacement"
            ),

            "what_it_means": (
                "One or more periods contained body "
                "movement substantially above the "
                "extreme movement threshold."
            ),

            "presentation_impact": (
                "If these movements are unrelated to "
                "presentation emphasis, they may appear "
                "restless or distracting."
            ),

            "suggested_action": (
                "Review the exact timestamps. If the "
                "movement was unnecessary, practice "
                "delivering the same sentence while "
                "keeping the torso and body center more "
                "stable."
            ),

            "evidence": {

                "event_count": len(
                    extreme_events
                ),

                "periods": [
                    {
                        "event_id": e[
                            "event_id"
                        ],

                        "start_timestamp": e[
                            "start_timestamp"
                        ],

                        "end_timestamp": e[
                            "end_timestamp"
                        ]
                    }

                    for e in extreme_events
                ]
            }
        })

    if (
        movement_percentage < 5.0
        and valid_movement
    ):

        coaching_interpretation.append({

            "issue": (
                "Limited body movement"
            ),

            "what_it_means": (
                "The body remained relatively stable "
                "during most measurable frames."
            ),

            "presentation_impact": (
                "A stable posture can support confidence "
                "and clarity. Whether it is ideal depends "
                "on the speaker's delivery style and use "
                "of gestures."
            ),

            "suggested_action": (
                "Do not force extra movement. Instead, "
                "focus on purposeful gestures and small "
                "natural shifts when transitioning "
                "between points."
            ),

            "evidence": {
                "movement_percentage": round(
                    movement_percentage,
                    2
                )
            }
        })

    # ========================================================
    # TIMING SUMMARY
    # ========================================================

    timing_summary = {

        "total_duration_s": round(
            total_duration_s,
            3
        ),

        "total_duration": _format_timestamp(
            total_duration_s
        ),

        "valid_measurement_duration_s": round(
            valid_movement_duration_s,
            3
        ),

        "valid_measurement_duration": (
            _format_timestamp(
                valid_movement_duration_s
            )
        ),

        "total_event_time_s": round(
            total_event_time_s,
            3
        ),

        "total_event_time": _format_timestamp(
            total_event_time_s
        ),

        "highest_intensity_period": (
            {
                "event_id": extreme_events[0][
                    "event_id"
                ],
                "start_timestamp": extreme_events[0][
                    "start_timestamp"
                ],
                "end_timestamp": extreme_events[0][
                    "end_timestamp"
                ]
            }
            if extreme_events
            else (
                {
                    "event_id": high_events[0][
                        "event_id"
                    ],
                    "start_timestamp": high_events[0][
                        "start_timestamp"
                    ],
                    "end_timestamp": high_events[0][
                        "end_timestamp"
                    ]
                }
                if high_events
                else None
            )
        ),

        "longest_period": (
            {
                "event_id": longest_event[
                    "event_id"
                ],

                "start_timestamp": longest_event[
                    "start_timestamp"
                ],

                "end_timestamp": longest_event[
                    "end_timestamp"
                ],

                "duration_s": longest_event[
                    "duration_s"
                ],

                "duration": _format_timestamp(
                    longest_event[
                        "duration_s"
                    ]
                )
            }
            if longest_event
            else None
        )
    }

    # ========================================================
    # FRAME MEASUREMENTS
    # ========================================================

    frame_measurements = []

    for i in range(
        total_frames
    ):

        frame_measurements.append({

            "frame": i,

            "time_s": round(
                i / fps,
                3
            ),

            "timestamp": _format_timestamp(
                i / fps
            ),

            "valid": measurements[i][
                "valid"
            ],

            "analysis_mode": measurements[i][
                "analysis_mode"
            ],

            "shoulder_width": (
                round(
                    measurements[i][
                        "shoulder_width"
                    ],
                    5
                )
                if measurements[i][
                    "shoulder_width"
                ] is not None
                else None
            ),

            "body_center": (
                {
                    "x": round(
                        measurements[i][
                            "center"
                        ][0],
                        5
                    ),

                    "y": round(
                        measurements[i][
                            "center"
                        ][1],
                        5
                    )
                }

                if measurements[i][
                    "center"
                ] is not None

                else None
            ),

            "movement": (
                round(
                    smoothed_movement[i],
                    5
                )

                if smoothed_movement[i]
                is not None

                else None
            )
        })

    # ========================================================
    # FINAL RESULT
    # ========================================================

    result = {

        "schema_version": "2.0",

        "analysis": "body_movement",

        "recording": {

            "total_frames": total_frames,

            "fps": fps,

            "requested_fps": requested_fps,

            "duration_s": round(
                total_duration_s,
                3
            ),

            "duration_timestamp": (
                _format_timestamp(
                    total_duration_s
                )
            )
        },

        "overall_summary": {

            "valid_pose_frames": valid_frames,

            "valid_pose_percentage": round(
                100.0
                * valid_frames
                / total_frames,
                2
            ) if total_frames else 0.0,

            "full_body_frames": (
                full_body_frames
            ),

            "upper_body_frames": (
                upper_body_frames
            ),

            "unavailable_frames": (
                unavailable_frames
            ),

            "mean_movement": round(
                mean_movement,
                5
            ),

            "median_movement": round(
                median_movement,
                5
            ),

            "peak_movement": round(
                peak_movement,
                5
            ),

            "movement_percentage": round(
                movement_percentage,
                2
            ),

            "high_movement_percentage": round(
                high_movement_percentage,
                2
            ),

            "extreme_movement_percentage": round(
                extreme_movement_percentage,
                2
            ),

            "movement_event_count": len(
                events
            ),

            "high_movement_event_count": len(
                high_events
            ),

            "extreme_movement_event_count": len(
                extreme_events
            ),

            "total_movement_event_time_s": round(
                total_event_time_s,
                2
            ),

            "longest_movement_event_s": (
                longest_event[
                    "duration_s"
                ]
                if longest_event
                else 0.0
            )
        },

        "analysis_mode_distribution_pct": {

            "full_body": round(
                full_body_percentage,
                2
            ),

            "upper_body": round(
                upper_body_percentage,
                2
            )
        },

        "movement_events": events,

        "timing_summary": timing_summary,

        "findings": findings,

        "priority_issues": priority_issues,

        "coaching_interpretation": (
            coaching_interpretation
        ),

        "warnings": warnings,

        "frame_measurements": (
            frame_measurements
        ),

        "analysis_config": {

            "movement_unit": "shoulder_widths_per_second",

            "movement_threshold_reference_fps": (
                MOVEMENT_THRESHOLD_REFERENCE_FPS
            ),

            "min_visibility": (
                MIN_VISIBILITY
            ),

            "min_shoulder_width": (
                MIN_SHOULDER_WIDTH
            ),

            "movement_enter": (
                MOVEMENT_ENTER
            ),

            "movement_exit": (
                MOVEMENT_EXIT
            ),

            "high_movement_threshold": (
                HIGH_MOVEMENT_THRESHOLD
            ),

            "extreme_movement_threshold": (
                EXTREME_MOVEMENT_THRESHOLD
            ),

            "smoothing_window_s": (
                SMOOTHING_WINDOW_S
            ),

            "min_high_movement_duration_s": (
                MIN_HIGH_MOVEMENT_DURATION
            ),

            "min_extreme_movement_duration_s": (
                MIN_EXTREME_MOVEMENT_DURATION
            ),

            "merge_gap_s": (
                MERGE_GAP_S
            ),

            "min_movement_event_s": (
                MIN_MOVEMENT_EVENT_S
            )
        }
    }

    return result


# ============================================================
# COMMAND LINE
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description=(
            "Analyze body movement from "
            "MediaPipe pose landmarks."
        )
    )

    parser.add_argument(
        "input",
        help="Path to landmarks.json"
    )

    parser.add_argument(
        "--fps",
        type=float,
        default=DEFAULT_FPS,
        help="Video FPS"
    )

    parser.add_argument(
        "-o",
        "--output",
        required=True,
        help="Output JSON path"
    )

    args = parser.parse_args()

    input_path = Path(
        args.input
    )

    output_path = Path(
        args.output
    )

    if not input_path.exists():

        raise FileNotFoundError(
            f"Input file not found: "
            f"{input_path}"
        )

    if args.fps <= 0:

        raise ValueError(
            "FPS must be greater than zero."
        )

    print(
        "Loading landmarks..."
    )

    frames = load_landmarks(
        input_path
    )

    print(
        f"Total frames found: "
        f"{len(frames)}"
    )

    result = analyze_body_movement(
        frames,
        args.fps
    )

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
            indent=2,
            default=lambda obj: sorted(obj) if isinstance(obj, set) else str(obj)
        )

    summary = result[
        "overall_summary"
    ]

    print()
    print(
        "Body Movement Analysis Complete"
    )
    print(
        "--------------------------------"
    )

    print(
        f"Total frames: "
        f"{summary['valid_pose_frames']} valid / "
        f"{summary['valid_pose_percentage']:.1f}%"
    )

    print(
        f"Movement detected: "
        f"{summary['movement_percentage']:.1f}%"
    )

    print(
        f"High movement: "
        f"{summary['high_movement_percentage']:.1f}%"
    )

    print(
        f"Extreme movement: "
        f"{summary['extreme_movement_percentage']:.1f}%"
    )

    print(
        f"Movement events: "
        f"{summary['movement_event_count']}"
    )

    print(
        f"High movement events: "
        f"{summary['high_movement_event_count']}"
    )

    print(
        f"Extreme movement events: "
        f"{summary['extreme_movement_event_count']}"
    )

    print(
        f"Full-body analysis: "
        f"{result['analysis_mode_distribution_pct']['full_body']:.1f}%"
    )

    print(
        f"Upper-body analysis: "
        f"{result['analysis_mode_distribution_pct']['upper_body']:.1f}%"
    )

    # --------------------------------------------------------
    # Show most important timestamps
    # --------------------------------------------------------

    if result["movement_events"]:

        print()
        print(
            "Important movement periods:"
        )

        for event in result[
            "movement_events"
        ][:10]:

            print(
                f"  - "
                f"{event['event_id']}: "
                f"{event['start_timestamp']} -> "
                f"{event['end_timestamp']} "
                f"({event['intensity']}, "
                f"{event['duration_s']:.2f}s)"
            )

    # --------------------------------------------------------
    # Warnings
    # --------------------------------------------------------

    if result["warnings"]:

        print()
        print(
            "Warnings:"
        )

        for warning in result[
            "warnings"
        ]:

            print(
                f"  - {warning}"
            )

    # --------------------------------------------------------
    # Findings
    # --------------------------------------------------------

    if result["findings"]:

        print()
        print(
            "Findings:"
        )

        for finding in result[
            "findings"
        ]:

            print(
                f"  - "
                f"{finding.get('message', '')}"
            )

    print()
    print(
        f"Output saved to: "
        f"{output_path}"
    )


if __name__ == "__main__":
    main()
