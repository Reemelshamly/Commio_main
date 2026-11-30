import json
import argparse
import math
from pathlib import Path
from collections import deque
from statistics import median

if __package__:
    from .rubric import BANDS
else:
    from rubric import BANDS


# ============================================================
# CONFIGURATION
# ============================================================

DEFAULT_FPS = 24.0

MIN_VISIBILITY = 0.50
MIN_SHOULDER_WIDTH = 0.04

# Movement thresholds are normalized by shoulder width
MOVEMENT_ENTER = 0.04
MOVEMENT_EXIT = 0.025
PODIUM_DEPTH_BELOW_SHOULDERS = 1.35
HEAD_ZONE_HALF_WIDTH_SW = 0.9
HEAD_ZONE_BELOW_NOSE_SW = 0.35
HEAD_ZONE_ABOVE_NOSE_SW = 1.2

# Large gesture
LARGE_MOVEMENT_THRESHOLD = 0.12
MIN_LARGE_GESTURE_DURATION = 0.20

# Extreme gesture
MAX_PLAUSIBLE_MOVEMENT = 0.60
EXTREME_MOVEMENT_THRESHOLD = 0.35
MIN_EXTREME_GESTURE_DURATION = 0.08

# Stationary hands
STATIONARY_THRESHOLD = 0.025
MIN_STATIONARY_DURATION = 1.50

# Repetition
REPETITION_WINDOW_S = 2.50
MIN_BURSTS_FOR_REPETITION = 3

# Actual POSE tracking gap
MAX_POSE_GAP_S = 1.0

MERGE_GAP_S = 0.50
MIN_MOVEMENT_EVENT_S = 0.20

# Visibility interpretation
ADEQUATE_HAND_VISIBILITY_PCT = 50.0
LIMITED_HAND_VISIBILITY_PCT = 50.0


# ============================================================
# LANDMARK INDICES
# ============================================================

LANDMARKS = {
    "nose": 0,
    "left_ear": 7,
    "right_ear": 8,
    "left_shoulder": 11,
    "right_shoulder": 12,
    "left_elbow": 13,
    "right_elbow": 14,
    "left_wrist": 15,
    "right_wrist": 16,
}


# ============================================================
# BASIC HELPERS
# ============================================================

def get_landmark(landmarks, index):
    """
    Safely return a landmark.
    """

    if landmarks is None:
        return None

    if index < 0 or index >= len(landmarks):
        return None

    return landmarks[index]


def get_visibility(landmark):
    """
    Return landmark visibility.
    """

    if landmark is None:
        return 0.0

    return float(
        landmark.get("visibility", 0.0)
    )


def is_visible(
    landmark,
    threshold=MIN_VISIBILITY
):
    """
    Check whether a landmark is reliably visible.
    """

    return (
        landmark is not None
        and get_visibility(landmark) >= threshold
    )


def distance_2d(a, b):
    """
    Euclidean distance between pixel-scaled landmarks.
    """

    if a is None or b is None:
        return None

    dx = (
        float(a["x"])
        - float(b["x"])
    )

    dy = (
        float(a["y"])
        - float(b["y"])
    )

    return math.sqrt(
        dx * dx
        + dy * dy
    )


def midpoint(a, b):
    """
    Midpoint between two landmarks.
    """

    if a is None or b is None:
        return None

    return {
        "x": (
            float(a["x"])
            + float(b["x"])
        ) / 2.0,

        "y": (
            float(a["y"])
            + float(b["y"])
        ) / 2.0,
    }


def scale_landmarks(landmarks, width, height):
    """
    Convert normalized landmark x/y coordinates to video pixels.
    """

    if landmarks is None:
        return None

    scaled = []
    for landmark in landmarks:
        if not isinstance(landmark, dict):
            scaled.append(landmark)
            continue

        point = landmark.copy()
        if point.get("x") is not None:
            point["x"] = float(point["x"]) * width
        if point.get("y") is not None:
            point["y"] = float(point["y"]) * height
        scaled.append(point)

    return scaled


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


def clean_movement(movement, history):
    if movement is None or movement > MAX_PLAUSIBLE_MOVEMENT:
        history.clear()
        return None

    history.append(movement)
    return median(history)


def clamp(
    value,
    minimum,
    maximum
):
    return max(
        minimum,
        min(maximum, value)
    )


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

    seconds = max(
        0.0,
        float(seconds)
    )

    minutes = int(
        seconds // 60
    )

    remaining = (
        seconds
        - minutes * 60
    )

    return (
        f"{minutes:02d}:"
        f"{remaining:05.2f}"
    )


def _priority_from_percentage(
    percentage,
    high_threshold=20.0,
    medium_threshold=10.0
):
    """
    Convert percentage of valid analysis time into
    a coaching priority.

    These priorities are intended to help Qwen and the
    frontend decide what should be emphasized.

    They do NOT mean that a behavior is automatically bad.
    """

    percentage = float(
        percentage or 0.0
    )

    if percentage >= high_threshold:
        return "high"

    if percentage >= medium_threshold:
        return "medium"

    return "low"


def _large_gesture_strength_eligible(self_touch_pct, anchored_pct):
    values = {
        "self_touch_pct": self_touch_pct,
        "anchored_pct": anchored_pct,
    }
    return all(
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and 0 <= value <= BANDS[metric].good
        for metric, value in values.items()
    )


def _union_event_duration(events, minimum_event_s=0.0):
    intervals = []
    for event in events:
        duration = event.get("duration_s")
        start_s = event.get("start_time_s")
        end_s = event.get("end_time_s")
        if (
            not isinstance(duration, (int, float))
            or duration < minimum_event_s
            or not isinstance(start_s, (int, float))
            or not isinstance(end_s, (int, float))
            or end_s <= start_s
        ):
            continue
        intervals.append((float(start_s), float(end_s)))

    intervals.sort()
    total_s = 0.0
    current_start = None
    current_end = None
    for start_s, end_s in intervals:
        if current_end is None:
            current_start, current_end = start_s, end_s
        elif start_s <= current_end:
            current_end = max(current_end, end_s)
        else:
            total_s += current_end - current_start
            current_start, current_end = start_s, end_s

    if current_end is not None:
        total_s += current_end - current_start
    return total_s


# ============================================================
# INPUT LOADING
# ============================================================

def load_landmarks(path):
    """
    Supports the landmark JSON formats used by the project.
    """

    with open(
        path,
        "r",
        encoding="utf-8"
    ) as f:

        data = json.load(f)

    # --------------------------------------------------------
    # Format 1:
    # Direct list of frames
    # --------------------------------------------------------

    if isinstance(data, list):
        return data

    # --------------------------------------------------------
    # Format 2:
    # {"frames": [...]}
    # --------------------------------------------------------

    if isinstance(data, dict):

        if isinstance(
            data.get("frames"),
            list
        ):
            return data["frames"]

        # ----------------------------------------------------
        # Format 3:
        # {"landmarks": [...]}
        # ----------------------------------------------------

        if isinstance(
            data.get("landmarks"),
            list
        ):
            return data["landmarks"]

    raise ValueError(
        "Unsupported landmarks JSON format. "
        "Expected a list, {'frames': [...]}, or "
        "{'landmarks': [...]}"
    )


def load_posture_events(path):
    """
    Read posture events needed to filter reading-related hand movement.
    """

    with open(
        path,
        "r",
        encoding="utf-8"
    ) as f:
        data = json.load(f)

    if not isinstance(data, dict):
        raise ValueError(
            "Posture analysis JSON must contain an object."
        )

    events = data.get("posture_events")
    if not isinstance(events, list):
        raise ValueError(
            "Posture analysis JSON must contain a posture_events list."
        )

    return events


# ============================================================
# FRAME EXTRACTION
# ============================================================

def extract_landmarks_from_frame(frame):
    """
    Extract landmark list from a frame.

    Supports:
        frame["landmarks"]
        frame["pose_landmarks"]
        frame["results"]["pose_landmarks"]
    """

    if isinstance(frame, list):
        return frame

    if not isinstance(frame, dict):
        return None

    if isinstance(
        frame.get("landmarks"),
        list
    ):
        return frame["landmarks"]

    if isinstance(
        frame.get("pose_landmarks"),
        list
    ):
        return frame["pose_landmarks"]

    results = frame.get("results")

    if isinstance(results, dict):

        if isinstance(
            results.get("pose_landmarks"),
            list
        ):
            return results["pose_landmarks"]

    return None


# ============================================================
# POSE STATUS
# ============================================================

def determine_pose_status(landmarks):
    """
    Determine whether the body is reliably detected.

    This is intentionally based on the shoulders.

    If shoulders are visible:
        pose_available = True

    Even if wrists are missing:
        pose_available remains True.

    This lets us distinguish:

        HANDS OUT OF FRAME

    from:

        ACTUAL POSE TRACKING FAILURE
    """

    if landmarks is None:
        return False

    left_shoulder = get_landmark(
        landmarks,
        LANDMARKS["left_shoulder"]
    )

    right_shoulder = get_landmark(
        landmarks,
        LANDMARKS["right_shoulder"]
    )

    left_visible = is_visible(
        left_shoulder
    )

    right_visible = is_visible(
        right_shoulder
    )

    # Both shoulders are preferred.
    if (
        left_visible
        and right_visible
    ):
        return True

    # One visible shoulder still gives
    # partial body tracking.
    if (
        left_visible
        or right_visible
    ):
        return True

    return False


# ============================================================
# SHOULDER WIDTH
# ============================================================

