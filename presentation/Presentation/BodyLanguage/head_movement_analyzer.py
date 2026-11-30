import argparse
import json
import math
from pathlib import Path
from statistics import median


# ============================================================
# CONFIGURATION
# ============================================================

DEFAULT_FPS = 24.0
DEFAULT_FRAME_WIDTH = 1280
DEFAULT_FRAME_HEIGHT = 720

MIN_VISIBILITY = 0.50
MIN_SHOULDER_WIDTH = 0.04

# Head movement is normalized by shoulder width.
MOVEMENT_ENTER = 0.015
MOVEMENT_EXIT = 0.010

HIGH_MOVEMENT_THRESHOLD = 0.05
EXTREME_MOVEMENT_THRESHOLD = 0.12

MIN_HIGH_MOVEMENT_DURATION = 0.30
MIN_EXTREME_MOVEMENT_DURATION = 0.15

SMOOTHING_WINDOW_S = 0.30

MERGE_GAP_S = 0.40

# Head tilt thresholds.
TILT_ENTER_DEG = 8.0
TILT_EXIT_DEG = 5.0

MIN_TILT_EVENT_S = 0.50

# Tracking gap used for reporting.
TRACKING_GAP_WARNING_S = 1.0


# ============================================================
# MEDIAPIPE POSE LANDMARKS
# ============================================================

LANDMARKS = {
    "nose": 0,
    "left_ear": 7,
    "right_ear": 8,
    "face_mesh_chin": 152,
    "left_shoulder": 11,
    "right_shoulder": 12,
}


# ============================================================
# BASIC HELPERS
# ============================================================

def _r(value, digits=3):
    """
    Safely round a numeric value.
    """

    if value is None:
        return None

    return round(float(value), digits)


def _format_timestamp(seconds):
    """
    Convert seconds into MM:SS.ss format.
    """

    if seconds is None:
        return "unknown"

    seconds = max(0.0, float(seconds))

    minutes = int(seconds // 60)

    remaining = (
        seconds
        - (minutes * 60)
    )

    return f"{minutes:02d}:{remaining:05.2f}"


def _safe_percentage(part, whole):
    """
    Calculate a percentage safely.
    """

    if whole <= 0:
        return 0.0

    return (
        100.0
        * float(part)
        / float(whole)
    )


def get_landmark(frame, index):
    """
    Get a landmark from one frame.

    Supports:
        {"landmarks": [...]}

    or directly:
        [...]
    """

    if isinstance(frame, dict):

        landmarks = frame.get(
            "landmarks",
            frame
        )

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

    except (
        TypeError,
        ValueError,
        AttributeError
    ):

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
        (p1[0] - p2[0]) ** 2
        +
        (p1[1] - p2[1]) ** 2
    )


def midpoint(p1, p2):

    if p1 is None or p2 is None:
        return None

    return (
        (p1[0] + p2[0]) / 2.0,
        (p1[1] + p2[1]) / 2.0
    )


def get_lower_face_reference(frame):
    """
    Return chin coordinates when FaceMesh landmarks are available.
    """

    chin_landmark = get_landmark(
        frame,
        LANDMARKS["face_mesh_chin"]
    )
    chin = get_xy(chin_landmark)
    if is_visible(chin_landmark) and chin is not None:
        return chin, "face_mesh_chin"

    return None, None


# NEW helper
def scale_frame(frame, width, height):
    lms = frame.get("landmarks") if isinstance(frame, dict) else frame
    if not isinstance(lms, list):
        return frame
    scaled = [
        {**lm, "x": float(lm["x"]) * width, "y": float(lm["y"]) * height}
        if isinstance(lm, dict) and "x" in lm and "y" in lm else lm
        for lm in lms
    ]
    return {**frame, "landmarks": scaled} if isinstance(frame, dict) else scaled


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
        "Could not find a frame/landmark "
        "list in the input JSON."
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
    """
    Infer FPS from frame timestamps when the input provides them.
    """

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

    return frame_delta / time_delta


# ============================================================
# SHOULDER GEOMETRY
# ============================================================

def get_shoulder_data(frame, frame_width=DEFAULT_FRAME_WIDTH):
    """
    Get shoulder center and shoulder width.
    """

    left_landmark = get_landmark(
        frame,
        LANDMARKS["left_shoulder"]
    )

    right_landmark = get_landmark(
        frame,
        LANDMARKS["right_shoulder"]
    )

    left_shoulder = get_xy(
        left_landmark
    )

    right_shoulder = get_xy(
        right_landmark
    )

    if (
        left_shoulder is None
        or right_shoulder is None
    ):

        return None, None

    if not is_visible(left_landmark):
        return None, None

    if not is_visible(right_landmark):
        return None, None

    center = midpoint(
        left_shoulder,
        right_shoulder
    )

    width = distance_2d(
        left_shoulder,
        right_shoulder
    )

    if (
        width is None
        or width < MIN_SHOULDER_WIDTH * frame_width
    ):

        return None, None

    return center, width


# ============================================================
# HEAD MEASUREMENT
# ============================================================

def measure_frame(
    frame,
    frame_width=DEFAULT_FRAME_WIDTH,
    frame_height=DEFAULT_FRAME_HEIGHT
):
    """
    Measure nose position relative to shoulders.

    Note:
    The tilt measurement is the shoulder-line angle.
    It is used as a proxy for visible head/postural tilt,
    not as a true facial roll measurement.
    """

    nose_landmark = get_landmark(
        frame,
        LANDMARKS["nose"]
    )

    nose = get_xy(
        nose_landmark
    )
    head_down_pitch_proxy = None

    left_ear_landmark = get_landmark(
        frame,
        LANDMARKS["left_ear"]
    )
    right_ear_landmark = get_landmark(
        frame,
        LANDMARKS["right_ear"]
    )

    lower_face_reference, lower_face_reference_source = (
        get_lower_face_reference(frame)
    )
    nose_to_lower_face_angle_deg = None

    if (
        nose is not None
        and lower_face_reference is not None
    ):
        nose_to_lower_face_angle_deg = math.degrees(
            math.atan2(
                lower_face_reference[0] - nose[0],
                lower_face_reference[1] - nose[1]
            )
        )

    if not is_visible(nose_landmark):

        return {
            "valid": False,
            "nose": None,
            "shoulder_center": None,
            "shoulder_width": None,
            "relative_x": None,
            "relative_y": None,
            "tilt_deg": None,
            "nose_to_lower_face_angle_deg": (
                nose_to_lower_face_angle_deg
            ),
            "lower_face_reference_source": (
                lower_face_reference_source
            ),
            "nose_shoulder_drop": None,
            "nose_drop_from_baseline": None,
            "nose_to_lower_face_angle_change_deg": None,
            "head_down_pitch_proxy": None,
        }

    shoulder_center, shoulder_width = (
        get_shoulder_data(frame, frame_width)
    )

    if shoulder_center is None:

        return {
            "valid": False,
            "nose": nose,
            "shoulder_center": None,
            "shoulder_width": None,
            "relative_x": None,
            "relative_y": None,
            "tilt_deg": None,
            "nose_to_lower_face_angle_deg": (
                nose_to_lower_face_angle_deg
            ),
            "lower_face_reference_source": (
                lower_face_reference_source
            ),
            "nose_shoulder_drop": None,
            "nose_drop_from_baseline": None,
            "nose_to_lower_face_angle_change_deg": None,
            "head_down_pitch_proxy": None,
        }

    if (
        is_visible(left_ear_landmark)
        and is_visible(right_ear_landmark)
        and is_visible(nose_landmark)
    ):
        left_ear = get_xy(left_ear_landmark)
        right_ear = get_xy(right_ear_landmark)
        ear_span = distance_2d(left_ear, right_ear)
        if (
            ear_span is not None
            and ear_span > 0.25 * shoulder_width
        ):
            ear_mid = midpoint(left_ear, right_ear)
            head_down_pitch_proxy = (
                nose[1] - ear_mid[1]
            ) / ear_span

    relative_x = (
        nose[0]
        - shoulder_center[0]
    ) / shoulder_width

    relative_y = (
        nose[1]
        - shoulder_center[1]
    ) / shoulder_width

    left_shoulder = get_xy(
        get_landmark(
            frame,
            LANDMARKS["left_shoulder"]
        )
    )
    right_shoulder = get_xy(
        get_landmark(
            frame,
            LANDMARKS["right_shoulder"]
        )
    )

    nose_shoulder_drop = (nose[1] - shoulder_center[1]) / shoulder_width

    left_shoulder = get_xy(
        get_landmark(
            frame,
            LANDMARKS["left_shoulder"]
        )
    )

    right_shoulder = get_xy(
        get_landmark(
            frame,
            LANDMARKS["right_shoulder"]
        )
    )

    dx = (
        right_shoulder[0]
        - left_shoulder[0]
    )

    dy = (
        right_shoulder[1]
        - left_shoulder[1]
    )

    tilt_deg = math.degrees(
        math.atan2(
            dy,
            dx
        )
    )

    if tilt_deg > 90.0:
        tilt_deg -= 180.0

    elif tilt_deg < -90.0:
        tilt_deg += 180.0

    return {
        "valid": True,

        "nose": nose,

        "shoulder_center":
            shoulder_center,

        "shoulder_width":
            shoulder_width,

        "relative_x":
            relative_x,

        "relative_y":
            relative_y,

        "tilt_deg":
            tilt_deg,

        "nose_to_lower_face_angle_deg":
            nose_to_lower_face_angle_deg,

        "lower_face_reference_source":
            lower_face_reference_source,

        "nose_shoulder_drop":
            nose_shoulder_drop,

        "nose_drop_from_baseline":
            None,

        "nose_to_lower_face_angle_change_deg":
            None,

        "head_down_pitch_proxy":
            head_down_pitch_proxy,
    }