def calculate_shoulder_width(
    landmarks,
    min_width_px
):
    """
    Calculate shoulder width in pixels.
    """

    left_shoulder = get_landmark(
        landmarks,
        LANDMARKS["left_shoulder"]
    )

    right_shoulder = get_landmark(
        landmarks,
        LANDMARKS["right_shoulder"]
    )

    if not is_visible(left_shoulder):
        return None

    if not is_visible(right_shoulder):
        return None

    width = distance_2d(
        left_shoulder,
        right_shoulder
    )

    if width is None:
        return None

    if width < min_width_px:
        return None

    return width


# ============================================================
# HAND VISIBILITY
# ============================================================

def determine_hand_visibility(landmarks):
    """
    Determine visibility of left and right wrists.

    Returns:
        left_visible
        right_visible
        both_visible
        neither_visible
    """

    if landmarks is None:
        return (
            False,
            False,
            False,
            False,
        )

    left_wrist = get_landmark(
        landmarks,
        LANDMARKS["left_wrist"]
    )

    right_wrist = get_landmark(
        landmarks,
        LANDMARKS["right_wrist"]
    )

    left_visible = is_visible(
        left_wrist
    )

    right_visible = is_visible(
        right_wrist
    )

    both_visible = (
        left_visible
        and right_visible
    )

    neither_visible = (
        not left_visible
        and not right_visible
    )

    return (
        left_visible,
        right_visible,
        both_visible,
        neither_visible,
    )


# ============================================================
# HAND POSITION
# ============================================================

def get_hand_position(
    landmarks,
    side
):
    """
    Return wrist position for left/right hand
    only if visible.
    """

    if landmarks is None:
        return None

    if side == "left":
        index = LANDMARKS["left_wrist"]
    else:
        index = LANDMARKS["right_wrist"]

    wrist = get_landmark(
        landmarks,
        index
    )

    if not is_visible(wrist):
        return None

    return {
        "x": float(wrist["x"]),
        "y": float(wrist["y"]),
    }


# ============================================================
# NORMALIZED HAND MOVEMENT
# ============================================================

def calculate_normalized_movement(
    previous,
    current,
    shoulder_width
):
    """
    Calculate wrist movement normalized by shoulder width.
    """

    if previous is None or current is None:
        return None

    if shoulder_width is None:
        return None

    movement = distance_2d(
        previous,
        current
    )

    if movement is None:
        return None

    return (
        movement
        / shoulder_width
    )


def is_self_touch(
    wrist,
    landmarks,
    shoulder_width
):
    """
    Check whether a visible wrist is within the head area.
    """

    if wrist is None or shoulder_width is None:
        return False

    nose = get_landmark(
        landmarks,
        LANDMARKS["nose"]
    )
    if not is_visible(nose):
        return False

    dx = abs(
        float(wrist["x"]) - float(nose["x"])
    ) / shoulder_width
    dy = (
        float(wrist["y"]) - float(nose["y"])
    ) / shoulder_width

    return (
        dx <= HEAD_ZONE_HALF_WIDTH_SW
        and -HEAD_ZONE_ABOVE_NOSE_SW
        <= dy
        <= HEAD_ZONE_BELOW_NOSE_SW
    )


def is_looking_down_at(
    timestamp,
    posture_events
):
    """
    Check whether a posture event marks this time as looking down.
    """

    for event in posture_events:

        if event.get("type") != "PROLONGED_LOOKING_DOWN":
            continue

        start_s = event.get(
            "start_time_s",
            event.get("start_s")
        )
        end_s = event.get(
            "end_time_s",
            event.get("end_s")
        )

        if start_s is None or end_s is None:
            continue

        if float(start_s) <= timestamp <= float(end_s):
            return True

    return False


def classify_non_gesture_movement(
    wrist,
    landmarks,
    shoulder_width,
    timestamp,
    movement,
    posture_events
):
    """
    Identify self-touch and likely reading/podium interactions.
    """

    if is_self_touch(
        wrist,
        landmarks,
        shoulder_width
    ):
        return "SELF_TOUCH"

    if (
        wrist is None
        or shoulder_width is None
        or not is_looking_down_at(
            timestamp,
            posture_events
        )
    ):
        return None

    shoulders_midpoint = midpoint(
        get_landmark(
            landmarks,
            LANDMARKS["left_shoulder"]
        ),
        get_landmark(
            landmarks,
            LANDMARKS["right_shoulder"]
        )
    )

    if shoulders_midpoint is None:
        return None

    podium_zone_y = (
        shoulders_midpoint["y"]
        + PODIUM_DEPTH_BELOW_SHOULDERS
        * shoulder_width
    )

    if float(wrist["y"]) < podium_zone_y:
        return None

    if (
        movement is None
        or movement <= STATIONARY_THRESHOLD
    ):
        return "HAND_ON_PODIUM"

    return "BOOK_PAGE_TURN"


def update_non_gesture_event(
    events,
    current_event,
    event_type,
    hand,
    timestamp,
    movement
):
    """
    Track contiguous non-gesture classifications for evidence.
    """

    if (
        current_event is not None
        and current_event["type"] == event_type
    ):
        current_event["peak_movement"] = max(
            current_event.get("peak_movement", 0.0),
            movement or 0.0
        )
        return current_event

    if current_event is not None:
        close_event(
            events,
            current_event,
            timestamp,
            0.0
        )

    if event_type is None:
        return None

    return {
        "type": event_type,
        "hand": hand,
        "start_s": round(timestamp, 3),
        "peak_movement": round(movement or 0.0, 4),
    }


# ============================================================
# EVENT HELPERS
# ============================================================

def close_event(
    events,
    current_event,
    end_time,
    minimum_duration=MIN_MOVEMENT_EVENT_S
):
    """
    Close an event and append it if it satisfies
    the requested minimum duration.
    """

    if current_event is None:
        return

    current_event["end_s"] = round(
        end_time,
        3
    )

    current_event["duration_s"] = round(
        current_event["end_s"]
        - current_event["start_s"],
        3
    )

    if (
        current_event["duration_s"]
        >= minimum_duration
    ):
        events.append(
            current_event
        )


def merge_events(events):
    """
    Merge events that are very close together.

    Events are merged only when they belong to the same
    hand and same event type.
    """

    if not events:
        return []

    events = sorted(
        events,
        key=lambda x: x["start_s"]
    )

    merged = [
        events[0].copy()
    ]

    for event in events[1:]:

        previous = merged[-1]

        gap = (
            event["start_s"]
            - previous["end_s"]
        )

        if (
            gap <= MERGE_GAP_S
            and event["hand"]
            == previous["hand"]
            and event["type"]
            == previous["type"]
        ):

            previous["end_s"] = max(
                previous["end_s"],
                event["end_s"]
            )

            previous["duration_s"] = round(
                previous["end_s"]
                - previous["start_s"],
                3
            )

            previous["peak_movement"] = max(
                previous.get(
                    "peak_movement",
                    0.0
                ),
                event.get(
                    "peak_movement",
                    0.0
                )
            )

        else:

            merged.append(
                event.copy()
            )

    return merged


def enrich_event(
    event,
    event_id,
    description
):
    """
    Add presentation-friendly metadata to an event.
    """

    start_s = float(
        event.get(
            "start_s",
            0.0
        )
    )

    end_s = float(
        event.get(
            "end_s",
            start_s
        )
    )

    duration_s = float(
        event.get(
            "duration_s",
            max(
                0.0,
                end_s - start_s
            )
        )
    )

    return {
        "event_id": event_id,

        "type": event.get(
            "type"
        ),

        "hand": event.get(
            "hand"
        ),

        "start_time_s": round(
            start_s,
            3
        ),

        "end_time_s": round(
            end_s,
            3
        ),

        "start_timestamp": (
            _format_timestamp(start_s)
        ),

        "end_timestamp": (
            _format_timestamp(end_s)
        ),

        "duration_s": round(
            duration_s,
            2
        ),

        "duration_timestamp": (
            _format_timestamp(duration_s)
        ),

        "peak_movement": round(
            float(
                event.get(
                    "peak_movement",
                    0.0
                )
            ),
            4
        ),

        "description": description,
    }


# ============================================================
# MAIN ANALYSIS
# ============================================================

def analyze_gestures(
    frames,
    fps,
    posture_events=None,
    frame_width=1280,
    frame_height=720
):
    """
    Main gesture analysis.

    IMPORTANT DISTINCTION:

    A) Pose tracking gap:
       Shoulders/body are not detected.

    B) Hands not visible:
       Shoulders/body are detected but wrists are not visible.

    C) Hand movement:
       Calculated only while the corresponding wrist is visible.
    """

    total_frames = len(frames)

    if total_frames == 0:
        raise ValueError(
            "No frames found."
        )

    if fps <= 0:
        raise ValueError(
            "FPS must be greater than zero."
        )
    if frame_width <= 0 or frame_height <= 0:
        raise ValueError(
            "Frame width and height must be greater than zero."
        )

    requested_fps = fps
    fps = infer_frame_rate(
        frames,
        fps
    )
    frame_timestamps_s = [
        get_frame_timestamp_s(frame)
        for frame in frames
    ]
    frame_timestamps_s = [
        timestamp
        if timestamp is not None
        else index / fps
        for index, timestamp in enumerate(frame_timestamps_s)
    ]

    if posture_events is None:
        posture_events = []
    elif not isinstance(posture_events, list):
        raise TypeError(
            "posture_events must be a list of posture event objects."
        )

    frame_duration = 1.0 / fps
    min_shoulder_width_px = MIN_SHOULDER_WIDTH * frame_width

    # --------------------------------------------------------
    # Counters
    # --------------------------------------------------------

    valid_pose_frames = 0

    left_visible_frames = 0
    right_visible_frames = 0
    both_visible_frames = 0

    left_movement_frames = 0
    right_movement_frames = 0
    both_movement_frames = 0

    large_movement_frames = 0
    excluded_self_touch_frames = 0
    excluded_page_or_podium_frames = 0

    # --------------------------------------------------------
    # Event lists
    # --------------------------------------------------------

    movement_events = []

    large_gesture_events = []

    extreme_gesture_events = []

    stationary_periods = []

    repetitive_periods = []

    pose_tracking_gaps = []

    hand_visibility_gaps = []

    non_gesture_events = []

    # --------------------------------------------------------
    # Current states
    # --------------------------------------------------------

    current_left_movement = None
    current_right_movement = None

    current_left_large = None
    current_right_large = None

    current_left_extreme = None
    current_right_extreme = None

    current_left_stationary = None
    current_right_stationary = None

    current_pose_gap = None

    current_hand_gap = None
    current_left_non_gesture = None
    current_right_non_gesture = None

    # --------------------------------------------------------
    # Previous visible wrist positions
    # --------------------------------------------------------

    previous_left_position = None
    previous_right_position = None
    left_movement_history = deque(maxlen=3)
    right_movement_history = deque(maxlen=3)

    # --------------------------------------------------------
    # Repetition detection
    # --------------------------------------------------------

    left_bursts = deque()
    right_bursts = deque()
    previous_left_large = False
    previous_right_large = False

    # --------------------------------------------------------
    # Frame measurements
    # --------------------------------------------------------

    frame_measurements = []

    # --------------------------------------------------------
    # Loop through frames
    # --------------------------------------------------------

    for frame_index, frame in enumerate(frames):

        timestamp = frame_timestamps_s[frame_index]

        landmarks = (
            scale_landmarks(
                extract_landmarks_from_frame(frame),
                frame_width,
                frame_height
            )
        )

        pose_available = (
            determine_pose_status(
                landmarks
            )
        )

        # ====================================================
        # POSE TRACKING STATUS
        # ====================================================

        if pose_available:

            valid_pose_frames += 1

            # Close actual pose tracking gap
            if current_pose_gap is not None:

                current_pose_gap["end_s"] = round(
                    timestamp,
                    3
                )

                current_pose_gap["duration_s"] = round(
                    current_pose_gap["end_s"]
                    - current_pose_gap["start_s"],
                    3
                )

                if (
                    current_pose_gap["duration_s"]
                    >= MAX_POSE_GAP_S
                ):
                    pose_tracking_gaps.append(
                        current_pose_gap
                    )

                current_pose_gap = None

        else:

            # Start / continue actual pose tracking gap
            if current_pose_gap is None:

                current_pose_gap = {
                    "start_s": round(
                        timestamp,
                        3
                    ),

                    "type": (
                        "pose_tracking_gap"
                    ),

                    "reason": (
                        "Body landmarks, especially "
                        "shoulders, were not reliably "
                        "detected."
                    ),
                }

            # No pose means we cannot analyze hands
            current_left_non_gesture = (
                update_non_gesture_event(
                    non_gesture_events,
                    current_left_non_gesture,
                    None,
                    "left",
                    timestamp,
                    None
                )
            )
            current_right_non_gesture = (
                update_non_gesture_event(
                    non_gesture_events,
                    current_right_non_gesture,
                    None,
                    "right",
                    timestamp,
                    None
                )
            )
            previous_left_position = None
            previous_right_position = None
            left_movement_history.clear()
            right_movement_history.clear()
            left_bursts.clear()
            right_bursts.clear()
            previous_left_large = False
            previous_right_large = False

            frame_measurements.append({
                "frame": frame_index,

                "time_s": round(
                    timestamp,
                    3
                ),

                "timestamp": (
                    _format_timestamp(
                        timestamp
                    )
                ),

                "pose_available": False,

                "left_hand_visible": False,

                "right_hand_visible": False,

                "both_hands_visible": False,

                "hand_status": (
                    "pose_not_detected"
                ),
            })

            continue

        # ====================================================
        # HAND VISIBILITY
        # ====================================================

        (
            left_visible,
            right_visible,
            both_visible,
            neither_visible,
        ) = determine_hand_visibility(
            landmarks
        )

        if left_visible:
            left_visible_frames += 1

        if right_visible:
            right_visible_frames += 1

        if both_visible:
            both_visible_frames += 1

        # ====================================================
        # HAND VISIBILITY GAP
        # ====================================================

        # This is NOT a pose tracking gap.
        #
        # If body is detected but neither hand is visible,
        # classify this as hands not visible in the frame.

        if neither_visible:

            if current_hand_gap is None:

                current_hand_gap = {
                    "start_s": round(
                        timestamp,
                        3
                    ),

                    "type": (
                        "hands_not_visible"
                    ),

                    "reason": (
                        "Pose was detected, but neither "
                        "wrist was reliably visible in "
                        "the camera frame."
                    ),
                }

        else:

            if current_hand_gap is not None:

                current_hand_gap["end_s"] = round(
                    timestamp,
                    3
                )

                current_hand_gap["duration_s"] = round(
                    current_hand_gap["end_s"]
                    - current_hand_gap["start_s"],
                    3
                )

                current_hand_gap[
                    "start_timestamp"
                ] = _format_timestamp(
                    current_hand_gap[
                        "start_s"
                    ]
                )

                current_hand_gap[
                    "end_timestamp"
                ] = _format_timestamp(
                    current_hand_gap[
                        "end_s"
                    ]
                )

                hand_visibility_gaps.append(
                    current_hand_gap
                )

                current_hand_gap = None

        # ====================================================
        # SHOULDER WIDTH
        # ====================================================

        shoulder_width = (
            calculate_shoulder_width(
                landmarks,
                min_shoulder_width_px
            )
        )

        # ====================================================
        # HAND POSITIONS
        # ====================================================

        current_left_position = (
            get_hand_position(
                landmarks,
                "left"
            )
        )

        current_right_position = (
            get_hand_position(
                landmarks,
                "right"
            )
        )

        # ====================================================
        # LEFT HAND MOVEMENT
        # ====================================================

        left_movement = None

        if (
            left_visible
            and current_left_position is not None
            and previous_left_position is not None
            and shoulder_width is not None
        ):

            left_movement = (
                calculate_normalized_movement(
                    previous_left_position,
                    current_left_position,
                    shoulder_width
                )
            )

        # ====================================================
        # RIGHT HAND MOVEMENT
        # ====================================================

        right_movement = None

        if (
            right_visible
            and current_right_position is not None
            and previous_right_position is not None
            and shoulder_width is not None
        ):

            right_movement = (
                calculate_normalized_movement(
                    previous_right_position,
                    current_right_position,
                    shoulder_width
                )
            )

        left_movement = clean_movement(
            left_movement,
            left_movement_history
        )
        right_movement = clean_movement(
            right_movement,
            right_movement_history
        )

        left_non_gesture = classify_non_gesture_movement(
            current_left_position,
            landmarks,
            shoulder_width,
            timestamp,
            left_movement,
            posture_events
        )
        right_non_gesture = classify_non_gesture_movement(
            current_right_position,
            landmarks,
            shoulder_width,
            timestamp,
            right_movement,
            posture_events
        )

        current_left_non_gesture = update_non_gesture_event(
            non_gesture_events,
            current_left_non_gesture,
            left_non_gesture,
            "left",
            timestamp,
            left_movement
        )
        current_right_non_gesture = update_non_gesture_event(
            non_gesture_events,
            current_right_non_gesture,
            right_non_gesture,
            "right",
            timestamp,
            right_movement
        )

        if left_non_gesture == "SELF_TOUCH":
            excluded_self_touch_frames += 1
        elif left_non_gesture is not None:
            excluded_page_or_podium_frames += 1

        if right_non_gesture == "SELF_TOUCH":
            excluded_self_touch_frames += 1
        elif right_non_gesture is not None:
            excluded_page_or_podium_frames += 1

        if left_non_gesture is not None:
            left_movement = None
            left_bursts.clear()
            left_movement_history.clear()
        if right_non_gesture is not None:
            right_movement = None
            right_bursts.clear()
            right_movement_history.clear()

        # ====================================================
        # MOVEMENT STATE
        # ====================================================

        left_is_moving = (
            left_movement is not None
            and left_movement >= MOVEMENT_ENTER
        )

        right_is_moving = (
            right_movement is not None
            and right_movement >= MOVEMENT_ENTER
        )

        if left_is_moving:
            left_movement_frames += 1

        if right_is_moving:
            right_movement_frames += 1

        if (
            left_is_moving
            and right_is_moving
        ):
            both_movement_frames += 1

        # ====================================================
        # LARGE MOVEMENT
        # ====================================================

        left_large = (
            left_movement is not None
            and left_movement
            >= LARGE_MOVEMENT_THRESHOLD
        )

        right_large = (
            right_movement is not None
            and right_movement
            >= LARGE_MOVEMENT_THRESHOLD
        )

        if left_large:
            large_movement_frames += 1

        if right_large:
            large_movement_frames += 1

        # ====================================================
        # LEFT MOVEMENT EVENT
        # ====================================================

        if (
            left_visible
            and left_is_moving
        ):

            if current_left_movement is None:

                current_left_movement = {
                    "type": "movement",

                    "hand": "left",

                    "start_s": round(
                        timestamp,
                        3
                    ),

                    "peak_movement": round(
                        left_movement or 0.0,
                        4
                    ),
                }

            else:

                current_left_movement[
                    "peak_movement"
                ] = max(
                    current_left_movement[
                        "peak_movement"
                    ],
                    left_movement or 0.0
                )

        else:

            if current_left_movement is not None:

                close_event(
                    movement_events,
                    current_left_movement,
                    timestamp,
                    MIN_MOVEMENT_EVENT_S
                )

                current_left_movement = None

        # ====================================================
        # RIGHT MOVEMENT EVENT
        # ====================================================

        if (
            right_visible
            and right_is_moving
        ):

            if current_right_movement is None:

                current_right_movement = {
                    "type": "movement",

                    "hand": "right",

                    "start_s": round(
                        timestamp,
                        3
                    ),

                    "peak_movement": round(
                        right_movement or 0.0,
                        4
                    ),
                }

            else:

                current_right_movement[
                    "peak_movement"
                ] = max(
                    current_right_movement[
                        "peak_movement"
                    ],
                    right_movement or 0.0
                )

        else:

            if current_right_movement is not None:

                close_event(
                    movement_events,
                    current_right_movement,
                    timestamp,
                    MIN_MOVEMENT_EVENT_S
                )

                current_right_movement = None

        # ====================================================
        # LEFT LARGE GESTURE
        # ====================================================

        if left_large:

            if current_left_large is None:

                current_left_large = {
                    "type": "large_gesture",

                    "hand": "left",

                    "start_s": round(
                        timestamp,
                        3
                    ),

                    "peak_movement": round(
                        left_movement or 0.0,
                        4
                    ),
                }

            else:

                current_left_large[
                    "peak_movement"
                ] = max(
                    current_left_large[
                        "peak_movement"
                    ],
                    left_movement or 0.0
                )

        else:

            if current_left_large is not None:

                close_event(
                    large_gesture_events,
                    current_left_large,
                    timestamp,
                    MIN_LARGE_GESTURE_DURATION
                )

                current_left_large = None

        # ====================================================
        # RIGHT LARGE GESTURE
        # ====================================================

        if right_large:

            if current_right_large is None:

                current_right_large = {
                    "type": "large_gesture",

                    "hand": "right",

                    "start_s": round(
                        timestamp,
                        3
                    ),

                    "peak_movement": round(
                        right_movement or 0.0,
                        4
                    ),
                }

            else:

                current_right_large[
                    "peak_movement"
                ] = max(
                    current_right_large[
                        "peak_movement"
                    ],
                    right_movement or 0.0
                )

        else:

            if current_right_large is not None:

                close_event(
                    large_gesture_events,
                    current_right_large,
                    timestamp,
                    MIN_LARGE_GESTURE_DURATION
                )

                current_right_large = None

        # ====================================================
        # EXTREME GESTURES
        # ====================================================

        left_extreme = (
            left_movement is not None
            and left_movement
            >= EXTREME_MOVEMENT_THRESHOLD
        )

        right_extreme = (
            right_movement is not None
            and right_movement
            >= EXTREME_MOVEMENT_THRESHOLD
        )

        if left_extreme:

            if current_left_extreme is None:

                current_left_extreme = {
                    "type": (
                        "extreme_gesture"
                    ),

                    "hand": "left",

                    "start_s": round(
                        timestamp,
                        3
                    ),

                    "peak_movement": round(
                        left_movement or 0.0,
                        4
                    ),
                }

            else:

                current_left_extreme[
                    "peak_movement"
                ] = max(
                    current_left_extreme[
                        "peak_movement"
                    ],
                    left_movement or 0.0
                )

        else:

            if current_left_extreme is not None:

                close_event(
                    extreme_gesture_events,
                    current_left_extreme,
                    timestamp,
                    MIN_EXTREME_GESTURE_DURATION
                )

                current_left_extreme = None

        if right_extreme:

            if current_right_extreme is None:

                current_right_extreme = {
                    "type": (
                        "extreme_gesture"
                    ),

                    "hand": "right",

                    "start_s": round(
                        timestamp,
                        3
                    ),

                    "peak_movement": round(
                        right_movement or 0.0,
                        4
                    ),
                }

            else:

                current_right_extreme[
                    "peak_movement"
                ] = max(
                    current_right_extreme[
                        "peak_movement"
                    ],
                    right_movement or 0.0
                )

        else:

            if current_right_extreme is not None:

                close_event(
                    extreme_gesture_events,
                    current_right_extreme,
                    timestamp,
                    MIN_EXTREME_GESTURE_DURATION
                )

                current_right_extreme = None

        # ====================================================
        # STATIONARY HANDS
        # ====================================================

        left_stationary = (
            left_movement is not None
            and left_movement
            <= STATIONARY_THRESHOLD
        )

        right_stationary = (
            right_movement is not None
            and right_movement
            <= STATIONARY_THRESHOLD
        )

        if left_stationary:

            if current_left_stationary is None:

                current_left_stationary = {
                    "hand": "left",

                    "start_s": round(
                        timestamp,
                        3
                    ),
                }

        else:

            if current_left_stationary is not None:

                current_left_stationary[
                    "end_s"
                ] = round(
                    timestamp,
                    3
                )

                current_left_stationary[
                    "duration_s"
                ] = round(
                    current_left_stationary[
                        "end_s"
                    ]
                    - current_left_stationary[
                        "start_s"
                    ],
                    3
                )

                if (
                    current_left_stationary[
                        "duration_s"
                    ]
                    >= MIN_STATIONARY_DURATION
                ):

                    stationary_periods.append(
                        current_left_stationary
                    )

                current_left_stationary = None

        if right_stationary:

            if current_right_stationary is None:

                current_right_stationary = {
                    "hand": "right",

                    "start_s": round(
                        timestamp,
                        3
                    ),
                }

        else:

            if current_right_stationary is not None:

                current_right_stationary[
                    "end_s"
                ] = round(
                    timestamp,
                    3
                )

                current_right_stationary[
                    "duration_s"
                ] = round(
                    current_right_stationary[
                        "end_s"
                    ]
                    - current_right_stationary[
                        "start_s"
                    ],
                    3
                )

                if (
                    current_right_stationary[
                        "duration_s"
                    ]
                    >= MIN_STATIONARY_DURATION
                ):

                    stationary_periods.append(
                        current_right_stationary
                    )

                current_right_stationary = None

        # ====================================================
        # REPETITION BURSTS
        # ====================================================

        if left_large and not previous_left_large:
            left_bursts.append(
                timestamp
            )

        if right_large and not previous_right_large:
            right_bursts.append(
                timestamp
            )

        # Remove old bursts
        while (
            left_bursts
            and timestamp
            - left_bursts[0]
            > REPETITION_WINDOW_S
        ):
            left_bursts.popleft()

        while (
            right_bursts
            and timestamp
            - right_bursts[0]
            > REPETITION_WINDOW_S
        ):
            right_bursts.popleft()

        # Record repetition only when enough
        # distinct bursts occur.
        if (
            len(left_bursts)
            >= MIN_BURSTS_FOR_REPETITION
        ):

            repetitive_periods.append({
                "hand": "left",

                "start_s": round(
                    left_bursts[0],
                    3
                ),

                "end_s": round(
                    timestamp,
                    3
                ),

                "duration_s": round(
                    timestamp
                    - left_bursts[0],
                    3
                ),

                "bursts": len(
                    left_bursts
                ),
            })

            left_bursts.clear()

        if (
            len(right_bursts)
            >= MIN_BURSTS_FOR_REPETITION
        ):

            repetitive_periods.append({
                "hand": "right",

                "start_s": round(
                    right_bursts[0],
                    3
                ),

                "end_s": round(
                    timestamp,
                    3
                ),

                "duration_s": round(
                    timestamp
                    - right_bursts[0],
                    3
                ),

                "bursts": len(
                    right_bursts
                ),
            })

            right_bursts.clear()

        previous_left_large = left_large
        previous_right_large = right_large

        # ====================================================
        # UPDATE PREVIOUS POSITIONS
        # ====================================================

        if left_visible:
            previous_left_position = (
                None
                if left_non_gesture == "SELF_TOUCH"
                else current_left_position
            )
        else:
            previous_left_position = None

        if right_visible:
            previous_right_position = (
                None
                if right_non_gesture == "SELF_TOUCH"
                else current_right_position
            )
        else:
            previous_right_position = None

        # ====================================================
        # HAND STATUS LABEL
        # ====================================================

        if both_visible:

            hand_status = (
                "both_hands_visible"
            )

        elif left_visible:

            hand_status = (
                "left_hand_visible"
            )

        elif right_visible:

            hand_status = (
                "right_hand_visible"
            )

        else:

            hand_status = (
                "hands_not_visible"
            )

        # ====================================================
        # FRAME MEASUREMENT
        # ====================================================

        frame_measurements.append({

            "frame": frame_index,

            "time_s": round(
                timestamp,
                3
            ),

            "timestamp": (
                _format_timestamp(
                    timestamp
                )
            ),

            "pose_available": True,

            "left_hand_visible": (
                left_visible
            ),

            "right_hand_visible": (
                right_visible
            ),

            "both_hands_visible": (
                both_visible
            ),

            "hand_status": hand_status,

            "left_movement_classification": (
                left_non_gesture
                or (
                    "GESTURE"
                    if left_is_moving
                    else "NO_MOVEMENT"
                )
            ),

            "right_movement_classification": (
                right_non_gesture
                or (
                    "GESTURE"
                    if right_is_moving
                    else "NO_MOVEMENT"
                )
            ),

            "shoulder_width": (
                round(
                    shoulder_width,
                    5
                )
                if shoulder_width is not None
                else None
            ),

            "left_movement": (
                round(
                    left_movement,
                    5
                )
                if left_movement is not None
                else None
            ),

            "right_movement": (
                round(
                    right_movement,
                    5
                )
                if right_movement is not None
                else None
            ),

            "left_moving": (
                left_is_moving
            ),

            "right_moving": (
                right_is_moving
            ),

            "left_large_movement": (
                left_large
            ),

            "right_large_movement": (
                right_large
            ),
        })

    # ========================================================
    # CLOSE FINAL EVENTS
    # ========================================================

    final_time = (
        frame_timestamps_s[-1]
        + frame_duration
    )

    if current_left_movement is not None:

        close_event(
            movement_events,
            current_left_movement,
            final_time,
            MIN_MOVEMENT_EVENT_S
        )

    if current_right_movement is not None:

        close_event(
            movement_events,
            current_right_movement,
            final_time,
            MIN_MOVEMENT_EVENT_S
        )

    if current_left_large is not None:

        close_event(
            large_gesture_events,
            current_left_large,
            final_time,
            MIN_LARGE_GESTURE_DURATION
        )

    if current_right_large is not None:

        close_event(
            large_gesture_events,
            current_right_large,
            final_time,
            MIN_LARGE_GESTURE_DURATION
        )

    if current_left_extreme is not None:

        close_event(
            extreme_gesture_events,
            current_left_extreme,
            final_time,
            MIN_EXTREME_GESTURE_DURATION
        )

    if current_right_extreme is not None:

        close_event(
            extreme_gesture_events,
            current_right_extreme,
            final_time,
            MIN_EXTREME_GESTURE_DURATION
        )

    current_left_non_gesture = update_non_gesture_event(
        non_gesture_events,
        current_left_non_gesture,
        None,
        "left",
        final_time,
        None
    )
    current_right_non_gesture = update_non_gesture_event(
        non_gesture_events,
        current_right_non_gesture,
        None,
        "right",
        final_time,
        None
    )

    # --------------------------------------------------------
    # Final stationary periods
    # --------------------------------------------------------

    if current_left_stationary is not None:

        current_left_stationary[
            "end_s"
        ] = round(
            final_time,
            3
        )

        current_left_stationary[
            "duration_s"
        ] = round(
            current_left_stationary[
                "end_s"
            ]
            - current_left_stationary[
                "start_s"
            ],
            3
        )

        if (
            current_left_stationary[
                "duration_s"
            ]
            >= MIN_STATIONARY_DURATION
        ):

            stationary_periods.append(
                current_left_stationary
            )

    if current_right_stationary is not None:

        current_right_stationary[
            "end_s"
        ] = round(
            final_time,
            3
        )

        current_right_stationary[
            "duration_s"
        ] = round(
            current_right_stationary[
                "end_s"
            ]
            - current_right_stationary[
                "start_s"
            ],
            3
        )

        if (
            current_right_stationary[
                "duration_s"
            ]
            >= MIN_STATIONARY_DURATION
        ):

            stationary_periods.append(
                current_right_stationary
            )

    # --------------------------------------------------------
    # Final pose tracking gap
    # --------------------------------------------------------

    if current_pose_gap is not None:

        current_pose_gap[
            "end_s"
        ] = round(
            final_time,
            3
        )

        current_pose_gap[
            "duration_s"
        ] = round(
            current_pose_gap[
                "end_s"
            ]
            - current_pose_gap[
                "start_s"
            ],
            3
        )

        current_pose_gap[
            "start_timestamp"
        ] = _format_timestamp(
            current_pose_gap[
                "start_s"
            ]
        )

        current_pose_gap[
            "end_timestamp"
        ] = _format_timestamp(
            current_pose_gap[
                "end_s"
            ]
        )

        if (
            current_pose_gap[
                "duration_s"
            ]
            >= MAX_POSE_GAP_S
        ):
            pose_tracking_gaps.append(
                current_pose_gap
            )

    # --------------------------------------------------------
    # Final hand visibility gap
    # --------------------------------------------------------

    if current_hand_gap is not None:

        current_hand_gap[
            "end_s"
        ] = round(
            final_time,
            3
        )

        current_hand_gap[
            "duration_s"
        ] = round(
            current_hand_gap[
                "end_s"
            ]
            - current_hand_gap[
                "start_s"
            ],
            3
        )

        current_hand_gap[
            "start_timestamp"
        ] = _format_timestamp(
            current_hand_gap[
                "start_s"
            ]
        )

        current_hand_gap[
            "end_timestamp"
        ] = _format_timestamp(
            current_hand_gap[
                "end_s"
            ]
        )

        hand_visibility_gaps.append(
            current_hand_gap
        )

    # ========================================================
    # MERGE EVENTS
    # ========================================================

    movement_events = merge_events(
        movement_events
    )

    large_gesture_events = merge_events(
        large_gesture_events
    )

    extreme_gesture_events = merge_events(
        extreme_gesture_events
    )

    non_gesture_events = merge_events(
        non_gesture_events
    )

    # ========================================================
    # ENRICH EVENT DATA
    # ========================================================

    enriched_movement_events = []

    for index, event in enumerate(
        movement_events,
        start=1
    ):

        enriched_movement_events.append(
            enrich_event(
                event,
                f"MOV-{index:03d}",
                (
                    f"{event['hand'].capitalize()} hand "
                    f"movement detected from "
                    f"{_format_timestamp(event['start_s'])} "
                    f"to "
                    f"{_format_timestamp(event['end_s'])}."
                )
            )
        )

    enriched_large_events = []

    for index, event in enumerate(
        large_gesture_events,
        start=1
    ):

        enriched_large_events.append(
            enrich_event(
                event,
                f"LARGE-{index:03d}",
                (
                    f"Large {event['hand']} hand gesture "
                    f"detected between "
                    f"{_format_timestamp(event['start_s'])} "
                    f"and "
                    f"{_format_timestamp(event['end_s'])}."
                )
            )
        )

    enriched_extreme_events = []

    for index, event in enumerate(
        extreme_gesture_events,
        start=1
    ):

        enriched_extreme_events.append(
            enrich_event(
                event,
                f"EXTREME-{index:03d}",
                (
                    f"High-amplitude {event['hand']} hand "
                    f"movement detected between "
                    f"{_format_timestamp(event['start_s'])} "
                    f"and "
                    f"{_format_timestamp(event['end_s'])}."
                )
            )
        )

    enriched_non_gesture_events = []

    non_gesture_descriptions = {
        "SELF_TOUCH": (
            "Hand near the nose or ear; excluded from gesture metrics."
        ),
        "BOOK_PAGE_TURN": (
            "Hand movement near the lower podium area while looking down; "
            "excluded from gesture metrics."
        ),
        "HAND_ON_PODIUM": (
            "Hand held near the lower podium area while looking down; "
            "excluded from gesture metrics."
        ),
    }

    for index, event in enumerate(
        non_gesture_events,
        start=1
    ):
        enriched_non_gesture_events.append(
            enrich_event(
                event,
                f"NON-GESTURE-{index:03d}",
                non_gesture_descriptions[event["type"]]
            )
        )

    # ========================================================
    # ENRICH STATIONARY PERIODS
    # ========================================================

    enriched_stationary_periods = []

    for index, period in enumerate(
        stationary_periods,
        start=1
    ):

        enriched_stationary_periods.append({

            "period_id": (
                f"STATIONARY-{index:03d}"
            ),

            "hand": period["hand"],

            "start_time_s": (
                period["start_s"]
            ),

            "end_time_s": (
                period["end_s"]
            ),

            "start_timestamp": (
                _format_timestamp(
                    period["start_s"]
                )
            ),

            "end_timestamp": (
                _format_timestamp(
                    period["end_s"]
                )
            ),

            "duration_s": (
                period["duration_s"]
            ),

            "duration_timestamp": (
                _format_timestamp(
                    period["duration_s"]
                )
            ),

            "description": (
                f"{period['hand'].capitalize()} hand "
                f"remained relatively stationary for "
                f"{period['duration_s']:.2f} seconds."
            ),
        })

    # ========================================================
    # ENRICH REPETITIVE PERIODS
    # ========================================================

    enriched_repetitive_periods = []

    for index, period in enumerate(
        repetitive_periods,
        start=1
    ):

        enriched_repetitive_periods.append({

            "period_id": (
                f"REPETITION-{index:03d}"
            ),

            "hand": period["hand"],

            "start_time_s": (
                period["start_s"]
            ),

            "end_time_s": (
                period["end_s"]
            ),

            "start_timestamp": (
                _format_timestamp(
                    period["start_s"]
                )
            ),

            "end_timestamp": (
                _format_timestamp(
                    period["end_s"]
                )
            ),

            "duration_s": (
                period["duration_s"]
            ),

            "duration_timestamp": (
                _format_timestamp(
                    period["duration_s"]
                )
            ),

            "bursts": (
                period["bursts"]
            ),

            "description": (
                f"{period['hand'].capitalize()} hand "
                f"showed {period['bursts']} large "
                f"movement bursts within a "
                f"{REPETITION_WINDOW_S:.1f}-second "
                f"window."
            ),
        })

    # ========================================================
    # ENRICH TRACKING GAPS
    # ========================================================

    for index, gap in enumerate(
        pose_tracking_gaps,
        start=1
    ):

        gap[
            "gap_id"
        ] = f"POSE-GAP-{index:03d}"

        gap[
            "duration_timestamp"
        ] = _format_timestamp(
            gap["duration_s"]
        )

    for index, gap in enumerate(
        hand_visibility_gaps,
        start=1
    ):

        gap[
            "gap_id"
        ] = f"HAND-GAP-{index:03d}"

        gap[
            "duration_timestamp"
        ] = _format_timestamp(
            gap["duration_s"]
        )

    # ========================================================
    # PERCENTAGES
    # ========================================================

    eligible_hand_frames = max(
        valid_pose_frames * 2
        - excluded_self_touch_frames
        - excluded_page_or_podium_frames,
        0
    )

    if valid_pose_frames > 0:

        left_visibility_pct = (
            left_visible_frames
            / valid_pose_frames
            * 100
        )

        right_visibility_pct = (
            right_visible_frames
            / valid_pose_frames
            * 100
        )

        both_visibility_pct = (
            both_visible_frames
            / valid_pose_frames
            * 100
        )

        movement_pct = (
            (
                left_movement_frames
                + right_movement_frames
            )
            / max(eligible_hand_frames, 1)
            * 100
        )

        both_movement_pct = (
            both_movement_frames
            / valid_pose_frames
            * 100
        )

    else:

        left_visibility_pct = 0.0
        right_visibility_pct = 0.0
        both_visibility_pct = 0.0
        movement_pct = 0.0
        both_movement_pct = 0.0

    large_movement_pct = (
        large_movement_frames
        / max(eligible_hand_frames, 1)
        * 100
    )

    # ========================================================
    # EVENT STATISTICS
    # ========================================================

    total_movement_event_time = sum(
        event["duration_s"]
        for event in enriched_movement_events
    )

    total_large_gesture_time = sum(
        event["duration_s"]
        for event in enriched_large_events
    )

    total_extreme_gesture_time = sum(
        event["duration_s"]
        for event in enriched_extreme_events
    )

    total_repetition_time = sum(
        period["duration_s"]
        for period in enriched_repetitive_periods
    )

    longest_large_gesture = max(
        enriched_large_events,
        key=lambda x: x["duration_s"],
        default=None
    )

    longest_extreme_gesture = max(
        enriched_extreme_events,
        key=lambda x: x["duration_s"],
        default=None
    )

    longest_repetition = max(
        enriched_repetitive_periods,
        key=lambda x: x["duration_s"],
        default=None
    )

    # ========================================================
    # FINDINGS
    # ========================================================

    findings = []

    warnings = []
    SELF_TOUCH_MIN_EVENT_S = 0.5

    analysis_duration_s = final_time

    self_touch_events = [
        event
        for event in enriched_non_gesture_events
        if event["type"] == "SELF_TOUCH"
        and event["duration_s"] >= SELF_TOUCH_MIN_EVENT_S
    ]
    anchored_events = [
        event
        for event in enriched_non_gesture_events
        if event["type"] in ("HAND_ON_PODIUM", "BOOK_PAGE_TURN")
    ]
    self_touch_time_s = min(
        analysis_duration_s,
        _union_event_duration(
            self_touch_events,
            SELF_TOUCH_MIN_EVENT_S
        )
    )
    anchored_time_s = min(
        analysis_duration_s,
        _union_event_duration(anchored_events)
    )
    self_touch_pct = min(100.0, 100.0 * self_touch_time_s / analysis_duration_s)
    anchored_pct   = min(100.0, 100.0 * anchored_time_s / analysis_duration_s)

    # --------------------------------------------------------
    # Pose tracking warning
    # --------------------------------------------------------

    if pose_tracking_gaps:

        warnings.append(
            f"{len(pose_tracking_gaps)} actual pose "
            f"tracking gap(s) exceeded "
            f"{MAX_POSE_GAP_S:.1f}s. These periods "
            f"were excluded from body and hand "
            f"movement interpretation."
        )

    # --------------------------------------------------------
    # Hand framing
    # --------------------------------------------------------

    if (
        left_visibility_pct
        < LIMITED_HAND_VISIBILITY_PCT
        and right_visibility_pct
        < LIMITED_HAND_VISIBILITY_PCT
    ):

        findings.append({

            "type": (
                "limited_hand_visibility"
            ),

            "code": (
                "LIMITED_HAND_VISIBILITY"
            ),

            "severity": "information",

            "priority": "low",

            "message": (
                "Both hands were outside the observable "
                "camera frame for a substantial portion "
                "of the recording."
            ),

            "description": (
                "Both hands were outside the observable "
                "camera frame for a substantial portion "
                "of the recording. Hand-movement statistics "
                "therefore represent only the periods when "
                "the wrists were visible."
            ),

            "evidence": {

                "left_hand_visible_pct": round(
                    left_visibility_pct,
                    1
                ),

                "right_hand_visible_pct": round(
                    right_visibility_pct,
                    1
                ),

                "both_hands_visible_pct": round(
                    both_visibility_pct,
                    1
                ),

                "hand_visibility_gap_count": len(
                    hand_visibility_gaps
                ),
            },

            "timing": {

                "sample_periods": (
                    enriched_repetitive_periods[:5]
                )
            },

            "coaching": {

                "what_it_means": (
                    "The camera framing does not consistently "
                    "capture both hands."
                ),

                "presentation_impact": (
                    "Some natural hand gestures may be "
                    "missing from the analysis."
                ),

                "suggested_action": (
                    "Use a wider camera framing so both "
                    "hands remain visible during the presentation."
                ),
            },
        })

        warnings.append(
            "Low observed hand movement should not be "
            "interpreted as low gesturing because the "
            "hands were frequently outside the observable frame."
        )

    elif (
        left_visibility_pct
        < LIMITED_HAND_VISIBILITY_PCT
    ):

        findings.append({

            "type": (
                "limited_left_hand_visibility"
            ),

            "code": (
                "LIMITED_LEFT_HAND_VISIBILITY"
            ),

            "severity": "information",

            "priority": "low",

            "message": (
                "The left hand was outside the observable "
                "camera frame for a substantial portion "
                "of the recording."
            ),

            "description": (
                "The left hand was outside the observable "
                "camera frame for a substantial portion "
                "of the recording. Left-hand movement "
                "statistics may therefore be incomplete."
            ),

            "evidence": {

                "left_hand_visible_pct": round(
                    left_visibility_pct,
                    1
                ),

                "right_hand_visible_pct": round(
                    right_visibility_pct,
                    1
                ),
            },

            "coaching": {

                "what_it_means": (
                    "The left hand was not consistently "
                    "observable."
                ),

                "presentation_impact": (
                    "Some left-hand gestures may not have "
                    "been captured."
                ),

                "suggested_action": (
                    "Keep the camera wide enough to include "
                    "both hands."
                ),
            },
        })

    elif (
        right_visibility_pct
        < LIMITED_HAND_VISIBILITY_PCT
    ):

        findings.append({

            "type": (
                "limited_right_hand_visibility"
            ),

            "code": (
                "LIMITED_RIGHT_HAND_VISIBILITY"
            ),

            "severity": "information",

            "priority": "low",

            "message": (
                "The right hand was outside the observable "
                "camera frame for a substantial portion "
                "of the recording."
            ),

            "description": (
                "The right hand was outside the observable "
                "camera frame for a substantial portion "
                "of the recording. Right-hand movement "
                "statistics may therefore be incomplete."
            ),

            "evidence": {

                "left_hand_visible_pct": round(
                    left_visibility_pct,
                    1
                ),

                "right_hand_visible_pct": round(
                    right_visibility_pct,
                    1
                ),
            },

            "coaching": {

                "what_it_means": (
                    "The right hand was not consistently "
                    "observable."
                ),

                "presentation_impact": (
                    "Some right-hand gestures may not have "
                    "been captured."
                ),

                "suggested_action": (
                    "Keep the camera wide enough to include "
                    "both hands."
                ),
            },
        })

    # --------------------------------------------------------
    # Repetition
    # --------------------------------------------------------

    if enriched_repetitive_periods:

        repetition_priority = (
            _priority_from_percentage(
                (
                    total_repetition_time
                    / max(
                        analysis_duration_s,
                        1e-9
                    )
                    * 100
                ),
                high_threshold=25.0,
                medium_threshold=10.0
            )
        )

        dominant_hand_counts = {
            "left": 0,
            "right": 0,
        }

        for period in (
            enriched_repetitive_periods
        ):
            dominant_hand_counts[
                period["hand"]
            ] += 1

        dominant_hand = max(
            dominant_hand_counts,
            key=dominant_hand_counts.get
        )

        findings.append({

            "type": (
                "repetitive_hand_movement"
            ),

            "code": (
                "REPETITIVE_HAND_MOVEMENT"
            ),

            "severity": "coaching",

            "priority": repetition_priority,

            "message": (
                f"Repeated hand-movement patterns were "
                f"detected in "
                f"{len(enriched_repetitive_periods)} "
                f"period(s)."
            ),

            "description": (
                "Repeated large hand-movement bursts were "
                "detected within short time windows. "
                "This may be worth coaching when the same "
                "movement is repeated without adding new "
                "emphasis."
            ),

            "evidence": {

                "period_count": len(
                    enriched_repetitive_periods
                ),

                "total_duration_s": round(
                    total_repetition_time,
                    2
                ),

                "dominant_hand": dominant_hand,

                "dominant_hand_periods": (
                    dominant_hand_counts[
                        dominant_hand
                    ]
                ),
            },

            "timing": {

                "periods": (
                    enriched_repetitive_periods
                )
            },

            "coaching": {

                "what_it_means": (
                    "Your hand movement becomes repetitive "
                    "during these specific sections."
                ),

                "presentation_impact": (
                    "Repeated motion can compete with the "
                    "message when it does not correspond "
                    "to a new point or emphasis."
                ),

                "suggested_action": (
                    "Use fewer repeated movements and make "
                    "individual gestures more intentional. "
                    "Allow the hands to return naturally "
                    "to a relaxed position between gestures."
                ),

                "important_note": (
                    "Repetition is not automatically negative. "
                    "The pattern should be considered alongside "
                    "the content and context of the presentation."
                ),
            },
        })

    # --------------------------------------------------------
    # Large gestures
    # --------------------------------------------------------

    if enriched_large_events:

        findings.append({

            "type": (
                "large_gestures_detected"
            ),

            "code": (
                "LARGE_GESTURES_DETECTED"
            ),

            "severity": "information",

            "priority": "low",

            "strength_eligible": (
                _large_gesture_strength_eligible(
                    self_touch_pct,
                    anchored_pct,
                )
            ),

            "message": (
                f"{len(enriched_large_events)} large "
                f"hand-gesture event(s) were detected "
                f"while the hands were visible."
            ),

            "description": (
                "Large hand gestures were detected during "
                "the presentation. Large gestures are not "
                "automatically a weakness; they can be "
                "effective when they match the message "
                "or emphasize an important point."
            ),

            "evidence": {

                "event_count": len(
                    enriched_large_events
                ),

                "total_duration_s": round(
                    total_large_gesture_time,
                    2
                ),

                "largest_peak_movement": round(
                    max(
                        (
                            event["peak_movement"]
                            for event
                            in enriched_large_events
                        ),
                        default=0.0
                    ),
                    3
                ),
            },

            "timing": {

                "events": (
                    enriched_large_events
                )
            },

            "coaching": {

                "what_it_means": (
                    "You used relatively large hand "
                    "movements in several sections."
                ),

                "presentation_impact": (
                    "Large gestures can strengthen emphasis "
                    "and visual communication when they are "
                    "deliberate and connected to the message."
                ),

                "suggested_action": (
                    "Keep large gestures when they clearly "
                    "support an important point, but avoid "
                    "using the same large movement repeatedly."
                ),
            },
        })

    # --------------------------------------------------------
    # Extreme gestures
    # --------------------------------------------------------

    if enriched_extreme_events:

        findings.append({

            "type": (
                "high_amplitude_gestures"
            ),

            "code": (
                "HIGH_AMPLITUDE_GESTURES"
            ),

            "severity": "coaching",

            "priority": "medium",

            "message": (
                f"{len(enriched_extreme_events)} "
                f"high-amplitude gesture event(s) "
                f"were detected."
            ),

            "description": (
                "A small number of very high-amplitude "
                "hand movements were detected. These may "
                "be intentional emphasis, but they should "
                "be reviewed in context because unusually "
                "large movements can distract from the "
                "spoken message."
            ),

            "evidence": {

                "event_count": len(
                    enriched_extreme_events
                ),

                "total_duration_s": round(
                    total_extreme_gesture_time,
                    2
                ),

                "largest_peak_movement": round(
                    max(
                        (
                            event["peak_movement"]
                            for event
                            in enriched_extreme_events
                        ),
                        default=0.0
                    ),
                    3
                ),
            },

            "timing": {

                "events": (
                    enriched_extreme_events
                )
            },

            "coaching": {

                "what_it_means": (
                    "Some gestures had substantially "
                    "higher movement amplitude than "
                    "ordinary hand movement."
                ),

                "presentation_impact": (
                    "Very large movements may attract "
                    "attention away from the message if "
                    "they are not intentional."
                ),

                "suggested_action": (
                    "Use high-amplitude gestures selectively "
                    "for strong emphasis and return to a "
                    "comfortable neutral position afterward."
                ),

                "important_note": (
                    "The system cannot determine whether "
                    "an individual gesture was appropriate "
                    "for the spoken content without "
                    "content-level analysis."
                ),
            },
        })

    # --------------------------------------------------------
    # Stationary hands
    # --------------------------------------------------------

    if enriched_stationary_periods:

        longest_stationary = max(
            enriched_stationary_periods,
            key=lambda x: x["duration_s"]
        )

        findings.append({

            "type": (
                "stationary_hand_periods"
            ),

            "code": (
                "STATIONARY_HAND_PERIODS"
            ),

            "severity": "information",

            "priority": "low",

            "message": (
                f"{len(enriched_stationary_periods)} "
                f"extended stationary-hand period(s) "
                f"were detected."
            ),

            "description": (
                "Several periods of relatively stationary "
                "hand position were detected. A stationary "
                "hand position is not inherently negative "
                "and can provide useful contrast between "
                "gestures."
            ),

            "evidence": {

                "period_count": len(
                    enriched_stationary_periods
                ),

                "longest_duration_s": round(
                    longest_stationary[
                        "duration_s"
                    ],
                    2
                ),

                "longest_period_hand": (
                    longest_stationary[
                        "hand"
                    ]
                ),
            },

            "timing": {

                "periods": (
                    enriched_stationary_periods
                )
            },

            "coaching": {

                "what_it_means": (
                    "Your hands remained relatively still "
                    "during some sections."
                ),

                "presentation_impact": (
                    "Stillness can be useful because it "
                    "creates contrast with intentional "
                    "gestures."
                ),

                "suggested_action": (
                    "Do not force movement. Use stillness "
                    "as a natural reset between meaningful "
                    "gestures."
                ),
            },
        })
    if self_touch_events:
        findings.append({
            "type": "self_touch_fidgeting",
            "code": "SELF_TOUCH_FIDGETING",
            "severity": "coaching",
            "priority": _priority_from_percentage(self_touch_pct, high_threshold=15.0, medium_threshold=5.0),
            "message": f"A hand stayed near the head for {self_touch_time_s:.1f}s ({self_touch_pct:.0f}% of the recording).",
            "description": "A hand was repeatedly or continuously near the head or hair, which can read as nervous fidgeting.",
            "evidence": {
                "self_touch_time_s": round(self_touch_time_s, 2),
                "self_touch_pct": round(self_touch_pct, 1)
            },
            "timing": {
                "events": self_touch_events[:8]
            },
            "coaching": {
                "what_it_means": "Your hand spent noticeable time near your head or hair.",
                "presentation_impact": "Self-touching draws attention away from the message and can signal nervousness.",
                "suggested_action": "Rest your hands at waist level between gestures so they have a default position.",
            },
        })

    if anchored_events:
        findings.append({
            "type": "hands_anchored_to_notes",
            "code": "HANDS_ANCHORED_TO_NOTES",
            "severity": "coaching",
            "priority": _priority_from_percentage(anchored_pct, high_threshold=40.0, medium_threshold=20.0),
            "message": f"Hands stayed at the podium/notes area for {anchored_time_s:.1f}s ({anchored_pct:.0f}%).",
            "description": "Hands were held low near a podium or reading material while the head was down, which limits expressive gesturing.",
            "evidence": {
                "anchored_time_s": round(anchored_time_s, 2),
                "anchored_pct": round(anchored_pct, 1)
            },
            "timing": {
                "events": anchored_events[:8]
            },
            "coaching": {
                "what_it_means": "Your hands were tied up with notes or a book for much of the presentation.",
                "presentation_impact": "Reading from notes with anchored hands reduces visual engagement.",
                "suggested_action": "Use brief cue cards and practice until you can lift your hands away from the notes.",
            },
        })
    # ========================================================
    # PRIORITIZED COACHING ISSUES
    # ========================================================

    issue_findings = []

    for finding in findings:

        if finding.get("type") in {"repetitive_hand_movement", "high_amplitude_gestures",
                                "self_touch_fidgeting", "hands_anchored_to_notes"}:

            issue_findings.append(
                finding
            )

    priority_order = {
        "high": 0,
        "medium": 1,
        "low": 2,
        "information": 3,
    }

    issue_findings.sort(
        key=lambda f: (
            priority_order.get(
                f.get(
                    "priority",
                    "low"
                ),
                4
            ),
            f.get(
                "code",
                ""
            ),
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

            "evidence": finding.get(
                "evidence"
            ),

            "timing": finding.get(
                "timing"
            ),

            "coaching": finding.get(
                "coaching"
            ),
        })

    # ========================================================
    # OVERALL SUMMARY
    # ========================================================

    total_duration_s = (
        final_time
    )

    overall_summary = {

        "total_frames": total_frames,

        "total_duration_s": round(
            total_duration_s,
            3
        ),

        "valid_pose_frames": (
            valid_pose_frames
        ),

        "valid_pose_percentage": round(
            valid_pose_frames
            / total_frames
            * 100,
            1
        ),

        "left_hand_visible_percentage": round(
            left_visibility_pct,
            1
        ),

        "right_hand_visible_percentage": round(
            right_visibility_pct,
            1
        ),

        "both_hands_visible_percentage": round(
            both_visibility_pct,
            1
        ),

        "movement_detected_percentage": round(
            movement_pct,
            1
        ),

        "both_hands_moving_percentage": round(
            both_movement_pct,
            1
        ),

        "large_movement_percentage": round(
            large_movement_pct,
            1
        ),

        "eligible_hand_frames": eligible_hand_frames,

        "excluded_non_gesture_frames": (
            excluded_self_touch_frames
            + excluded_page_or_podium_frames
        ),

        "non_gesture_event_counts": {
            "self_touch": sum(
                event["type"] == "SELF_TOUCH"
                for event in enriched_non_gesture_events
            ),
            "book_page_turn": sum(
                event["type"] == "BOOK_PAGE_TURN"
                for event in enriched_non_gesture_events
            ),
            "hand_on_podium": sum(
                event["type"] == "HAND_ON_PODIUM"
                for event in enriched_non_gesture_events
            ),
        },

        "large_gesture_events": len(
            enriched_large_events
        ),

        "extreme_gesture_events": len(
            enriched_extreme_events
        ),

        "stationary_periods": len(
            enriched_stationary_periods
        ),

        "repetitive_periods": len(
            enriched_repetitive_periods
        ),

        "pose_tracking_gaps": len(
            pose_tracking_gaps
        ),

        "hand_visibility_gaps": len(
            hand_visibility_gaps
        ),

        "movement_event_count": len(
            enriched_movement_events
        ),

        "total_movement_event_time_s": round(
            total_movement_event_time,
            2
        ),

        "total_large_gesture_time_s": round(
            total_large_gesture_time,
            2
        ),

        "total_extreme_gesture_time_s": round(
            total_extreme_gesture_time,
            2
        ),

        "total_repetition_time_s": round(
            total_repetition_time,
            2
        ),

        "longest_large_gesture_s": round(
            longest_large_gesture[
                "duration_s"
            ],
            2
        ) if longest_large_gesture else 0.0,

        "longest_extreme_gesture_s": round(
            longest_extreme_gesture[
                "duration_s"
            ],
            2
        ) if longest_extreme_gesture else 0.0,

        "longest_repetition_s": round(
            longest_repetition[
                "duration_s"
            ],
            2
        ) if longest_repetition else 0.0,
    }

    # ========================================================
    # OVERALL INTERPRETATION
    # ========================================================

    if not issue_findings:

        overall_interpretation = (
            "The gesture analysis did not identify a "
            "strong repetitive or unusually high-amplitude "
            "movement pattern that clearly requires coaching. "
            "Detected gestures should still be interpreted "
            "in relation to the presentation content."
        )

    else:

        strongest_issue = (
            issue_findings[0]
        )

        overall_interpretation = (
            f"The strongest gesture-related coaching "
            f"signal was {strongest_issue.get('code', 'UNKNOWN')}. "
            f"{strongest_issue.get('description', '')}"
        )

    # ========================================================
    # FINAL RESULT
    # ========================================================

    result = {

        "schema_version": "4.0",

        "metadata": {

            "fps": fps,

            "total_duration_s": round(
                total_duration_s,
                3
            ),

            "analysis_type": (
                "hand_gesture_analysis"
            ),

            "timestamp_format": (
                "MM:SS.ss"
            ),

            "interpretation_note": (
                "Gesture findings are based on wrist "
                "movement normalized by shoulder width. "
                "Large or high-amplitude movement is not "
                "automatically considered negative. Self-touch "
                "and likely podium/page interactions during "
                "looking-down periods are excluded from gesture "
                "activity metrics. The podium region is a "
                "landmark-based visual heuristic."
            ),
        },

        "overall_summary": overall_summary,

        "overall_interpretation": (
            overall_interpretation
        ),

        "movement_statistics": {

            "left_hand_visible_pct": round(
                left_visibility_pct,
                1
            ),

            "right_hand_visible_pct": round(
                right_visibility_pct,
                1
            ),

            "both_hands_visible_pct": round(
                both_visibility_pct,
                1
            ),

            "movement_detected_pct": round(
                movement_pct,
                1
            ),

            "both_hands_moving_pct": round(
                both_movement_pct,
                1
            ),

            "large_movement_pct": round(
                large_movement_pct,
                1
            ),
        },

        # ----------------------------------------------------
        # All general movement events
        # ----------------------------------------------------

        "movement_events": (
            enriched_movement_events
        ),

        # ----------------------------------------------------
        # Meaningful gesture events
        # ----------------------------------------------------

        "gesture_events": (
            enriched_large_events
            + enriched_extreme_events
        ),

        "non_gesture_events": (
            enriched_non_gesture_events
        ),

        "large_gesture_events": (
            enriched_large_events
        ),

        "extreme_gesture_events": (
            enriched_extreme_events
        ),

        # ----------------------------------------------------
        # Stationary periods
        # ----------------------------------------------------

        "stationary_periods": (
            enriched_stationary_periods
        ),

        # ----------------------------------------------------
        # Repetition
        # ----------------------------------------------------

        "repetitive_movement_periods": (
            enriched_repetitive_periods
        ),

        # ----------------------------------------------------
        # Tracking information
        # ----------------------------------------------------

        "pose_tracking_gaps": (
            pose_tracking_gaps
        ),

        "hand_visibility_gaps": (
            hand_visibility_gaps
        ),

        # ----------------------------------------------------
        # Coaching information
        # ----------------------------------------------------

        "priority_issues": (
            priority_issues
        ),

        "findings": findings,

        "warnings": warnings,

        # ----------------------------------------------------
        # Detailed frame-level evidence
        # ----------------------------------------------------

        "frame_measurements": (
            frame_measurements
        ),

        # ----------------------------------------------------
        # Configuration
        # ----------------------------------------------------

        "analysis_config": {

            "requested_fps": (
                requested_fps
            ),

            "effective_fps": (
                fps
            ),

            "frame_width": (
                frame_width
            ),

            "frame_height": (
                frame_height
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

            "head_zone_half_width_shoulder_widths": (
                HEAD_ZONE_HALF_WIDTH_SW
            ),

            "head_zone_below_nose_shoulder_widths": (
                HEAD_ZONE_BELOW_NOSE_SW
            ),

            "head_zone_above_nose_shoulder_widths": (
                HEAD_ZONE_ABOVE_NOSE_SW
            ),

            "max_plausible_movement": (
                MAX_PLAUSIBLE_MOVEMENT
            ),

            "podium_depth_below_shoulders": (
                PODIUM_DEPTH_BELOW_SHOULDERS
            ),

            "large_movement_threshold": (
                LARGE_MOVEMENT_THRESHOLD
            ),

            "min_large_gesture_duration": (
                MIN_LARGE_GESTURE_DURATION
            ),

            "extreme_movement_threshold": (
                EXTREME_MOVEMENT_THRESHOLD
            ),

            "min_extreme_gesture_duration": (
                MIN_EXTREME_GESTURE_DURATION
            ),

            "stationary_threshold": (
                STATIONARY_THRESHOLD
            ),

            "min_stationary_duration": (
                MIN_STATIONARY_DURATION
            ),

            "repetition_window_s": (
                REPETITION_WINDOW_S
            ),

            "min_bursts_for_repetition": (
                MIN_BURSTS_FOR_REPETITION
            ),

            "max_pose_gap_s": (
                MAX_POSE_GAP_S
            ),

            "merge_gap_s": (
                MERGE_GAP_S
            ),

            "min_movement_event_s": (
                MIN_MOVEMENT_EVENT_S
            ),

            "timestamp_format": (
                "MM:SS.ss"
            ),
        },

        "landmark_indices": LANDMARKS,
    }

    return result


# ============================================================
# COMMAND LINE INTERFACE
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description=(
            "Analyze hand gestures from "
            "MediaPipe Pose landmarks."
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
        help="Video FPS. Default: 24"
    )

    parser.add_argument(
        "--width",
        type=int,
        default=1280,
        help="Video frame width"
    )

    parser.add_argument(
        "--height",
        type=int,
        default=720,
        help="Video frame height"
    )

    parser.add_argument(
        "--posture-analysis",
        default=None,
        help=(
            "Optional posture analysis JSON used to exclude hand "
            "movement during prolonged looking-down intervals."
        )
    )

    parser.add_argument(
        "-o",
        "--output",
        default=None,
        help="Output JSON path"
    )

    args = parser.parse_args()

    input_path = Path(
        args.input
    )

    if not input_path.exists():

        raise FileNotFoundError(
            f"Input file not found: "
            f"{input_path}"
        )

    if args.fps <= 0:

        raise ValueError(
            "FPS must be greater than 0."
        )

    if args.width <= 0 or args.height <= 0:

        raise ValueError(
            "Frame width and height must be greater than 0."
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

    posture_events = (
        load_posture_events(args.posture_analysis)
        if args.posture_analysis
        else []
    )

    result = analyze_gestures(
        frames,
        args.fps,
        posture_events,
        args.width,
        args.height
    )

    summary = result[
        "overall_summary"
    ]

    print()
    print(
        "Hand Gesture Analysis Complete"
    )
    print(
        "--------------------------------"
    )

    print(
        f"Total frames: "
        f"{summary['total_frames']}"
    )

    print(
        f"Duration: "
        f"{_format_timestamp(summary['total_duration_s'])}"
    )

    print(
        f"Valid pose frames: "
        f"{summary['valid_pose_frames']} "
        f"({summary['valid_pose_percentage']:.1f}%)"
    )

    print(
        f"Left hand visible: "
        f"{summary['left_hand_visible_percentage']:.1f}%"
    )

    print(
        f"Right hand visible: "
        f"{summary['right_hand_visible_percentage']:.1f}%"
    )

    print(
        f"Both hands visible: "
        f"{summary['both_hands_visible_percentage']:.1f}%"
    )

    print(
        f"Movement detected: "
        f"{summary['movement_detected_percentage']:.1f}%"
    )

    print(
        f"Large movement: "
        f"{summary['large_movement_percentage']:.1f}%"
    )

    print(
        f"Movement events: "
        f"{summary['movement_event_count']}"
    )

    print(
        f"Large gesture events: "
        f"{summary['large_gesture_events']}"
    )

    print(
        f"Extreme gesture events: "
        f"{summary['extreme_gesture_events']}"
    )

    print(
        f"Stationary periods: "
        f"{summary['stationary_periods']}"
    )

    print(
        f"Repetitive periods: "
        f"{summary['repetitive_periods']}"
    )

    print(
        f"Pose tracking gaps: "
        f"{summary['pose_tracking_gaps']}"
    )

    print(
        f"Hands-not-visible periods: "
        f"{summary['hand_visibility_gaps']}"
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

    # --------------------------------------------------------
    # Priority issues
    # --------------------------------------------------------

    if result[
        "priority_issues"
    ]:

        print()
        print(
            "Priority Coaching Issues:"
        )

        for issue in result[
            "priority_issues"
        ]:

            print(
                f"  - "
                f"[{issue['priority'].upper()}] "
                f"{issue['code']}"
            )

    # --------------------------------------------------------
    # Output path
    # --------------------------------------------------------

    if args.output:

        output_path = Path(
            args.output
        )

    else:

        output_path = (
            input_path.parent
            / "gesture_analysis.json"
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
            ensure_ascii=False
        )

    print()
    print(
        f"Output saved to: "
        f"{output_path}"
    )


if __name__ == "__main__":
    main()