# ============================================================
# HEAD MOVEMENT
# ============================================================

def calculate_head_movement(
    previous,
    current,
    dt_s=None
):
    """
    Calculate normalized movement of the head.

    Nose displacement is divided by current
    shoulder width.
    """

    if dt_s is None:
        dt_s = 1.0 / DEFAULT_FPS

    if dt_s <= 0:
        return None

    if (
        not previous["valid"]
        or not current["valid"]
    ):

        return None

    previous_nose = (
        previous["nose"]
    )

    current_nose = (
        current["nose"]
    )

    shoulder_width = (
        current["shoulder_width"]
    )

    if (
        previous_nose is None
        or current_nose is None
        or shoulder_width is None
        or shoulder_width <= 0
    ):

        return None

    dx = current["relative_x"] - previous["relative_x"]
    dy = current["relative_y"] - previous["relative_y"]
    displacement = math.hypot(dx, dy)

    if displacement is None:
        return None

    return displacement / dt_s


# ============================================================
# SMOOTHING
# ============================================================

def smooth_values(
    values,
    window_frames
):
    """
    Median smoothing to reduce
    frame-to-frame noise.
    """

    if window_frames <= 1:
        return values[:]

    result = []

    half = window_frames // 2

    for i in range(
        len(values)
    ):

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
            for v in values[
                start:end
            ]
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
# EVENT CREATION
# ============================================================

def finish_event(
    events,
    event_type,
    start_index,
    end_index,
    values,
    fps
):

    if (
        start_index is None
        or end_index is None
        or end_index < start_index
    ):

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
            start_index:
            end_index + 1
        ]
        if v is not None
    ]

    if not valid_values:
        return

    start_time = (
        start_index / fps
    )

    end_time = (
        (end_index + 1) / fps
    )

    mean_value = (
        sum(valid_values)
        / len(valid_values)
    )

    peak_value = max(
        valid_values
    )

    events.append({

        "event_id": None,

        "type": event_type,

        "start_frame":
            int(start_index),

        "end_frame":
            int(end_index),

        "frame_span":
            int(
                end_index
                - start_index
                + 1
            ),

        "start_time_s":
            _r(start_time, 3),

        "end_time_s":
            _r(end_time, 3),

        "start_timestamp":
            _format_timestamp(
                start_time
            ),

        "end_timestamp":
            _format_timestamp(
                end_time
            ),

        "duration_s":
            _r(duration, 3),

        "duration_timestamp":
            _format_timestamp(
                duration
            ),

        "mean_value":
            _r(mean_value, 5),

        "peak_value":
            _r(peak_value, 5)
    })


# ============================================================
# EVENT DESCRIPTION
# ============================================================

def describe_movement_type(event_type):

    if event_type == "extreme_head_movement":
        return "extreme-intensity head movement"

    if event_type == "high_head_movement":
        return "high-intensity head movement"

    if event_type == "head_movement":
        return "noticeable head movement"

    return "head movement"


def movement_priority(
    event_type,
    peak_value,
    duration_s
):

    if event_type == "extreme_head_movement":

        return "high"

    if (
        event_type == "high_head_movement"
        and (
            peak_value >= 0.08
            or duration_s >= 1.0
        )
    ):

        return "high"

    if event_type == "high_head_movement":
        return "medium"

    return "low"


# ============================================================
# MERGE EVENTS
# ============================================================

def merge_events(events):
    """
    Merge nearby events of the same type.

    Mean movement is weighted by event duration.
    """

    if not events:
        return []

    events = sorted(
        events,
        key=lambda e: e["start_time_s"]
    )

    merged = []

    for event in events:

        if not merged:

            merged.append(
                event.copy()
            )

            continue

        previous = merged[-1]

        gap = (
            event["start_time_s"]
            - previous["end_time_s"]
        )

        same_type = (
            event["type"]
            == previous["type"]
        )

        if (
            same_type
            and gap <= MERGE_GAP_S
        ):

            previous_duration = (
                previous["duration_s"]
            )

            event_duration = (
                event["duration_s"]
            )

            total_duration = (
                previous_duration
                + event_duration
            )

            if total_duration > 0:

                weighted_mean = (
                    (
                        previous["mean_value"]
                        * previous_duration
                    )
                    +
                    (
                        event["mean_value"]
                        * event_duration
                    )
                ) / total_duration

            else:

                weighted_mean = (
                    previous["mean_value"]
                )

            previous["end_frame"] = (
                event["end_frame"]
            )

            previous["end_time_s"] = (
                event["end_time_s"]
            )

            previous["end_timestamp"] = (
                event["end_timestamp"]
            )

            previous["frame_span"] = (
                previous["end_frame"]
                - previous["start_frame"]
                + 1
            )

            previous["duration_s"] = _r(
                previous["end_time_s"]
                - previous["start_time_s"],
                3
            )

            previous["duration_timestamp"] = (
                _format_timestamp(
                    previous["duration_s"]
                )
            )

            previous["mean_value"] = _r(
                weighted_mean,
                5
            )

            previous["peak_value"] = max(
                previous["peak_value"],
                event["peak_value"]
            )

        else:

            merged.append(
                event.copy()
            )

    return merged


# ============================================================
# ASSIGN EVENT IDS
# ============================================================

def assign_event_ids(
    events,
    prefix
):

    for index, event in enumerate(
        events,
        start=1
    ):

        event["event_id"] = (
            f"{prefix}-{index:03d}"
        )

    return events


# ============================================================
# TILT EVENTS
# ============================================================

def analyze_tilt(
    measurements,
    fps
):
    """
    Detect periods where the shoulder line is
    noticeably tilted.

    This is a geometric measurement and should
    not automatically be interpreted as poor posture.
    """

    tilt_values = [

        m["tilt_deg"]
        if m["valid"]
        else None

        for m in measurements
    ]

    absolute_tilt_values = [

        abs(value)
        if value is not None
        else None

        for value in tilt_values
    ]

    events = []

    current_type = None

    start_index = None

    for i, value in enumerate(
        tilt_values
    ):

        if value is None:

            if current_type is not None:

                finish_event(
                    events,
                    current_type,
                    start_index,
                    i - 1,
                    absolute_tilt_values,
                    fps
                )

                current_type = None
                start_index = None

            continue

        abs_tilt = abs(value)

        if abs_tilt >= TILT_ENTER_DEG:

            new_type = "head_tilt"

        elif (
            current_type == "head_tilt"
            and abs_tilt >= TILT_EXIT_DEG
        ):

            new_type = "head_tilt"

        else:

            new_type = None

        if current_type is None:

            if new_type is not None:

                current_type = new_type

                start_index = i

        else:

            if new_type is None:

                finish_event(
                    events,
                    current_type,
                    start_index,
                    i - 1,
                    absolute_tilt_values,
                    fps
                )

                current_type = None
                start_index = None

    if current_type is not None:

        finish_event(
            events,
            current_type,
            start_index,
            len(tilt_values) - 1,
            absolute_tilt_values,
            fps
        )

    filtered = [
        event
        for event in events
        if event["duration_s"]
        >= MIN_TILT_EVENT_S
    ]

    return merge_events(
        filtered
    )


# ============================================================
# TRACKING GAPS
# ============================================================

def analyze_tracking_gaps(
    measurements,
    fps
):
    """
    Identify periods where reliable nose/shoulder
    measurements were unavailable.
    """

    gaps = []

    start_index = None

    for i, measurement in enumerate(
        measurements
    ):

        if not measurement["valid"]:

            if start_index is None:
                start_index = i

        else:

            if start_index is not None:

                end_index = i - 1

                duration = (
                    end_index
                    - start_index
                    + 1
                ) / fps

                if (
                    duration
                    >= TRACKING_GAP_WARNING_S
                ):

                    gaps.append({

                        "start_frame":
                            start_index,

                        "end_frame":
                            end_index,

                        "start_time_s":
                            _r(
                                start_index / fps,
                                3
                            ),

                        "end_time_s":
                            _r(
                                (end_index + 1)
                                / fps,
                                3
                            ),

                        "start_timestamp":
                            _format_timestamp(
                                start_index / fps
                            ),

                        "end_timestamp":
                            _format_timestamp(
                                (end_index + 1)
                                / fps
                            ),

                        "duration_s":
                            _r(
                                duration,
                                3
                            ),

                        "duration_timestamp":
                            _format_timestamp(
                                duration
                            ),

                        "frame_span":
                            end_index
                            - start_index
                            + 1
                    })

                start_index = None

    if start_index is not None:

        end_index = (
            len(measurements) - 1
        )

        duration = (
            end_index
            - start_index
            + 1
        ) / fps

        if (
            duration
            >= TRACKING_GAP_WARNING_S
        ):

            gaps.append({

                "start_frame":
                    start_index,

                "end_frame":
                    end_index,

                "start_time_s":
                    _r(
                        start_index / fps,
                        3
                    ),

                "end_time_s":
                    _r(
                        (end_index + 1)
                        / fps,
                        3
                    ),

                "start_timestamp":
                    _format_timestamp(
                        start_index / fps
                    ),

                "end_timestamp":
                    _format_timestamp(
                        (end_index + 1)
                        / fps
                    ),

                "duration_s":
                    _r(
                        duration,
                        3
                    ),

                "duration_timestamp":
                    _format_timestamp(
                        duration
                    ),

                "frame_span":
                    end_index
                    - start_index
                    + 1
            })

    return gaps


# ============================================================
# BUILD MOVEMENT EPISODES
# ============================================================

def build_movement_episodes(
    smoothed_movement,
    fps
):
    """
    Group all consecutive noticeable head movement
    into broader episodes.

    Unlike movement_events, an episode does not split
    when intensity changes from normal -> high -> extreme.
    """

    episodes = []

    start_index = None

    for i, value in enumerate(
        smoothed_movement
    ):

        active = (
            value is not None
            and value >= MOVEMENT_ENTER
        )

        if active:

            if start_index is None:
                start_index = i

        else:

            if start_index is not None:

                end_index = i - 1

                duration = (
                    end_index
                    - start_index
                    + 1
                ) / fps

                values = [
                    v
                    for v in smoothed_movement[
                        start_index:
                        end_index + 1
                    ]
                    if v is not None
                ]

                if values:

                    peak = max(values)

                    if peak >= EXTREME_MOVEMENT_THRESHOLD:
                        intensity = "extreme"

                    elif peak >= HIGH_MOVEMENT_THRESHOLD:
                        intensity = "high"

                    else:
                        intensity = "noticeable"

                    episodes.append({

                        "start_frame":
                            start_index,

                        "end_frame":
                            end_index,

                        "start_time_s":
                            _r(
                                start_index / fps,
                                3
                            ),

                        "end_time_s":
                            _r(
                                (end_index + 1) / fps,
                                3
                            ),

                        "start_timestamp":
                            _format_timestamp(
                                start_index / fps
                            ),

                        "end_timestamp":
                            _format_timestamp(
                                (end_index + 1) / fps
                            ),

                        "duration_s":
                            _r(
                                duration,
                                3
                            ),

                        "duration_timestamp":
                            _format_timestamp(
                                duration
                            ),

                        "mean_movement":
                            _r(
                                sum(values)
                                / len(values),
                                5
                            ),

                        "peak_movement":
                            _r(
                                peak,
                                5
                            ),

                        "peak_intensity":
                            intensity
                    })

                start_index = None

    if start_index is not None:

        end_index = (
            len(smoothed_movement) - 1
        )

        duration = (
            end_index
            - start_index
            + 1
        ) / fps

        values = [
            v
            for v in smoothed_movement[
                start_index:
                end_index + 1
            ]
            if v is not None
        ]

        if values:

            peak = max(values)

            if peak >= EXTREME_MOVEMENT_THRESHOLD:
                intensity = "extreme"

            elif peak >= HIGH_MOVEMENT_THRESHOLD:
                intensity = "high"

            else:
                intensity = "noticeable"

            episodes.append({

                "start_frame":
                    start_index,

                "end_frame":
                    end_index,

                "start_time_s":
                    _r(
                        start_index / fps,
                        3
                    ),

                "end_time_s":
                    _r(
                        (end_index + 1) / fps,
                        3
                    ),

                "start_timestamp":
                    _format_timestamp(
                        start_index / fps
                    ),

                "end_timestamp":
                    _format_timestamp(
                        (end_index + 1) / fps
                    ),

                "duration_s":
                    _r(
                        duration,
                        3
                    ),

                "duration_timestamp":
                    _format_timestamp(
                        duration
                    ),

                "mean_movement":
                    _r(
                        sum(values)
                        / len(values),
                        5
                    ),

                "peak_movement":
                    _r(
                        peak,
                        5
                    ),

                "peak_intensity":
                    intensity
            })

    for index, episode in enumerate(
        episodes,
        start=1
    ):

        episode["episode_id"] = (
            f"HEAD-EPISODE-{index:03d}"
        )

    return episodes


# ============================================================
# PERIOD FORMATTER
# ============================================================

def format_periods(
    events,
    limit=10
):

    periods = []

    for event in events[:limit]:

        periods.append({

            "event_id":
                event.get("event_id"),

            "start_frame":
                event.get("start_frame"),

            "end_frame":
                event.get("end_frame"),

            "start_time_s":
                event.get("start_time_s"),

            "end_time_s":
                event.get("end_time_s"),

            "start_timestamp":
                event.get("start_timestamp"),

            "end_timestamp":
                event.get("end_timestamp"),

            "duration_s":
                event.get("duration_s"),

            "duration_timestamp":
                event.get("duration_timestamp"),

            "mean_value":
                event.get("mean_value"),

            "peak_value":
                event.get("peak_value")
        })

    return periods


# ============================================================
# MAIN ANALYSIS
# ============================================================

def analyze_head_movement(
    frames,
    fps,
    frame_width=DEFAULT_FRAME_WIDTH,
    frame_height=DEFAULT_FRAME_HEIGHT
):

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

    total_frames = len(frames)

    # --------------------------------------------------------
    # Frame measurements
    # --------------------------------------------------------

    frames_px = [scale_frame(f, frame_width, frame_height) for f in frames]
    measurements = [measure_frame(f, frame_width, frame_height) for f in frames_px]

    head_down_tilt_events = []

    # --------------------------------------------------------
    # Frame-to-frame movement
    # --------------------------------------------------------

    raw_movement = [
        None
    ] * total_frames

    for i in range(
        1,
        total_frames
    ):

        raw_movement[i] = (
            calculate_head_movement(
                measurements[i - 1],
                measurements[i]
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

    smoothed_movement = smooth_values(
        raw_movement,
        smoothing_frames
    )

    # --------------------------------------------------------
    # Valid frames
    # --------------------------------------------------------

    valid_frames = sum(
        1
        for m in measurements
        if m["valid"]
    )

    invalid_frames = (
        total_frames
        - valid_frames
    )

    valid_percentage = _safe_percentage(
        valid_frames,
        total_frames
    )

    # --------------------------------------------------------
    # Movement statistics
    # --------------------------------------------------------

    valid_movement = [
        value
        for value in smoothed_movement
        if value is not None
    ]

    measurable_frames = len(
        valid_movement
    )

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

    movement_frames = sum(
        1
        for value in smoothed_movement
        if (
            value is not None
            and value >= MOVEMENT_ENTER
        )
    )

    high_movement_frames = sum(
        1
        for value in smoothed_movement
        if (
            value is not None
            and value >= HIGH_MOVEMENT_THRESHOLD
        )
    )

    extreme_movement_frames = sum(
        1
        for value in smoothed_movement
        if (
            value is not None
            and value >= EXTREME_MOVEMENT_THRESHOLD
        )
    )

    movement_percentage = _safe_percentage(
        movement_frames,
        measurable_frames
    )

    high_movement_percentage = _safe_percentage(
        high_movement_frames,
        measurable_frames
    )

    extreme_movement_percentage = _safe_percentage(
        extreme_movement_frames,
        measurable_frames
    )

    # --------------------------------------------------------
    # Movement events
    # --------------------------------------------------------

    movement_events = []

    current_type = None

    start_index = None

    for i, value in enumerate(
        smoothed_movement
    ):

        if value is None:

            if current_type is not None:

                finish_event(
                    movement_events,
                    current_type,
                    start_index,
                    i - 1,
                    smoothed_movement,
                    fps
                )

                current_type = None
                start_index = None

            continue

        # ----------------------------------------------------
        # Determine intensity category
        # ----------------------------------------------------

        if (
            value
            >= EXTREME_MOVEMENT_THRESHOLD
        ):

            new_type = (
                "extreme_head_movement"
            )

        elif (
            value
            >= HIGH_MOVEMENT_THRESHOLD
        ):

            new_type = (
                "high_head_movement"
            )

        elif (
            current_type is not None
            and value >= MOVEMENT_EXIT
        ):

            # Hysteresis:
            # once movement starts, allow it to continue
            # slightly below MOVEMENT_ENTER.
            new_type = current_type

        elif (
            value
            >= MOVEMENT_ENTER
        ):

            new_type = "head_movement"

        else:

            new_type = None

        # ----------------------------------------------------
        # Start event
        # ----------------------------------------------------

        if current_type is None:

            if new_type is not None:

                current_type = new_type
                start_index = i

            continue

        # ----------------------------------------------------
        # Continue same category
        # ----------------------------------------------------

        if new_type == current_type:

            continue

        # ----------------------------------------------------
        # Intensity changed
        # ----------------------------------------------------

        finish_event(
            movement_events,
            current_type,
            start_index,
            i - 1,
            smoothed_movement,
            fps
        )

        if new_type is not None:

            current_type = new_type
            start_index = i

        else:

            current_type = None
            start_index = None

    # --------------------------------------------------------
    # Finish final event
    # --------------------------------------------------------

    if current_type is not None:

        finish_event(
            movement_events,
            current_type,
            start_index,
            total_frames - 1,
            smoothed_movement,
            fps
        )

    # --------------------------------------------------------
    # Filter short events
    # --------------------------------------------------------

    filtered_events = []

    for event in movement_events:

        event_type = event["type"]

        duration = event["duration_s"]

        if (
            event_type
            == "high_head_movement"
        ):

            if (
                duration
                >= MIN_HIGH_MOVEMENT_DURATION
            ):

                filtered_events.append(
                    event
                )

        elif (
            event_type
            == "extreme_head_movement"
        ):

            if (
                duration
                >= MIN_EXTREME_MOVEMENT_DURATION
            ):

                filtered_events.append(
                    event
                )

        else:

            if duration >= 0.20:

                filtered_events.append(
                    event
                )

    movement_events = merge_events(
        filtered_events
    )

    movement_events = assign_event_ids(
        movement_events,
        "HEAD-MOVE"
    )

    # --------------------------------------------------------
    # Head movement episodes
    # --------------------------------------------------------

    movement_episodes = (
        build_movement_episodes(
            smoothed_movement,
            fps
        )
    )

    # --------------------------------------------------------
    # Head tilt
    # --------------------------------------------------------

    tilt_events = analyze_tilt(
        measurements,
        fps
    )

    tilt_events = assign_event_ids(
        tilt_events,
        "HEAD-TILT"
    )

    # --------------------------------------------------------
    # Tracking gaps
    # --------------------------------------------------------

    tracking_gaps = (
        analyze_tracking_gaps(
            measurements,
            fps
        )
    )

    for index, gap in enumerate(
        tracking_gaps,
        start=1
    ):

        gap["gap_id"] = (
            f"HEAD-GAP-{index:03d}"
        )

    # --------------------------------------------------------
    # Tilt statistics
    # --------------------------------------------------------

    tilt_values = [

        abs(m["tilt_deg"])

        for m in measurements

        if (
            m["valid"]
            and m["tilt_deg"] is not None
        )
    ]

    if tilt_values:

        mean_tilt = (
            sum(tilt_values)
            / len(tilt_values)
        )

        median_tilt = median(
            tilt_values
        )

        peak_tilt = max(
            tilt_values
        )

    else:

        mean_tilt = 0.0
        median_tilt = 0.0
        peak_tilt = 0.0

    # --------------------------------------------------------
    # Nose position statistics
    # --------------------------------------------------------

    relative_x_values = [

        m["relative_x"]

        for m in measurements

        if (
            m["valid"]
            and m["relative_x"] is not None
        )
    ]

    relative_y_values = [

        m["relative_y"]

        for m in measurements

        if (
            m["valid"]
            and m["relative_y"] is not None
        )
    ]

    if relative_x_values:

        mean_relative_x = (
            sum(relative_x_values)
            / len(relative_x_values)
        )

        peak_relative_x = max(
            abs(v)
            for v in relative_x_values
        )

    else:

        mean_relative_x = 0.0
        peak_relative_x = 0.0

    if relative_y_values:

        mean_relative_y = (
            sum(relative_y_values)
            / len(relative_y_values)
        )

        peak_relative_y = max(
            abs(v)
            for v in relative_y_values
        )

    else:

        mean_relative_y = 0.0
        peak_relative_y = 0.0

    # --------------------------------------------------------
    # Event counts
    # --------------------------------------------------------

    high_events = [

        event
        for event in movement_events

        if event["type"]
        in (
            "high_head_movement",
            "extreme_head_movement"
        )
    ]

    extreme_events = [

        event
        for event in movement_events

        if (
            event["type"]
            == "extreme_head_movement"
        )
    ]

    normal_events = [

        event
        for event in movement_events

        if (
            event["type"]
            == "head_movement"
        )
    ]

    # --------------------------------------------------------
    # Event duration statistics
    # --------------------------------------------------------

    total_movement_event_time = sum(
        event["duration_s"]
        for event in movement_events
    )

    total_high_event_time = sum(
        event["duration_s"]
        for event in high_events
    )

    total_extreme_event_time = sum(
        event["duration_s"]
        for event in extreme_events
    )

    longest_movement_event = (
        max(
            movement_events,
            key=lambda e: e["duration_s"]
        )
        if movement_events
        else None
    )

    longest_high_event = (
        max(
            high_events,
            key=lambda e: e["duration_s"]
        )
        if high_events
        else None
    )

    # --------------------------------------------------------
    # Recording duration
    # --------------------------------------------------------

    duration_s = (
        total_frames / fps
        if total_frames
        else 0.0
    )

    duration_minutes = (
        duration_s / 60.0
        if duration_s > 0
        else 0.0
    )

    movement_events_per_minute = (
        len(movement_events)
        / duration_minutes
        if duration_minutes > 0
        else 0.0
    )

    # --------------------------------------------------------
    # Warnings
    # --------------------------------------------------------

    warnings = []

    if valid_percentage < 80.0:

        warnings.append(
            "Head landmarks were not reliably "
            "available in a noticeable portion "
            "of the recording. Head movement "
            "statistics may therefore be incomplete."
        )

    if invalid_frames > 0:

        warnings.append(
            f"{invalid_frames} frame(s) did not contain "
            "enough reliable nose and shoulder landmarks "
            "for head analysis."
        )

    if tracking_gaps:

        longest_gap = max(
            tracking_gaps,
            key=lambda g: g["duration_s"]
        )

        warnings.append(
            "At least one head-tracking gap exceeded "
            f"{TRACKING_GAP_WARNING_S:.1f} second. "
            "For example, a gap occurred from "
            f"{longest_gap['start_timestamp']} to "
            f"{longest_gap['end_timestamp']} "
            f"({longest_gap['duration_s']:.2f}s). "
            "Movement statistics during unavailable "
            "frames were not interpreted."
        )

    if (
        peak_tilt >= 15.0
        and tilt_events
    ):

        warnings.append(
            "Some shoulder-line tilt values were "
            "relatively large. Verify that the camera "
            "was level and that the presenter was not "
            "rotating or repositioning before treating "
            "these values as a head-posture issue."
        )

    # --------------------------------------------------------
    # Findings
    # --------------------------------------------------------

    findings = []

    # --------------------------------------------------------
    # Finding 1: higher-intensity movement
    # --------------------------------------------------------

    if high_events:

        periods = format_periods(
            high_events,
            limit=8
        )

        peak_event = max(
            high_events,
            key=lambda e: e["peak_value"]
        )

        priority = "medium"

        if extreme_events:
            priority = "high"

        elif (
            high_movement_percentage
            >= 5.0
        ):

            priority = "high"

        elif (
            high_movement_percentage
            >= 2.0
        ):

            priority = "medium"

        else:

            priority = "low"

        if extreme_events:

            description = (
                f"{len(high_events)} higher-intensity "
                "head-movement period(s) were detected. "
                f"The strongest period occurred from "
                f"{peak_event['start_timestamp']} to "
                f"{peak_event['end_timestamp']}, "
                f"lasting {peak_event['duration_s']:.2f}s, "
                f"with peak normalized movement of "
                f"{peak_event['peak_value']:.3f}. "
                "Because extreme movement can result from "
                "turning, repositioning, or tracking changes, "
                "this should be reviewed in context rather "
                "than automatically treated as poor delivery."
            )

        else:

            description = (
                f"{len(high_events)} higher-intensity "
                "head-movement period(s) were detected, "
                "covering approximately "
                f"{total_high_event_time:.2f}s in total. "
                f"The strongest period occurred from "
                f"{peak_event['start_timestamp']} to "
                f"{peak_event['end_timestamp']}, "
                f"with a peak normalized movement of "
                f"{peak_event['peak_value']:.3f}. "
                "These periods may be worth reviewing "
                "to determine whether the movement supports "
                "emphasis or becomes distracting."
            )

        findings.append({

            "type":
                "higher_head_movement",

            "code":
                "HEAD_HIGH_MOVEMENT",

            "priority":
                priority,

            "severity":
                priority,

            "description":
                description,

            "evidence": {

                "high_movement_periods":
                    len(high_events),

                "extreme_movement_periods":
                    len(extreme_events),

                "percentage_of_measurable_frames":
                    _r(
                        high_movement_percentage,
                        2
                    ),

                "total_event_time_s":
                    _r(
                        total_high_event_time,
                        2
                    ),

                "strongest_event":
                    peak_event["event_id"],

                "peak_normalized_movement":
                    _r(
                        peak_event["peak_value"],
                        5
                    )
            },

            "timing": {

                "sample_periods":
                    periods,

                "strongest_period": {

                    "event_id":
                        peak_event["event_id"],

                    "start_timestamp":
                        peak_event[
                            "start_timestamp"
                        ],

                    "end_timestamp":
                        peak_event[
                            "end_timestamp"
                        ],

                    "duration_s":
                        peak_event[
                            "duration_s"
                        ]
                }
            },

            "metrics": {

                "count":
                    len(high_events),

                "extreme_count":
                    len(extreme_events),

                "percentage":
                    _r(
                        high_movement_percentage,
                        2
                    ),

                "total_duration_s":
                    _r(
                        total_high_event_time,
                        2
                    ),

                "peak":
                    _r(
                        peak_event["peak_value"],
                        5
                    )
            }
        })

    # --------------------------------------------------------
    # Finding 2: recurring head movement
    # --------------------------------------------------------

    if len(movement_episodes) >= 3:

        longest_episode = max(
            movement_episodes,
            key=lambda e: e["duration_s"]
        )

        findings.append({

            "type":
                "recurring_head_movement",

            "code":
                "HEAD_RECURRING_MOVEMENT",

            "priority":
                "medium"
                if len(movement_episodes) >= 8
                else "low",

            "severity":
                "medium"
                if len(movement_episodes) >= 8
                else "information",

            "description":
                f"{len(movement_episodes)} distinct "
                "head-movement episode(s) were detected "
                "across the recording, averaging "
                f"{movement_events_per_minute:.1f} movement "
                "episodes per minute. The longest episode "
                f"occurred from "
                f"{longest_episode['start_timestamp']} "
                f"to {longest_episode['end_timestamp']} "
                f"({longest_episode['duration_s']:.2f}s). "
                "Frequent movement is not automatically "
                "negative; the main consideration is whether "
                "it supports emphasis and engagement or "
                "creates unnecessary visual distraction.",

            "evidence": {

                "episode_count":
                    len(movement_episodes),

                "episodes_per_minute":
                    _r(
                        movement_events_per_minute,
                        2
                    ),

                "movement_percentage":
                    _r(
                        movement_percentage,
                        2
                    ),

                "longest_episode":
                    longest_episode[
                        "episode_id"
                    ]
            },

            "timing": {

                "longest_episode": {

                    "episode_id":
                        longest_episode[
                            "episode_id"
                        ],

                    "start_timestamp":
                        longest_episode[
                            "start_timestamp"
                        ],

                    "end_timestamp":
                        longest_episode[
                            "end_timestamp"
                        ],

                    "duration_s":
                        longest_episode[
                            "duration_s"
                        ],

                    "peak_intensity":
                        longest_episode[
                            "peak_intensity"
                        ]
                },

                "sample_episodes":
                    movement_episodes[:8]
            },

            "metrics": {

                "episode_count":
                    len(movement_episodes),

                "episodes_per_minute":
                    _r(
                        movement_events_per_minute,
                        2
                    ),

                "movement_percentage":
                    _r(
                        movement_percentage,
                        2
                    )
            }
        })

    # --------------------------------------------------------
    # Finding 3: head tilt
    # --------------------------------------------------------

    if tilt_events:

        longest_tilt = max(
            tilt_events,
            key=lambda e: e["duration_s"]
        )

        peak_tilt_event = max(
            tilt_events,
            key=lambda e: e["peak_value"]
        )

        tilt_priority = "low"

        if (
            len(tilt_events) >= 5
            or peak_tilt >= 15.0
        ):

            tilt_priority = "medium"

        description = (
            f"{len(tilt_events)} noticeable "
            "shoulder-line tilt period(s) were detected. "
            f"The longest period occurred from "
            f"{longest_tilt['start_timestamp']} to "
            f"{longest_tilt['end_timestamp']} "
            f"({longest_tilt['duration_s']:.2f}s), "
            f"while the largest measured tilt reached "
            f"{peak_tilt_event['peak_value']:.2f}°. "
            "This measurement uses the shoulder-line angle "
            "as a visible proxy and should therefore be "
            "interpreted together with camera angle, body "
            "rotation, and presentation context."
        )

        findings.append({

            "type":
                "head_tilt_periods",

            "code":
                "HEAD_TILT",

            "priority":
                tilt_priority,

            "severity":
                "information"
                if tilt_priority == "low"
                else tilt_priority,

            "description":
                description,

            "evidence": {

                "tilt_period_count":
                    len(tilt_events),

                "mean_tilt_deg":
                    _r(
                        mean_tilt,
                        2
                    ),

                "peak_tilt_deg":
                    _r(
                        peak_tilt,
                        2
                    ),

                "longest_period_s":
                    _r(
                        longest_tilt[
                            "duration_s"
                        ],
                        2
                    ),

                "peak_event":
                    peak_tilt_event[
                        "event_id"
                    ]
            },

            "timing": {

                "longest_period": {

                    "event_id":
                        longest_tilt[
                            "event_id"
                        ],

                    "start_timestamp":
                        longest_tilt[
                            "start_timestamp"
                        ],

                    "end_timestamp":
                        longest_tilt[
                            "end_timestamp"
                        ],

                    "duration_s":
                        longest_tilt[
                            "duration_s"
                        ]
                },

                "strongest_period": {

                    "event_id":
                        peak_tilt_event[
                            "event_id"
                        ],

                    "start_timestamp":
                        peak_tilt_event[
                            "start_timestamp"
                        ],

                    "end_timestamp":
                        peak_tilt_event[
                            "end_timestamp"
                        ],

                    "peak_tilt_deg":
                        peak_tilt_event[
                            "peak_value"
                        ]
                },

                "sample_periods":
                    format_periods(
                        tilt_events,
                        limit=8
                    )
            },

            "metrics": {

                "count":
                    len(tilt_events),

                "mean_tilt_deg":
                    _r(
                        mean_tilt,
                        2
                    ),

                "peak_tilt_deg":
                    _r(
                        peak_tilt,
                        2
                    ),

                "longest_duration_s":
                    _r(
                        longest_tilt[
                            "duration_s"
                        ],
                        2
                    )
            }
        })

    # --------------------------------------------------------
    # Finding 4: limited data
    # --------------------------------------------------------

    if valid_percentage < 95.0:

        findings.append({

            "type":
                "data_quality",

            "code":
                "HEAD_DATA_QUALITY",

            "priority":
                "information",

            "severity":
                "information",

            "description":
                f"Reliable nose and shoulder landmarks "
                f"were available for {valid_percentage:.1f}% "
                "of the recording. The remaining frames "
                "were excluded from movement calculations "
                "rather than being treated as evidence of "
                "poor head movement.",

            "evidence": {

                "valid_frames":
                    valid_frames,

                "invalid_frames":
                    invalid_frames,

                "valid_percentage":
                    _r(
                        valid_percentage,
                        2
                    )
            },

            "timing": {

                "tracking_gaps":
                    tracking_gaps[:10]
            },

            "metrics": {

                "valid_percentage":
                    _r(
                        valid_percentage,
                        2
                    ),

                "invalid_frames":
                    invalid_frames,

                "tracking_gap_count":
                    len(tracking_gaps)
            }
        })

    # --------------------------------------------------------
    # Coaching interpretation
    # --------------------------------------------------------

    coaching_interpretation = []

    for finding in findings:

        if finding["type"] == "higher_head_movement":

            coaching_interpretation.append({

                "code":
                    finding["code"],

                "what_it_means":
                    "Some periods contained stronger-than-normal "
                    "head movement relative to shoulder width.",

                "presentation_impact":
                    "Intentional head movement can support "
                    "engagement and emphasis, but repeated "
                    "or unusually strong movement may draw "
                    "attention away from the spoken message.",

                "suggested_action":
                    "Review the highlighted timestamps and "
                    "keep stronger head movement mainly for "
                    "intentional emphasis. During explanations "
                    "or key information, return to a stable "
                    "centered position.",

                "evidence":
                    finding["evidence"],

                "timing":
                    finding["timing"]
            })

        elif finding["type"] == "recurring_head_movement":

            coaching_interpretation.append({

                "code":
                    finding["code"],

                "what_it_means":
                    "Head movement occurred across multiple "
                    "separate episodes rather than being limited "
                    "to one isolated moment.",

                "presentation_impact":
                    "Frequent movement can look energetic and "
                    "engaging when purposeful, but unnecessary "
                    "movement can reduce visual stability.",

                "suggested_action":
                    "Use head movement deliberately when "
                    "emphasizing a key point, asking a question, "
                    "or transitioning between ideas. Between "
                    "these moments, allow the head to settle "
                    "naturally.",

                "evidence":
                    finding["evidence"],

                "timing":
                    finding["timing"]
            })

        elif finding["type"] == "head_tilt_periods":

            coaching_interpretation.append({

                "code":
                    finding["code"],

                "what_it_means":
                    "The shoulder line showed noticeable "
                    "tilt during several periods.",

                "presentation_impact":
                    "A sustained visible tilt can affect the "
                    "perceived stability of the presenter, "
                    "although camera angle and body rotation "
                    "can also produce this measurement.",

                "suggested_action":
                    "Check the highlighted periods in the video. "
                    "If the tilt comes from your own position, "
                    "practice returning to a comfortable level "
                    "shoulder position during important points. "
                    "Also verify that the camera itself is level.",

                "evidence":
                    finding["evidence"],

                "timing":
                    finding["timing"]
            })

    # --------------------------------------------------------
    # Priority issues
    # --------------------------------------------------------

    priority_order = {
        "high": 0,
        "medium": 1,
        "low": 2,
        "information": 3
    }

    priority_findings = [

        finding
        for finding in findings

        if finding["type"]
        != "data_quality"
    ]

    priority_findings.sort(
        key=lambda finding: (
            priority_order.get(
                finding.get(
                    "priority",
                    "information"
                ),
                4
            ),

            -float(
                finding.get(
                    "metrics",
                    {}
                ).get(
                    "percentage",
                    0
                )
            )
        )
    )

    priority_issues = []

    for finding in priority_findings:

        priority_issues.append({

            "code":
                finding["code"],

            "priority":
                finding.get(
                    "priority",
                    "information"
                ),

            "description":
                finding["description"],

            "evidence":
                finding.get(
                    "evidence"
                ),

            "timing":
                finding.get(
                    "timing"
                ),

            "metrics":
                finding.get(
                    "metrics"
                )
        })

    # --------------------------------------------------------
    # Overall interpretation
    # --------------------------------------------------------

    if not movement_events:

        movement_interpretation = (
            "No sustained noticeable head-movement "
            "events passed the configured movement "
            "thresholds."
        )

    else:

        movement_interpretation = (
            f"{len(movement_events)} measurable "
            "head-movement event(s) were identified, "
            f"with movement present in "
            f"{movement_percentage:.1f}% of measurable "
            "frames."
        )

    if high_events:

        intensity_interpretation = (
            f"{len(high_events)} higher-intensity "
            "period(s) were identified, including "
            f"{len(extreme_events)} extreme-intensity "
            "period(s)."
        )

    else:

        intensity_interpretation = (
            "No sustained higher-intensity head-movement "
            "periods were identified."
        )

    if tilt_events:

        tilt_interpretation = (
            f"{len(tilt_events)} noticeable shoulder-line "
            "tilt period(s) were identified, with a "
            f"maximum measured tilt of "
            f"{peak_tilt:.1f}°."
        )

    else:

        tilt_interpretation = (
            "No sustained noticeable shoulder-line "
            "tilt periods were identified."
        )

    downward_tilt_interpretation = ""

    overall_summary_text = (
        movement_interpretation
        + " "
        + intensity_interpretation
        + " "
        + tilt_interpretation
        + downward_tilt_interpretation
    )

    # --------------------------------------------------------
    # Frame measurements
    # --------------------------------------------------------

    frame_measurements = []

    for i in range(
        total_frames
    ):

        measurement = measurements[i]

        movement_value = (
            smoothed_movement[i]
        )

        if movement_value is None:

            movement_intensity = (
                "unavailable"
            )

        elif (
            movement_value
            >= EXTREME_MOVEMENT_THRESHOLD
        ):

            movement_intensity = (
                "extreme"
            )

        elif (
            movement_value
            >= HIGH_MOVEMENT_THRESHOLD
        ):

            movement_intensity = (
                "high"
            )

        elif (
            movement_value
            >= MOVEMENT_ENTER
        ):

            movement_intensity = (
                "noticeable"
            )

        elif (
            movement_value
            >= MOVEMENT_EXIT
        ):

            movement_intensity = (
                "low"
            )

        else:

            movement_intensity = (
                "minimal"
            )

        frame_measurements.append({

            "frame":
                i,

            "time_s":
                _r(
                    (
                        frame_timestamps_s[i]
                        if frame_timestamps_s[i] is not None
                        else i / fps
                    ),
                    3
                ),

            "timestamp":
                _format_timestamp(
                    (
                        frame_timestamps_s[i]
                        if frame_timestamps_s[i] is not None
                        else i / fps
                    )
                ),

            "valid":
                measurement["valid"],

            "nose":
                (
                    {
                        "x":
                            _r(
                                measurement[
                                    "nose"
                                ][0],
                                5
                            ),

                        "y":
                            _r(
                                measurement[
                                    "nose"
                                ][1],
                                5
                            )
                    }

                    if measurement["nose"]
                    is not None

                    else None
                ),

            "lower_face_reference_source":
                measurement[
                    "lower_face_reference_source"
                ],

            "nose_shoulder_drop":
                (
                    _r(
                        measurement["nose_shoulder_drop"],
                        5
                    )
                    if measurement["nose_shoulder_drop"] is not None
                    else None
                ),

            "nose_shoulder_drop_smoothed":
                (
                    _r(
                        measurement.get(
                            "nose_shoulder_drop_smoothed"
                        ),
                        5
                    )
                    if measurement.get(
                        "nose_shoulder_drop_smoothed"
                    ) is not None
                    else None
                ),

            "nose_to_lower_face_angle_deg":
                (
                    _r(
                        measurement[
                            "nose_to_lower_face_angle_deg"
                        ],
                        3
                    )
                    if measurement[
                        "nose_to_lower_face_angle_deg"
                    ] is not None
                    else None
                ),

            "nose_drop_from_baseline":
                (
                    _r(
                        measurement[
                            "nose_drop_from_baseline"
                        ],
                        5
                    )
                    if measurement[
                        "nose_drop_from_baseline"
                    ] is not None
                    else None
                ),

            "nose_to_lower_face_angle_change_deg":
                (
                    _r(
                        measurement[
                            "nose_to_lower_face_angle_change_deg"
                        ],
                        3
                    )
                    if measurement[
                        "nose_to_lower_face_angle_change_deg"
                    ] is not None
                    else None
                ),

            "shoulder_center":
                (
                    {
                        "x":
                            _r(
                                measurement[
                                    "shoulder_center"
                                ][0],
                                5
                            ),

                        "y":
                            _r(
                                measurement[
                                    "shoulder_center"
                                ][1],
                                5
                            )
                    }

                    if measurement[
                        "shoulder_center"
                    ] is not None

                    else None
                ),

            "shoulder_width":
                (
                    _r(
                        measurement[
                            "shoulder_width"
                        ],
                        5
                    )

                    if measurement[
                        "shoulder_width"
                    ] is not None

                    else None
                ),

            "head_down_pitch_proxy":
                (
                    _r(
                        measurement["head_down_pitch_proxy"],
                        5
                    )
                    if measurement["head_down_pitch_proxy"] is not None
                    else None
                ),

            "relative_head_x":
                (
                    _r(
                        measurement[
                            "relative_x"
                        ],
                        5
                    )

                    if measurement[
                        "relative_x"
                    ] is not None

                    else None
                ),

            "relative_head_y":
                (
                    _r(
                        measurement[
                            "relative_y"
                        ],
                        5
                    )

                    if measurement[
                        "relative_y"
                    ] is not None

                    else None
                ),

            "shoulder_line_tilt_deg":
                (
                    _r(
                        measurement[
                            "tilt_deg"
                        ],
                        3
                    )

                    if measurement[
                        "tilt_deg"
                    ] is not None

                    else None
                ),

            "head_movement":
                (
                    _r(
                        movement_value,
                        5
                    )

                    if movement_value
                    is not None

                    else None
                ),

            "movement_intensity":
                movement_intensity
        })

    # --------------------------------------------------------
    # Duration summaries
    # --------------------------------------------------------

    if longest_movement_event:

        longest_movement_info = {

            "event_id":
                longest_movement_event[
                    "event_id"
                ],

            "start_timestamp":
                longest_movement_event[
                    "start_timestamp"
                ],

            "end_timestamp":
                longest_movement_event[
                    "end_timestamp"
                ],

            "duration_s":
                longest_movement_event[
                    "duration_s"
                ],

            "peak_movement":
                longest_movement_event[
                    "peak_value"
                ]
        }

    else:

        longest_movement_info = None

    if longest_high_event:

        longest_high_info = {

            "event_id":
                longest_high_event[
                    "event_id"
                ],

            "start_timestamp":
                longest_high_event[
                    "start_timestamp"
                ],

            "end_timestamp":
                longest_high_event[
                    "end_timestamp"
                ],

            "duration_s":
                longest_high_event[
                    "duration_s"
                ],

            "peak_movement":
                longest_high_event[
                    "peak_value"
                ]
        }

    else:

        longest_high_info = None

    # --------------------------------------------------------
    # Final JSON
    # --------------------------------------------------------

    result = {

        "schema_version":
            "2.0",

        "analysis":
            "head_movement",

        "recording": {

            "total_frames":
                total_frames,

            "fps":
                fps,

            "duration_s":
                _r(
                    duration_s,
                    3
                ),

            "duration_timestamp":
                _format_timestamp(
                    duration_s
                )
        },

        "overall_summary": {

            "valid_head_frames":
                valid_frames,

            "valid_head_percentage":
                _r(
                    valid_percentage,
                    2
                ),

            "invalid_frames":
                invalid_frames,

            "measurable_movement_frames":
                measurable_frames,

            "mean_head_movement":
                _r(
                    mean_movement,
                    5
                ),

            "median_head_movement":
                _r(
                    median_movement,
                    5
                ),

            "peak_head_movement":
                _r(
                    peak_movement,
                    5
                ),

            "movement_percentage":
                _r(
                    movement_percentage,
                    2
                ),

            "high_movement_percentage":
                _r(
                    high_movement_percentage,
                    2
                ),

            "extreme_movement_percentage":
                _r(
                    extreme_movement_percentage,
                    2
                ),

            "mean_tilt_deg":
                _r(
                    mean_tilt,
                    3
                ),

            "median_tilt_deg":
                _r(
                    median_tilt,
                    3
                ),

            "peak_tilt_deg":
                _r(
                    peak_tilt,
                    3
                ),

            "mean_relative_head_x":
                _r(
                    mean_relative_x,
                    5
                ),

            "peak_relative_head_x":
                _r(
                    peak_relative_x,
                    5
                ),

            "mean_relative_head_y":
                _r(
                    mean_relative_y,
                    5
                ),

            "peak_relative_head_y":
                _r(
                    peak_relative_y,
                    5
                ),

            "movement_event_count":
                len(movement_events),

            "movement_episode_count":
                len(movement_episodes),

            "movement_events_per_minute":
                _r(
                    movement_events_per_minute,
                    2
                ),

            "total_movement_event_time_s":
                _r(
                    total_movement_event_time,
                    2
                ),

            "total_high_movement_time_s":
                _r(
                    total_high_event_time,
                    2
                ),

            "total_extreme_movement_time_s":
                _r(
                    total_extreme_event_time,
                    2
                ),

            "longest_movement_event":
                longest_movement_info,

            "longest_high_movement_event":
                longest_high_info,

            "head_tilt_event_count":
                len(tilt_events),

            "head_down_tilt_event_count":
                len(head_down_tilt_events),

            "tracking_gap_count":
                len(tracking_gaps),

            "overall_interpretation":
                overall_summary_text
        },

        "movement_events":
            movement_events,

        "movement_episodes":
            movement_episodes,

        "head_tilt_events":
            tilt_events,

        "head_down_tilt_events":
            head_down_tilt_events,

        "tracking_gaps":
            tracking_gaps,

        "findings":
            findings,

        "priority_issues":
            priority_issues,

        "coaching_interpretation":
            coaching_interpretation,

        "warnings":
            warnings,

        "frame_measurements":
            frame_measurements,

        "analysis_config": {

            "min_visibility":
                MIN_VISIBILITY,

            "frame_width":
                frame_width,

            "frame_height":
                frame_height,

            "head_down_event_source":
                "posture_analyzer",

            "head_down_pitch_proxy":
                "(nose_y - ear_mid_y) / ear_span; larger means more down",

            "requested_fps":
                requested_fps,

            "effective_fps":
                fps,

            "min_shoulder_width":
                MIN_SHOULDER_WIDTH,

            "movement_enter":
                MOVEMENT_ENTER,

            "movement_exit":
                MOVEMENT_EXIT,

            "high_movement_threshold":
                HIGH_MOVEMENT_THRESHOLD,

            "extreme_movement_threshold":
                EXTREME_MOVEMENT_THRESHOLD,

            "min_high_movement_duration":
                MIN_HIGH_MOVEMENT_DURATION,

            "min_extreme_movement_duration":
                MIN_EXTREME_MOVEMENT_DURATION,

            "smoothing_window_s":
                SMOOTHING_WINDOW_S,

            "merge_gap_s":
                MERGE_GAP_S,

            "tilt_enter_deg":
                TILT_ENTER_DEG,

            "tilt_exit_deg":
                TILT_EXIT_DEG,

            "min_tilt_event_s":
                MIN_TILT_EVENT_S,

            "tracking_gap_warning_s":
                TRACKING_GAP_WARNING_S
        }
    }

    return result


# ============================================================
# COMMAND LINE
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description=(
            "Analyze head movement from "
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
        "--width",
        type=int,
        default=DEFAULT_FRAME_WIDTH,
        help="Video frame width"
    )

    parser.add_argument(
        "--height",
        type=int,
        default=DEFAULT_FRAME_HEIGHT,
        help="Video frame height"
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

    if args.width <= 0 or args.height <= 0:

        raise ValueError(
            "Frame width and height must be greater than zero."
        )

    frames = load_landmarks(
        input_path
    )

    print(
        f"Total frames found: "
        f"{len(frames)}"
    )

    result = analyze_head_movement(
        frames,
        args.fps,
        args.width,
        args.height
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
            indent=2
        )

    summary = result[
        "overall_summary"
    ]

    print()
    print(
        "Head Movement Analysis Complete"
    )
    print(
        "--------------------------------"
    )

    print(
        f"Valid head frames: "
        f"{summary['valid_head_frames']} "
        f"({summary['valid_head_percentage']:.1f}%)"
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
        f"Head movement events: "
        f"{summary['movement_event_count']}"
    )

    print(
        f"Head movement episodes: "
        f"{summary['movement_episode_count']}"
    )

    print(
        f"Movement events/minute: "
        f"{summary['movement_events_per_minute']:.2f}"
    )

    print(
        f"Head tilt events: "
        f"{summary['head_tilt_event_count']}"
    )

    print(
        f"Tracking gaps > "
        f"{TRACKING_GAP_WARNING_S:.1f}s: "
        f"{summary['tracking_gap_count']}"
    )

    print(
        f"Mean tilt: "
        f"{summary['mean_tilt_deg']:.2f} degrees"
    )

    print(
        f"Peak tilt: "
        f"{summary['peak_tilt_deg']:.2f} degrees"
    )

    # --------------------------------------------------------
    # Print important event timestamps
    # --------------------------------------------------------

    if result["movement_events"]:

        print()
        print(
            "Sample Movement Periods:"
        )

        for event in result[
            "movement_events"
        ][:10]:

            print(
                f"  - "
                f"{event['event_id']}: "
                f"{event['start_timestamp']} -> "
                f"{event['end_timestamp']} "
                f"({event['duration_s']:.2f}s) "
                f"peak={event['peak_value']:.3f}"
            )

    if result["head_tilt_events"]:

        print()
        print(
            "Sample Tilt Periods:"
        )

        for event in result[
            "head_tilt_events"
        ][:10]:

            print(
                f"  - "
                f"{event['event_id']}: "
                f"{event['start_timestamp']} -> "
                f"{event['end_timestamp']} "
                f"({event['duration_s']:.2f}s) "
                f"peak={event['peak_value']:.2f}°"
            )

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
                f"{finding['description']}"
            )

    print()

    print(
        f"Output saved to: "
        f"{output_path}"
    )


if __name__ == "__main__":
    main()