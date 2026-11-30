#!/usr/bin/env python3
"""
posture_analyzer.py - Commio Personal Presentation Analyzer: posture module.

Input : landmarks.json produced by MediaPipe Pose Landmarker (Full).
Method: geometry on landmarks 0, 7, 8, 11, 12, 23, 24 + temporal analysis
        only. No additional ML model, no arbitrary "posture score".

IMPORTANT:
    This version supports both full-body and upper-body presentation videos.

    Full-body mode:
        shoulders + hips available
        -> full torso lean

    Upper-body fallback:
        shoulders available, hips unavailable
        -> upper-body inclination using head + shoulder centre
        -> shoulder alignment
        -> head alignment

Pipeline
    load_pose_frames
        -> FrameMeasurer
        -> TemporalSmoother
        -> segmentation
           (hysteresis + duration rules)
        -> statistics
        -> summary
        -> JSON

Usage
    python posture_analyzer.py landmarks.json -o posture_analysis.json
    python posture_analyzer.py landmarks.json --width 1280 --height 720
    python posture_analyzer.py landmarks.json --mirrored
    python posture_analyzer.py landmarks.json --min-sustained-s 5
"""

from __future__ import annotations

import argparse
import json
import math
import warnings
from abc import ABC, abstractmethod
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view


# --------------------------------------------------------------------------- #
# MediaPipe landmark ids
# --------------------------------------------------------------------------- #

NOSE = 0
LEFT_EAR, RIGHT_EAR = 7, 8
LEFT_SHOULDER, RIGHT_SHOULDER = 11, 12
LEFT_HIP, RIGHT_HIP = 23, 24

# For posture analysis, shoulders are the minimum required landmarks.
REQUIRED_UPPER_BODY = (
    LEFT_SHOULDER,
    RIGHT_SHOULDER,
)

REQUIRED_FULL_BODY = (
    LEFT_SHOULDER,
    RIGHT_SHOULDER,
    LEFT_HIP,
    RIGHT_HIP,
)

STABLE_STATES = {
    "generally_centered",
    "leaning_left",
    "leaning_right",
}


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #

@dataclass
class PostureConfig:
    # Video geometry
    # Only the aspect ratio matters for angle calculations.
    # None -> read from JSON.
    frame_width: Optional[int] = None
    frame_height: Optional[int] = None
    # Classify lean relative to the presenter's own median (neutral) position.
    use_baseline: bool = True

    # True if the source video is mirrored/selfie-view.
    mirrored: bool = False

    # --------------------------------------------------------------------- #
    # Frame reliability
    # --------------------------------------------------------------------- #

    # Minimum visibility required for the landmarks being used.
    min_visibility: float = 0.5

    # Shoulder width relative to frame height.
    min_shoulder_width: float = 0.04

    # Minimum torso length when hips are available.
    min_torso_length: float = 0.08

    # Maximum believable full-body lean.
    max_plausible_lean_deg: float = 60.0

    # Maximum tracking gap before temporal continuity is broken.
    max_gap_s: float = 1.0

    # --------------------------------------------------------------------- #
    # Smoothing
    # --------------------------------------------------------------------- #

    median_window_s: float = 0.4
    mean_window_s: float = 0.6

    # --------------------------------------------------------------------- #
    # Hysteresis
    # --------------------------------------------------------------------- #

    lean_enter_deg: float = 5.0
    lean_exit_deg: float = 3.0

    uneven_enter_deg: float = 4.0
    uneven_exit_deg: float = 2.5

    # --------------------------------------------------------------------- #
    # Temporal rules
    # --------------------------------------------------------------------- #

    min_sustained_s: float = 5.0

    merge_gap_s: float = 1.0

    min_transient_event_s: float = 0.5

    # Unitless nose-to-ear-span pitch proxy; 0.1524 is the midpoint of
    # the measured test5 head-down and head-up segment medians.
    head_down_pitch_enter: float = 0.1524
    head_down_pitch_exit: float = 0.1524
    forward_lean_enter_shoulder_widths: float = 0.10
    forward_lean_exit_shoulder_widths: float = 0.06
    min_head_posture_event_s: float = 3.0

    min_tracking_gap_event_s: float = 2.0

    # --------------------------------------------------------------------- #
    # Summary rules
    # --------------------------------------------------------------------- #

    min_valid_time_s: float = 10.0

    significant_lean_pct: float = 10.0

    finding_min_pct: float = 5.0

    camera_bias_warning_deg: float = 3.0


# --------------------------------------------------------------------------- #
# Data containers
# --------------------------------------------------------------------------- #

@dataclass
class PoseFrame:
    frame_index: int
    timestamp_s: float
    landmarks: Optional[np.ndarray]


@dataclass
class VideoMeta:
    fps: Optional[float] = None
    width: Optional[int] = None
    height: Optional[int] = None
    source: str = ""


# --------------------------------------------------------------------------- #
# JSON loader
# --------------------------------------------------------------------------- #

_FRAME_KEYS = (
    "frames",
    "results",
    "data",
    "pose_frames",
)

_INDEX_KEYS = (
    "frame_index",
    "frame",
    "frame_number",
    "frame_idx",
    "index",
)

_TIME_S_KEYS = (
    "timestamp_s",
    "timestamp_sec",
    "timestamp",
    "time_s",
    "time",
)

_TIME_MS_KEYS = (
    "timestamp_ms",
    "time_ms",
)

_LM_KEYS = (
    "pose_landmarks",
    "landmarks",
    "pose",
    "keypoints",
)


def _first(d: dict, keys) -> Any:
    for k in keys:
        if d.get(k) is not None:
            return d[k]
    return None


def _num(v, default=np.nan) -> float:
    return float(v) if v is not None else default


def _to_array(lms) -> Optional[np.ndarray]:
    """
    Convert the landmark JSON representation into:

        (33, 4)

    columns:
        x, y, z, visibility
    """

    if isinstance(lms, dict):
        lms = _first(lms, _LM_KEYS)

    if not lms:
        return None

    # Multi-pose output:
    # list of poses -> use the first pose.
    if (
        isinstance(lms[0], (list, tuple))
        and len(lms[0]) >= 33
    ):
        lms = lms[0]

    if len(lms) < 33:
        return None

    arr = np.full((max(33, len(lms)), 4), np.nan)

    for pos, lm in enumerate(lms):

        # Prefer explicit landmark ID.
        if isinstance(lm, dict) and lm.get("id") is not None:
            i = int(lm["id"])
        else:
            i = pos

        if i < 0 or i >= len(arr):
            continue

        if isinstance(lm, dict):

            vis = (
                lm["visibility"]
                if "visibility" in lm
                else lm.get("presence", 1.0)
            )

            arr[i] = (
                _num(lm.get("x")),
                _num(lm.get("y")),
                _num(lm.get("z"), 0.0),
                _num(vis),
            )

        else:

            arr[i] = (
                _num(lm[0]),
                _num(lm[1]),
                _num(lm[2], 0.0) if len(lm) > 2 else 0.0,
                _num(lm[3], 1.0) if len(lm) > 3 else 1.0,
            )

    return arr


def load_pose_frames(
    path: str | Path,
    fps: Optional[float] = None,
) -> tuple[list[PoseFrame], VideoMeta]:

    raw = json.loads(
        Path(path).read_text(encoding="utf-8")
    )

    info: dict = {}

    if isinstance(raw, dict):

        key = next(
            (
                k
                for k in _FRAME_KEYS
                if isinstance(raw.get(k), list)
            ),
            None,
        )

        if key is None:
            raise ValueError(
                f"No frame list found; expected one of {_FRAME_KEYS}"
            )

        frames_raw = raw[key]

        info = {
            **raw,
            **(
                raw["video"]
                if isinstance(raw.get("video"), dict)
                else {}
            ),
        }

    elif isinstance(raw, list):

        frames_raw = raw

    else:

        raise ValueError(
            "Unsupported landmarks.json structure"
        )

    meta = VideoMeta(
        fps=fps or info.get("fps"),
        width=info.get("width") or info.get("frame_width"),
        height=info.get("height") or info.get("frame_height"),
        source=str(path),
    )

    frames: list[PoseFrame] = []

    for pos, fr in enumerate(frames_raw):

        if isinstance(fr, dict):

            idx = _first(fr, _INDEX_KEYS)

            idx = (
                int(idx)
                if idx is not None
                else pos
            )

            t = _first(fr, _TIME_S_KEYS)

            if t is None:

                ms = _first(fr, _TIME_MS_KEYS)

                t = (
                    ms / 1000.0
                    if ms is not None
                    else None
                )

            lm = _first(fr, _LM_KEYS)

        else:

            idx = pos
            t = None
            lm = fr

        if t is None:

            if not meta.fps:
                raise ValueError(
                    "Frames have no timestamps and no fps was provided (--fps)."
                )

            t = idx / meta.fps

        frames.append(
            PoseFrame(
                idx,
                float(t),
                _to_array(lm),
            )
        )

    return frames, meta


# --------------------------------------------------------------------------- #
# Step 1: Per-frame geometry
# --------------------------------------------------------------------------- #

class FrameMeasurer:
    """
    Calculates posture geometry for a single frame.

    Two analysis modes are supported:

    1. full_body
       shoulders + hips are visible.
       Full torso lean is calculated.

    2. upper_body
       shoulders are visible but hips are not reliable.
       Upper-body inclination is calculated using the head and
       shoulder centre.

    No artificial hip coordinates are accepted.
    """

    def __init__(
        self,
        cfg: PostureConfig,
        width: int,
        height: int,
    ):
        self.cfg = cfg
        self.scale = np.array(
            [width, height],
            float,
        )
        self.H = float(height)

    # --------------------------------------------------------------------- #
    # Landmark helper
    # --------------------------------------------------------------------- #

    def _visible(
        self,
        lm: np.ndarray,
        indices,
    ) -> bool:

        pts = lm[list(indices)]

        if not np.all(
            np.isfinite(pts[:, :2])
        ):
            return False

        if not np.all(
            pts[:, 3] >= self.cfg.min_visibility
        ):
            return False

        return True

    # --------------------------------------------------------------------- #
    # Main measurement
    # --------------------------------------------------------------------- #

    def measure(
        self,
        lm: Optional[np.ndarray],
    ) -> tuple[Optional[dict], Optional[str]]:

        c = self.cfg

        if lm is None:
            return None, "no_pose_detected"

        # --------------------------------------------------------------- #
        # 1. Shoulders are the minimum requirement.
        # --------------------------------------------------------------- #

        if not self._visible(
            lm,
            REQUIRED_UPPER_BODY,
        ):
            return None, "low_shoulder_visibility"

        ls = (
            lm[LEFT_SHOULDER, :2]
            * self.scale
        )

        rs = (
            lm[RIGHT_SHOULDER, :2]
            * self.scale
        )

        sh_vec = ls - rs

        sh_c = (
            ls + rs
        ) / 2.0

        shoulder_width = np.hypot(
            *sh_vec
        )

        if (
            shoulder_width
            < c.min_shoulder_width * self.H
        ):
            return (
                None,
                "body_too_narrow_or_turned",
            )

        # --------------------------------------------------------------- #
        # 2. Shoulder tilt.
        # --------------------------------------------------------------- #

        shoulder_tilt = math.degrees(
            math.atan2(
                sh_vec[1],
                abs(sh_vec[0]),
            )
        )

        # Landmark 11 / 12 orientation.
        s = (
            1.0
            if sh_vec[0] >= 0
            else -1.0
        )

        # --------------------------------------------------------------- #
        # 3. Check whether hips are reliable.
        # --------------------------------------------------------------- #

        hips_visible = self._visible(
            lm,
            (
                LEFT_HIP,
                RIGHT_HIP,
            ),
        )

        # --------------------------------------------------------------- #
        # 4. Base output.
        # --------------------------------------------------------------- #

        out = {
            "analysis_mode": None,

            "shoulder_tilt_deg": shoulder_tilt,
            "hip_tilt_deg": None,

            "lateral_lean_deg": None,
            "upper_body_lean_deg": None,

            "shoulder_center_x": float(
                (
                    lm[LEFT_SHOULDER, 0]
                    + lm[RIGHT_SHOULDER, 0]
                ) / 2
            ),

            "shoulder_center_y": float(
                (
                    lm[LEFT_SHOULDER, 1]
                    + lm[RIGHT_SHOULDER, 1]
                ) / 2
            ),

            "nose_shoulder_drop": None,
            "nose_shoulder_depth": None,
            "head_down_pitch_proxy": None,

            "hip_center_x": None,
            "hip_center_y": None,

            "head_offset_deg": None,
            "head_vs_torso_deg": None,

            "_facing": s,
        }

        nose = lm[NOSE]
        if (
            np.all(np.isfinite(nose[:2]))
            and nose[3] >= c.min_visibility
        ):
            out["nose_shoulder_drop"] = float(
                (
                    nose[1]
                    - (
                        lm[LEFT_SHOULDER, 1]
                        + lm[RIGHT_SHOULDER, 1]
                    ) / 2
                )
                * self.H
                / shoulder_width
            )
            ears = lm[[LEFT_EAR, RIGHT_EAR]]
            if (
                np.all(np.isfinite(ears[:, :2]))
                and np.all(ears[:, 3] >= c.min_visibility)
            ):
                ear_points = ears[:, :2] * self.scale
                ear_span = float(
                    np.linalg.norm(ear_points[0] - ear_points[1])
                )
                if ear_span > 0.25 * shoulder_width:
                    ear_mid_y = float(ear_points[:, 1].mean())
                    nose_y = float(nose[1] * self.H)
                    out["head_down_pitch_proxy"] = (
                        nose_y - ear_mid_y
                    ) / ear_span

        if (
            np.isfinite(nose[2])
            and np.all(
                np.isfinite(
                    lm[
                        [
                            LEFT_SHOULDER,
                            RIGHT_SHOULDER,
                        ],
                        2,
                    ]
                )
            )
            and nose[3] >= c.min_visibility
        ):
            out["nose_shoulder_depth"] = float(
                (
                    nose[2]
                    - (
                        lm[LEFT_SHOULDER, 2]
                        + lm[RIGHT_SHOULDER, 2]
                    ) / 2
                )
                * self.scale[0]
                / shoulder_width
            )

        # --------------------------------------------------------------- #
        # 5. Full-body mode.
        # --------------------------------------------------------------- #

        if hips_visible:

            lh = (
                lm[LEFT_HIP, :2]
                * self.scale
            )

            rh = (
                lm[RIGHT_HIP, :2]
                * self.scale
            )

            hp_vec = lh - rh

            hp_c = (
                lh + rh
            ) / 2.0

            torso = sh_c - hp_c

            hip_width = np.hypot(
                *hp_vec
            )

            if (
                hip_width
                < 0.5
                * c.min_shoulder_width
                * self.H
            ):
                # Hips exist but are too unreliable geometrically.
                hips_visible = False

            elif torso[1] >= 0:

                # Hips are not behaving as expected.
                hips_visible = False

            elif (
                np.hypot(*torso)
                < c.min_torso_length * self.H
            ):

                hips_visible = False

            else:

                lean = math.degrees(
                    math.atan2(
                        torso[0] * s,
                        -torso[1],
                    )
                )

                if (
                    abs(lean)
                    > c.max_plausible_lean_deg
                ):
                    hips_visible = False

                else:

                    hip_tilt = math.degrees(
                        math.atan2(
                            hp_vec[1],
                            abs(hp_vec[0]),
                        )
                    )

                    out["analysis_mode"] = (
                        "full_body"
                    )

                    out["hip_tilt_deg"] = hip_tilt

                    out["lateral_lean_deg"] = lean

                    out["hip_center_x"] = float(
                        (
                            lm[LEFT_HIP, 0]
                            + lm[RIGHT_HIP, 0]
                        ) / 2
                    )

                    out["hip_center_y"] = float(
                        (
                            lm[LEFT_HIP, 1]
                            + lm[RIGHT_HIP, 1]
                        ) / 2
                    )

        # --------------------------------------------------------------- #
        # 6. Upper-body fallback.
        # --------------------------------------------------------------- #

        if not hips_visible:

            # We need the ears to estimate upper-body inclination.
            ears_visible = self._visible(
                lm,
                (
                    LEFT_EAR,
                    RIGHT_EAR,
                ),
            )

            if ears_visible:

                ears = lm[
                    [
                        LEFT_EAR,
                        RIGHT_EAR,
                    ]
                ]

                head_c = (
                    ears[:, :2].mean(axis=0)
                    * self.scale
                )

                shoulders_to_head = head_c - sh_c

                # Head should normally be above the shoulders (smaller y).
                if shoulders_to_head[1] < 0:

                    upper_lean = math.degrees(
                        math.atan2(
                            shoulders_to_head[0] * s,
                            -shoulders_to_head[1],
                        )
                    )
                    
                    if (
                        abs(upper_lean)
                        <= c.max_plausible_lean_deg
                    ):

                        out["analysis_mode"] = (
                            "upper_body"
                        )

                        out["upper_body_lean_deg"] = (
                            upper_lean
                        )

                        # In upper-body mode, we use the
                        # upper-body inclination as the lean
                        # channel for temporal analysis.
                        out["lateral_lean_deg"] = (
                            upper_lean
                        )

            # If hips are unavailable AND ears are unavailable,
            # shoulders are still valid. We can analyze shoulder
            # alignment but cannot honestly estimate lean.
            if out["analysis_mode"] is None:

                out["analysis_mode"] = (
                    "shoulders_only"
                )

        # --------------------------------------------------------------- #
        # 7. Head measurements.
        # --------------------------------------------------------------- #

        ears = lm[
            [
                LEFT_EAR,
                RIGHT_EAR,
            ]
        ]

        if (
            np.all(
                np.isfinite(
                    ears[:, :2]
                )
            )
            and np.all(
                ears[:, 3]
                >= c.min_visibility
            )
        ):

            head = (
                ears[:, :2].mean(axis=0)
                * self.scale
                - sh_c
            )

            # Head above shoulders.
            if head[1] < 0:

                off = math.degrees(
                    math.atan2(
                        head[0] * s,
                        -head[1],
                    )
                )

                out["head_offset_deg"] = off

                if out["analysis_mode"] == "full_body":

                    out["head_vs_torso_deg"] = (
                        off
                        - out["lateral_lean_deg"]
                    )

        return out, None


# --------------------------------------------------------------------------- #
# Temporal smoothing
# --------------------------------------------------------------------------- #

def _odd(n: float) -> int:

    n = int(
        max(
            1,
            round(n),
        )
    )

    return (
        n
        if n % 2
        else n + 1
    )


def _rolling(
    x: np.ndarray,
    win: int,
    fn,
) -> np.ndarray:

    n = len(x)

    if n == 0:
        return x.copy()

    win = min(
        win,
        n if n % 2 else n - 1,
    )

    if win <= 1:
        return x.copy()

    pad = win // 2

    xp = np.pad(
        x,
        pad,
        mode="edge",
    )

    with warnings.catch_warnings():

        warnings.simplefilter(
            "ignore",
            RuntimeWarning,
        )

        return fn(
            sliding_window_view(
                xp,
                win,
            ),
            axis=1,
        )


class TemporalSmoother:

    def __init__(
        self,
        cfg: PostureConfig,
        period_s: float,
    ):

        self.mw = _odd(
            cfg.median_window_s
            / period_s
        )

        self.aw = _odd(
            cfg.mean_window_s
            / period_s
        )

    def smooth(
        self,
        channels: dict[str, np.ndarray],
        seg: np.ndarray,
    ) -> dict[str, np.ndarray]:

        out = {
            k: np.full_like(
                v,
                np.nan,
            )
            for k, v in channels.items()
        }

        for sid in np.unique(seg):

            m = seg == sid

            for k, v in channels.items():

                out[k][m] = _rolling(
                    _rolling(
                        v[m],
                        self.mw,
                        np.nanmedian,
                    ),
                    self.aw,
                    np.nanmean,
                )

        return out


# --------------------------------------------------------------------------- #
# Sustained vs transient segmentation
# --------------------------------------------------------------------------- #

@dataclass
class Run:

    state: int
    i0: int
    i1: int
    elapsed_s: float
    sustained: bool


def hysteresis(
    values: np.ndarray,
    enter: float,
    exit_: float,
    seg: np.ndarray,
) -> np.ndarray:

    out = np.zeros(
        len(values),
        dtype=int,
    )

    state = 0

    for i, v in enumerate(values):

        if (
            i > 0
            and seg[i] != seg[i - 1]
        ):
            state = 0

        # NaN means there is no reliable
        # lean measurement for this frame.
        if not np.isfinite(v):

            state = 0
            out[i] = 0
            continue

        if state == 1 and v < exit_:
            state = 0

        elif state == -1 and v > -exit_:
            state = 0

        if state == 0:

            if v >= enter:
                state = 1

            elif v <= -enter:
                state = -1

        out[i] = state

    return out


def _span(
    tv,
    dv,
    i0,
    i1,
) -> float:

    return float(
        tv[i1]
        + dv[i1]
        - tv[i0]
    )


def segment_signal(
    values,
    enter,
    exit_,
    seg,
    tv,
    dv,
    min_sustained_s: float,
    merge_gap_s: float,
) -> list[Run]:

    states = hysteresis(
        values,
        enter,
        exit_,
        seg,
    )

    runs: list[list[int]] = []

    start = 0

    for i in range(
        1,
        len(states) + 1,
    ):

        if (
            i == len(states)
            or states[i] != states[start]
            or seg[i] != seg[start]
        ):

            runs.append(
                [
                    int(states[start]),
                    start,
                    i - 1,
                    int(seg[start]),
                ]
            )

            start = i

    k = 1

    while k < len(runs) - 1:

        prev = runs[k - 1]
        cur = runs[k]
        nxt = runs[k + 1]

        if (
            cur[0] == 0
            and prev[0] != 0
            and prev[0] == nxt[0]
            and prev[3] == cur[3] == nxt[3]
            and _span(
                tv,
                dv,
                cur[1],
                cur[2],
            ) <= merge_gap_s
        ):

            runs[
                k - 1:k + 2
            ] = [
                [
                    prev[0],
                    prev[1],
                    nxt[2],
                    prev[3],
                ]
            ]

        else:

            k += 1

    result = []

    for st, i0, i1, _ in runs:

        el = _span(
            tv,
            dv,
            i0,
            i1,
        )

        result.append(
            Run(
                st,
                i0,
                i1,
                el,
                st != 0
                and el >= min_sustained_s,
            )
        )

    return result


# --------------------------------------------------------------------------- #
# Module interface
# --------------------------------------------------------------------------- #

class BodyLanguageModule(ABC):

    name: str

    @abstractmethod
    def analyze(
        self,
        frames: list[PoseFrame],
        meta: Optional[VideoMeta] = None,
    ) -> dict:
        ...


def _r(
    x,
    nd: int = 3,
):

    if x is None:
        return None

    x = float(x)

    return (
        round(x, nd)
        if math.isfinite(x)
        else None
    )


def _format_timestamp(seconds: float) -> str:
    """Convert seconds into a presentation-friendly timestamp."""

    if seconds is None:
        return "unknown"

    seconds = max(0.0, float(seconds))
    minutes = int(seconds // 60)
    remaining = seconds - (minutes * 60)
    return f"{minutes:02d}:{remaining:05.2f}"


# --------------------------------------------------------------------------- #
# Posture analyzer
# --------------------------------------------------------------------------- #

class PostureAnalyzer(
    BodyLanguageModule
):

    name = "posture"

    SCHEMA_VERSION = "2.0"

    CHANNELS = [
        "shoulder_tilt_deg",
        "hip_tilt_deg",
        "lateral_lean_deg",
        "upper_body_lean_deg",
        "head_offset_deg",
        "head_vs_torso_deg",
        "shoulder_center_x",
        "shoulder_center_y",
        "nose_shoulder_drop",
        "nose_shoulder_depth",
        "head_down_pitch_proxy",
        "hip_center_x",
        "hip_center_y",
    ]

    RECORD_KEYS = CHANNELS + [
        "torso_angle_deg",
        "lean_relative_deg",
        "nose_drop_from_baseline",
        "forward_lean_from_baseline",
    ]

    def __init__(
        self,
        config: Optional[PostureConfig] = None,
        *,
        landmarks_file: str | Path | None = None,
        fps: Optional[float] = None,
    ):

        self.cfg = (
            config
            or PostureConfig()
        )
        self.landmarks_file = (
            Path(landmarks_file)
            if landmarks_file is not None
            else None
        )
        self.fps = fps

    # --------------------------------------------------------------------- #
    # Public API
    # --------------------------------------------------------------------- #

    def generate_summary(
        self,
        results: dict,
    ) -> dict:
        """Return a compact summary compatible with the legacy API."""

        stats = results.get(
            "temporal_statistics",
        ) or {}

        dist = stats.get(
            "posture_time_distribution_pct",
            {},
        )
        quality = results.get(
            "overall_summary",
            {}).get(
            "data_quality",
            {},
        )

        valid_frames = int(
            quality.get(
                "valid_frames",
                len(
                    results.get(
                        "frame_measurements",
                        [],
                    )
                ),
            )
        )

        total_frames = int(
            quality.get(
                "total_frames",
                max(
                    valid_frames,
                    len(
                        results.get(
                            "frame_measurements",
                            [],
                        )
                    ),
                ),
            )
        )

        shoulder_level_pct = (
            100.0
            - float(
                stats.get(
                    "uneven_shoulders_pct",
                    0.0,
                )
            )
        )

        summary = {
            "frames_analyzed": valid_frames,
            "upright_percentage": float(
                dist.get(
                    "generally_centered",
                    0.0,
                )
            ),
            "leaning_left_percentage": float(
                dist.get(
                    "sustained_left_lean",
                    0.0,
                )
            ),
            "leaning_right_percentage": float(
                dist.get(
                    "sustained_right_lean",
                    0.0,
                )
            ),
            "shoulders_level_percentage": max(
                0.0,
                min(
                    100.0,
                    shoulder_level_pct,
                ),
            ),
            "total_frames": total_frames,
            "valid_frames": valid_frames,
            "posture_pattern": (
                results.get(
                    "overall_summary",
                    {},
                ).get(
                    "posture_pattern",
                    "unknown",
                )
            ),
        }

        return summary

    def analyze_file(
        self,
        path: str | Path,
        fps: Optional[float] = None,
    ) -> dict:

        frames, meta = load_pose_frames(
            path,
            fps,
        )

        return self.analyze(
            frames,
            meta,
        )

    def analyze(
        self,
        frames: Optional[list[PoseFrame]] = None,
        meta: Optional[VideoMeta] = None,
        path: str | Path | None = None,
    ) -> dict:

        if frames is None:
            file_path = path or self.landmarks_file
            if file_path is None:
                raise ValueError(
                    "No frames or landmarks file supplied for analysis."
                )
            frames, meta = load_pose_frames(
                file_path,
                self.fps,
            )

        cfg = self.cfg

        meta = (
            meta
            or VideoMeta()
        )

        warns: list[str] = []

        if not frames:
            raise ValueError(
                "No frames to analyze."
            )

        n = len(frames)

        # --------------------------------------------------------------- #
        # Frame dimensions.
        # --------------------------------------------------------------- #

        width = (
            cfg.frame_width
            or meta.width
        )

        height = (
            cfg.frame_height
            or meta.height
        )

        if not (
            width
            and height
        ):

            width, height = (
                1920,
                1080,
            )

            warns.append(
                "Frame size unknown; assumed 16:9. "
                "Pass --width/--height for exact angles."
            )

        # --------------------------------------------------------------- #
        # Time information.
        # --------------------------------------------------------------- #

        t = np.array(
            [
                f.timestamp_s
                for f in frames
            ],
            float,
        )

        period = self._frame_period(
            t,
            meta.fps,
        )

        dur = np.minimum(
            np.diff(
                t,
                append=t[-1] + period,
            ),
            2 * period,
        )

        dur = np.where(
            dur > 0,
            dur,
            period,
        )

        # --------------------------------------------------------------- #
        # 1. Per-frame measurement.
        # --------------------------------------------------------------- #

        measurer = FrameMeasurer(
            cfg,
            width,
            height,
        )

        measures = []
        reasons = []

        for f in frames:

            m, why = measurer.measure(
                f.landmarks
            )

            measures.append(m)
            reasons.append(why)

        # Any valid upper-body measurement counts as
        # a valid posture frame.
        vpos = np.array(
            [
                i
                for i, m
                in enumerate(measures)
                if m is not None
            ],
            int,
        )

        # --------------------------------------------------------------- #
        # 2. Tracking gaps.
        # --------------------------------------------------------------- #

        events: list[dict] = []

        longest_gap = 0.0

        i = 0

        while i < n:

            if measures[i] is None:

                j = i

                while (
                    j + 1 < n
                    and measures[j + 1] is None
                ):
                    j += 1

                el = float(
                    t[j]
                    + dur[j]
                    - t[i]
                )

                longest_gap = max(
                    longest_gap,
                    el,
                )

                if (
                    el
                    >= cfg.min_tracking_gap_event_s
                ):

                    why = (
                        Counter(
                            reasons[
                                i:j + 1
                            ]
                        )
                        .most_common(1)[0][0]
                    )

                    events.append(
                        self._event(
                            "tracking_gap",
                            False,
                            None,
                            frames[i].frame_index,
                            frames[j].frame_index,
                            t[i],
                            t[j],
                            el,
                            None,
                            None,
                            (
                                f"Pose tracking unreliable for "
                                f"{el:.1f}s "
                                f"(mostly '{why}'); "
                                f"excluded from posture analysis."
                            ),
                        )
                    )

                i = j + 1

            else:

                i += 1

        # --------------------------------------------------------------- #
        # Quality.
        # --------------------------------------------------------------- #

        valid_time = (
            float(
                dur[vpos].sum()
            )
            if len(vpos)
            else 0.0
        )

        quality = self._quality(
            n,
            len(vpos),
            float(dur.sum()),
            valid_time,
            reasons,
            longest_gap,
        )

        if (
            quality["reliability"]
            == "low"
        ):

            warns.append(
                "Low tracking reliability: "
                "results may not represent the whole presentation."
            )

        # --------------------------------------------------------------- #
        # Insufficient data.
        # --------------------------------------------------------------- #

        if len(vpos) < 2:

            return self._insufficient(
                frames,
                reasons,
                meta,
                quality,
                events,
                warns,
            )

        # --------------------------------------------------------------- #
        # 3. Temporal smoothing.
        # --------------------------------------------------------------- #

        tv = t[vpos]

        dv = dur[vpos]

        nv = len(vpos)

        fidx = np.array(
            [
                frames[p].frame_index
                for p in vpos
            ]
        )

        # Break temporal continuity when tracking
        # is lost for too long.
        seg = np.concatenate(
            [
                [0],
                np.cumsum(
                    np.diff(tv)
                    > cfg.max_gap_s
                ),
            ]
        ).astype(int)

        raw = {}

        for c in self.CHANNELS:

            raw[c] = np.array(
                [
                    (
                        np.nan
                        if measures[p][c] is None
                        else measures[p][c]
                    )
                    for p in vpos
                ],
                float,
            )

        sm = TemporalSmoother(
            cfg,
            period,
        ).smooth(
            raw,
            seg,
        )

        nose_drop = sm["nose_shoulder_drop"].copy()
        finite_nose_drop = np.isfinite(nose_drop)
        nose_drop_baseline = (
            float(np.median(nose_drop[finite_nose_drop]))
            if finite_nose_drop.any()
            else 0.0
        )
        nose_drop_from_baseline = (
            nose_drop - nose_drop_baseline
        )
        raw["nose_drop_from_baseline"] = (
            raw["nose_shoulder_drop"] - nose_drop_baseline
        )
        sm["nose_drop_from_baseline"] = nose_drop_from_baseline

        nose_depth = sm["nose_shoulder_depth"].copy()
        finite_nose_depth = np.isfinite(nose_depth)
        nose_depth_baseline = (
            float(np.median(nose_depth[finite_nose_depth]))
            if finite_nose_depth.any()
            else 0.0
        )
        forward_lean_from_baseline = (
            nose_depth_baseline - nose_depth
        )
        raw["forward_lean_from_baseline"] = (
            nose_depth_baseline - raw["nose_shoulder_depth"]
        )
        sm["forward_lean_from_baseline"] = (
            forward_lean_from_baseline
        )

        # --------------------------------------------------------------- #
        # Torso angle:
        #
        # Full body:
        #     absolute full torso lean.
        #
        # Upper body:
        #     absolute upper-body inclination.
        # --------------------------------------------------------------- #

        raw["torso_angle_deg"] = np.abs(
            raw["lateral_lean_deg"]
        )

        sm["torso_angle_deg"] = np.abs(
            sm["lateral_lean_deg"]
        )

        # --------------------------------------------------------------- #
        # Analysis mode statistics.
        # --------------------------------------------------------------- #

        modes = Counter(
            measures[p]["analysis_mode"]
            for p in vpos
        )

        mode_pct = {
            mode: _r(
                100.0
                * count
                / nv,
                2,
            )
            for mode, count
            in modes.items()
        }

        if (
            mode_pct.get(
                "upper_body",
                0,
            )
            > 0
        ):

            warns.append(
                "Some or all frames used upper-body fallback because "
                "the hips were not reliably visible. "
                "Full torso lean cannot be measured during those frames."
            )

        if (
            mode_pct.get(
                "shoulders_only",
                0,
            )
            > 0
        ):

            warns.append(
                "Some frames had reliable shoulders but insufficient "
                "head/hip information for lean estimation. "
                "Shoulder alignment was still analyzed."
            )

        # --------------------------------------------------------------- #
        # Camera/facing warnings.
        # --------------------------------------------------------------- #

        facing = np.array(
            [
                measures[p]["_facing"]
                for p in vpos
            ]
        )

        if np.median(facing) < 0:

            warns.append(
                "Landmark 11 is usually left of landmark 12 in the image; "
                "the presenter may be facing away from the camera, "
                "so left/right labels may be inverted."
            )

        for ch in (
            "lateral_lean_deg",
            "shoulder_tilt_deg",
        ):

            finite = np.isfinite(
                sm[ch]
            )

            if not finite.any():
                continue

            med = float(
                np.nanmedian(
                    sm[ch]
                )
            )

            if (
                abs(med)
                >= cfg.camera_bias_warning_deg
            ):

                warns.append(
                    f"Median {ch} over the whole recording is "
                    f"{med:+.1f} deg; this can indicate camera "
                    f"roll/offset rather than posture. "
                    f"Verify camera level."
                )

        # --------------------------------------------------------------- #
        # 4. Sustained/transient classification.
        # --------------------------------------------------------------- #

        lean_abs = sm["lateral_lean_deg"].copy()
        finite_lean = np.isfinite(lean_abs)
        baseline = (
            float(np.median(lean_abs[finite_lean]))
            if cfg.use_baseline and finite_lean.any()
            else 0.0
        )
        lean = lean_abs - baseline
        raw["lean_relative_deg"] = raw["lateral_lean_deg"] - baseline
        sm["lean_relative_deg"] = lean

        tilt = sm[
            "shoulder_tilt_deg"
        ]

        lean_runs = segment_signal(
            lean,
            cfg.lean_enter_deg,
            cfg.lean_exit_deg,
            seg,
            tv,
            dv,
            cfg.min_sustained_s,
            cfg.merge_gap_s,
        )

        tilt_runs = segment_signal(
            tilt,
            cfg.uneven_enter_deg,
            cfg.uneven_exit_deg,
            seg,
            tv,
            dv,
            cfg.min_sustained_s,
            cfg.merge_gap_s,
        )

        label = np.array(
            [
                "generally_centered"
            ] * nv,
            dtype=object,
        )

        uneven = np.zeros(
            nv,
            bool,
        )

        uneven_side: list[
            Optional[str]
        ] = [
            None
        ] * nv

        # --------------------------------------------------------------- #
        # Event helper.
        # --------------------------------------------------------------- #

        def add(
            etype,
            issue,
            run,
            vals,
            side,
            text,
        ):

            segment_vals = np.abs(
                vals[
                    run.i0:run.i1 + 1
                ]
            )

            finite = np.isfinite(
                segment_vals
            )

            if not finite.any():
                return

            segment_vals = (
                segment_vals[finite]
            )

            events.append(
                self._event(
                    etype,
                    issue,
                    side,
                    int(
                        fidx[run.i0]
                    ),
                    int(
                        fidx[run.i1]
                    ),
                    tv[run.i0],
                    tv[run.i1],
                    run.elapsed_s,
                    float(
                        segment_vals.mean()
                    ),
                    float(
                        segment_vals.max()
                    ),
                    text,
                )
            )

        # --------------------------------------------------------------- #
        # Sustained ear-normalized downward pitch and forward lean.
        # --------------------------------------------------------------- #

        head_posture_channels = (
            (
                "head_down_pitch_proxy",
                cfg.head_down_pitch_enter,
                cfg.head_down_pitch_exit,
                "PROLONGED_LOOKING_DOWN",
                "Looking down",
            ),
            (
                "forward_lean_from_baseline",
                cfg.forward_lean_enter_shoulder_widths,
                cfg.forward_lean_exit_shoulder_widths,
                "FORWARD_POSTURE_SLOUCH",
                "Forward head and upper-body lean",
            ),
        )

        for channel, enter, exit_, event_type, label_text in (
            head_posture_channels
        ):
            values = sm[channel]
            runs = segment_signal(
                values,
                enter,
                exit_,
                seg,
                tv,
                dv,
                cfg.min_head_posture_event_s,
                cfg.merge_gap_s,
            )
            for run in runs:
                if (
                    run.state <= 0
                    or run.elapsed_s <= cfg.min_head_posture_event_s
                ):
                    continue
                segment_values = values[run.i0:run.i1 + 1]
                finite_values = segment_values[
                    np.isfinite(segment_values)
                ]
                if not finite_values.size:
                    continue
                mean_shift = float(np.mean(finite_values))
                peak_shift = float(np.max(finite_values))
                if event_type == "PROLONGED_LOOKING_DOWN":
                    description = (
                        f"{label_text} based on the ear-normalized head "
                        f"pitch proxy for {run.elapsed_s:.1f}s."
                    )
                else:
                    description = (
                        f"{label_text} relative to the shoulders for "
                        f"{run.elapsed_s:.1f}s."
                    )
                event = self._event(
                    event_type,
                    True,
                    None,
                    int(fidx[run.i0]),
                    int(fidx[run.i1]),
                    tv[run.i0],
                    tv[run.i1],
                    run.elapsed_s,
                    None,
                    None,
                    description,
                )
                if event_type == "PROLONGED_LOOKING_DOWN":
                    event["mean_pitch_proxy"] = _r(mean_shift, 4)
                    event["peak_pitch_proxy"] = _r(peak_shift, 4)
                else:
                    event["mean_shift_shoulder_widths"] = _r(
                        mean_shift,
                        3,
                    )
                    event["peak_shift_shoulder_widths"] = _r(
                        peak_shift,
                        3,
                    )
                events.append(event)

        # --------------------------------------------------------------- #
        # Lean events.
        # --------------------------------------------------------------- #

        for r in lean_runs:

            if r.state == 0:
                continue

            side = self._side(
                r.state
            )

            sl = slice(
                r.i0,
                r.i1 + 1,
            )

            vals = lean[sl]

            finite = np.isfinite(
                vals
            )

            if not finite.any():
                continue

            if r.sustained:

                label[sl] = (
                    f"leaning_{side}"
                )

                m = float(
                    np.abs(
                        vals[finite]
                    ).mean()
                )

                pk = float(
                    np.abs(
                        vals[finite]
                    ).max()
                )

                # Determine whether this run was
                # full-body or upper-body.
                run_modes = [
                    measures[
                        int(vpos[k])
                    ]["analysis_mode"]
                    for k
                    in range(
                        r.i0,
                        r.i1 + 1,
                    )
                ]

                if "full_body" in run_modes:

                    mode_text = (
                        "full-body torso"
                    )

                else:

                    mode_text = (
                        "upper-body"
                    )

                add(
                    f"sustained_lean_{side}",
                    True,
                    r,
                    lean,
                    side,
                    (
                        f"Sustained {mode_text} lean to the "
                        f"{side} for {r.elapsed_s:.1f}s "
                        f"(mean {m:.1f} deg, "
                        f"peak {pk:.1f} deg)."
                    ),
                )

            else:

                label[sl] = (
                    "transient_movement"
                )

                if (
                    r.elapsed_s
                    >= cfg.min_transient_event_s
                ):

                    pk = float(
                        np.abs(
                            vals[finite]
                        ).max()
                    )

                    add(
                        "transient_movement",
                        False,
                        r,
                        lean,
                        side,
                        (
                            f"Brief movement to the "
                            f"{side} "
                            f"({r.elapsed_s:.1f}s, "
                            f"peak {pk:.1f} deg); "
                            f"too short to count as a "
                            f"posture problem."
                        ),
                    )

        # --------------------------------------------------------------- #
        # Uneven shoulders.
        # --------------------------------------------------------------- #

        for r in tilt_runs:

            if (
                r.state == 0
                or not r.sustained
            ):
                continue

            side = self._side(
                r.state
            )

            sl = slice(
                r.i0,
                r.i1 + 1,
            )

            vals = tilt[sl]

            finite = np.isfinite(
                vals
            )

            if not finite.any():
                continue

            uneven[sl] = True

            for k in range(
                r.i0,
                r.i1 + 1,
            ):

                uneven_side[k] = side

            m = float(
                np.abs(
                    vals[finite]
                ).mean()
            )

            add(
                "sustained_uneven_shoulders",
                True,
                r,
                tilt,
                side,
                (
                    f"Noticeably uneven shoulders "
                    f"({side} shoulder lower) for "
                    f"{r.elapsed_s:.1f}s "
                    f"(mean tilt {m:.1f} deg)."
                ),
            )

        # --------------------------------------------------------------- #
        # Event IDs.
        # --------------------------------------------------------------- #

        events.sort(
            key=lambda e: (
                e["start_time_s"],
                e["type"],
            )
        )

        for k, e in enumerate(
            events,
            1,
        ):

            e["event_id"] = (
                f"E{k:03d}"
            )

        # --------------------------------------------------------------- #
        # 5. Statistics.
        # --------------------------------------------------------------- #

        total = float(
            dv.sum()
        )

        # Frames with a usable lean measurement.
        lean_valid = np.isfinite(
            sm["lateral_lean_deg"]
        )

        lean_total = float(
            dv[lean_valid].sum()
        )

        def pct(mask) -> float:

            return (
                100.0
                * float(
                    dv[mask].sum()
                )
                / total
                if total > 0
                else 0.0
            )

        def lean_pct(mask) -> float:
            return (
                100.0 * float(dv[mask].sum()) / lean_total
                if lean_total > 0
                else 0.0
            )
        
        # --------------------------------------------------------------- #
        # Posture distribution.
        #
        # Important:
        # Only frames with a valid lean measurement can
        # be classified as centered / leaning.
        # --------------------------------------------------------------- #

        centered_mask = (
            (label == "generally_centered")
            & lean_valid
        )

        left_mask = (
            (label == "leaning_left")
            & lean_valid
        )

        right_mask = (
            (label == "leaning_right")
            & lean_valid
        )

        transient_mask = (
            (label == "transient_movement")
            & lean_valid
        )

        dist = {

            "generally_centered": lean_pct(
                centered_mask
            ),

            "sustained_left_lean": lean_pct(
                left_mask
            ),

            "sustained_right_lean": lean_pct(
                right_mask
            ),

            "transient_movement": lean_pct(
                transient_mask
            ),
        }

        # --------------------------------------------------------------- #
        # Stable posture changes.
        # --------------------------------------------------------------- #

        stable = [
            str(label[k])
            for k in range(nv)
            if (
                label[k]
                in STABLE_STATES
                and lean_valid[k]
            )
        ]

        changes = sum(
            1
            for a, b
            in zip(
                stable,
                stable[1:],
            )
            if a != b
        )

        # --------------------------------------------------------------- #
        # Lean events.
        # --------------------------------------------------------------- #

        lean_events = [
            e
            for e in events
            if e["type"].startswith(
                "sustained_lean_"
            )
        ]

        longest = max(
            lean_events,
            key=lambda e: e["duration_s"],
            default=None,
        )

        tor = sm[
            "torso_angle_deg"
        ]

        tor_valid = np.isfinite(
            tor
        )

        # --------------------------------------------------------------- #
        # Head statistics.
        # --------------------------------------------------------------- #

        hv = sm[
            "head_vs_torso_deg"
        ]

        hmask = np.isfinite(
            hv
        )

        head_stats = None

        if hmask.any():

            head_stats = {

                "coverage_pct": _r(
                    pct(hmask),
                    2,
                ),

                "mean_abs_head_vs_torso_deg": _r(
                    np.average(
                        np.abs(
                            hv[hmask]
                        ),
                        weights=dv[hmask],
                    )
                ),

                "median_head_vs_torso_deg": _r(
                    np.median(
                        hv[hmask]
                    )
                ),

                "max_abs_head_vs_torso_deg": _r(
                    np.abs(
                        hv[hmask]
                    ).max()
                ),
            }

        # --------------------------------------------------------------- #
        # Torso / upper-body statistics.
        # --------------------------------------------------------------- #

        torso_stats = {

            "average_deg": None,

            "median_deg": None,

            "p95_deg": None,

            "max_deviation_deg": None,

            "max_deviation_frame": None,

            "max_deviation_time_s": None,
        }

        if tor_valid.any():

            valid_tor = tor[
                tor_valid
            ]

            weights_tor = dv[
                tor_valid
            ]

            valid_fidx = fidx[
                tor_valid
            ]

            valid_tv = tv[
                tor_valid
            ]

            kmax_local = int(
                np.argmax(
                    valid_tor
                )
            )

            torso_stats = {

                "average_deg": _r(
                    np.average(
                        valid_tor,
                        weights=weights_tor,
                    )
                ),

                "median_deg": _r(
                    np.median(
                        valid_tor
                    )
                ),

                "p95_deg": _r(
                    np.percentile(
                        valid_tor,
                        95,
                    )
                ),

                "max_deviation_deg": _r(
                    valid_tor[
                        kmax_local
                    ]
                ),

                "max_deviation_frame": int(
                    valid_fidx[
                        kmax_local
                    ]
                ),

                "max_deviation_time_s": _r(
                    valid_tv[
                        kmax_local
                    ],
                    3,
                ),
            }

        # --------------------------------------------------------------- #
        # Lean bias.
        # --------------------------------------------------------------- #

        lean_bias = {

            "mean_lateral_lean_deg": None,

            "note": (
                "signed; see sign_conventions"
            ),
        }

        if lean_valid.any():

            lean_bias[
                "mean_lateral_lean_deg"
            ] = _r(
                np.average(
                    lean_abs[lean_valid],
                    weights=dv[lean_valid],
                )
            )
            lean_bias["baseline_deg"] = _r(baseline)
            lean_bias["baseline_applied"] = cfg.use_baseline

        # --------------------------------------------------------------- #
        # Shoulder statistics.
        # --------------------------------------------------------------- #

        shoulder_valid = np.isfinite(
            tilt
        )

        shoulder_alignment = {

            "mean_abs_tilt_deg": None,

            "median_tilt_deg": None,
        }

        if shoulder_valid.any():

            shoulder_alignment = {

                "mean_abs_tilt_deg": _r(
                    np.average(
                        np.abs(
                            tilt[
                                shoulder_valid
                            ]
                        ),
                        weights=dv[
                            shoulder_valid
                        ],
                    )
                ),

                "median_tilt_deg": _r(
                    np.median(
                        tilt[
                            shoulder_valid
                        ]
                    )
                ),
            }

        # --------------------------------------------------------------- #
        # Hip statistics.
        # --------------------------------------------------------------- #

        hip = sm[
            "hip_tilt_deg"
        ]

        hip_valid = np.isfinite(
            hip
        )

        hip_alignment = None

        if hip_valid.any():

            hip_alignment = {

                "coverage_pct": _r(
                    pct(hip_valid),
                    2,
                ),

                "mean_abs_tilt_deg": _r(
                    np.average(
                        np.abs(
                            hip[
                                hip_valid
                            ]
                        ),
                        weights=dv[
                            hip_valid
                        ],
                    )
                ),

                "median_tilt_deg": _r(
                    np.median(
                        hip[
                            hip_valid
                        ]
                    ),
                ),
            }

        # --------------------------------------------------------------- #
        # Event counts.
        # --------------------------------------------------------------- #

        counts = Counter(
            e["type"]
            for e in events
        )

        stats = {

            "valid_analysis_time_s": _r(
                total,
                2,
            ),

            "lean_measurement_coverage_pct": _r(
                pct(lean_valid),
                2,
            ),

            "analysis_mode_distribution_pct": mode_pct,

            "posture_time_distribution_pct": {
                k: _r(
                    v,
                    2,
                )
                for k, v
                in dist.items()
            },

            "uneven_shoulders_pct": _r(
                pct(uneven),
                2,
            ),

            "meaningful_posture_changes": changes,

            "longest_sustained_lean": (
                None
                if longest is None
                else {
                    k: longest[k]
                    for k in (
                        "side",
                        "duration_s",
                        "start_frame",
                        "end_frame",
                        "start_time_s",
                        "end_time_s",
                    )
                }
            ),

            "torso_angle": torso_stats,

            "lean_bias": lean_bias,

            "shoulder_alignment": shoulder_alignment,

            "hip_alignment": hip_alignment,

            "head_alignment": head_stats,

            "head_posture_measurement_time_s": {
                "head_down_pitch": _r(
                    float(
                        dv[
                            np.isfinite(
                                sm["head_down_pitch_proxy"]
                            )
                        ].sum()
                    ),
                    2,
                ),
                "forward_depth": _r(
                    float(
                        dv[
                            np.isfinite(
                                sm["nose_shoulder_depth"]
                            )
                        ].sum()
                    ),
                    2,
                ),
            },

            "event_counts": {

                "sustained_left_lean": counts[
                    "sustained_lean_left"
                ],

                "sustained_right_lean": counts[
                    "sustained_lean_right"
                ],

                "sustained_uneven_shoulders": counts[
                    "sustained_uneven_shoulders"
                ],

                "prolonged_looking_down": counts[
                    "PROLONGED_LOOKING_DOWN"
                ],

                "forward_posture_slouch": counts[
                    "FORWARD_POSTURE_SLOUCH"
                ],

                "transient_movements": counts[
                    "transient_movement"
                ],

                "tracking_gaps": counts[
                    "tracking_gap"
                ],
            },

            "sustained_lean_time_s": {

                side: _r(
                    sum(
                        e["duration_s"]
                        for e in lean_events
                        if e["side"] == side
                    ),
                    2,
                )

                for side in (
                    "left",
                    "right",
                )
            },
        }

        # --------------------------------------------------------------- #
        # 6. Frame records.
        # --------------------------------------------------------------- #

        vmap = {
            int(p): k
            for k, p
            in enumerate(vpos)
        }

        records = []

        for i, f in enumerate(
            frames
        ):

            k = vmap.get(i)

            if k is None:

                records.append(
                    self._invalid_record(
                        f,
                        reasons[i],
                    )
                )

            else:

                records.append(
                    {

                        "frame_index": (
                            f.frame_index
                        ),

                        "timestamp_s": _r(
                            f.timestamp_s,
                            4,
                        ),

                        "valid": True,

                        "invalid_reason": None,

                        "analysis_mode": (
                            measures[
                                i
                            ]["analysis_mode"]
                        ),

                        "raw": {
                            c: _r(
                                raw[c][k]
                            )
                            for c
                            in self.RECORD_KEYS
                        },

                        "smoothed": {
                            c: _r(
                                sm[c][k]
                            )
                            for c
                            in self.RECORD_KEYS
                        },

                        "posture_state": str(
                            label[k]
                        ),

                        "uneven_shoulders": bool(
                            uneven[k]
                        ),

                        "uneven_side": (
                            uneven_side[k]
                        ),
                    }
                )

        # --------------------------------------------------------------- #
        # 7. Summary.
        # --------------------------------------------------------------- #

        summary = self._build_summary(
            stats,
            events,
            quality,
        )

        return self._result(
            meta,
            width,
            height,
            summary,
            stats,
            records,
            events,
            warns,
            quality,
        )

    # --------------------------------------------------------------------- #
    # Helpers
    # --------------------------------------------------------------------- #

    @staticmethod
    def _frame_period(
        t: np.ndarray,
        fps: Optional[float],
    ) -> float:

        d = np.diff(t)

        d = d[
            d > 0
        ]

        if len(d):

            return float(
                np.median(d)
            )

        return (
            1.0 / fps
            if fps
            else 1.0 / 30.0
        )

    def _side(
        self,
        sign: int,
    ) -> str:

        pos = (
            "right"
            if self.cfg.mirrored
            else "left"
        )

        neg = (
            "left"
            if self.cfg.mirrored
            else "right"
        )

        return (
            pos
            if sign > 0
            else neg
        )

    @staticmethod
    def _event(
        etype,
        issue,
        side,
        f0,
        f1,
        t0,
        t1,
        dur,
        mean_deg,
        peak_deg,
        text,
    ) -> dict:

        return {
            "event_id": None,
            "type": etype,
            "is_posture_issue": issue,
            "side": side,
            "start_frame": int(f0),
            "end_frame": int(f1),
            "frame_span": int(f1 - f0 + 1),
            "start_time_s": _r(t0, 3),
            "end_time_s": _r(t1, 3),
            "start_timestamp": _format_timestamp(t0),
            "end_timestamp": _format_timestamp(t1),
            "duration_s": _r(dur, 2),
            "mean_deg": _r(mean_deg, 2),
            "peak_deg": _r(peak_deg, 2),
            "description": text,
        }

    @staticmethod
    def _invalid_record(
        f: PoseFrame,
        reason: Optional[str],
    ) -> dict:

        return {

            "frame_index": (
                f.frame_index
            ),

            "timestamp_s": _r(
                f.timestamp_s,
                4,
            ),

            "valid": False,

            "invalid_reason": reason,

            "analysis_mode": None,

            "raw": None,

            "smoothed": None,

            "posture_state": (
                "unreliable"
            ),

            "uneven_shoulders": None,

            "uneven_side": None,
        }

    @staticmethod
    def _quality(
        n,
        nvalid,
        total_s,
        valid_s,
        reasons,
        longest_gap,
    ) -> dict:

        ratio = (
            nvalid / n
            if n
            else 0.0
        )

        return {

            "total_frames": n,

            "valid_frames": int(
                nvalid
            ),

            "valid_frame_ratio": _r(
                ratio,
                4,
            ),

            "total_duration_s": _r(
                total_s,
                2,
            ),

            "valid_duration_s": _r(
                valid_s,
                2,
            ),

            "longest_tracking_gap_s": _r(
                longest_gap,
                2,
            ),

            "invalid_reason_counts": dict(
                Counter(
                    r
                    for r in reasons
                    if r
                )
            ),

            "reliability": (
                "high"
                if ratio >= 0.85
                else
                "moderate"
                if ratio >= 0.6
                else
                "low"
            ),
        }

    # --------------------------------------------------------------------- #
    # Summary.
    # --------------------------------------------------------------------- #

    def _build_summary(
        self,
        stats: dict,
        events: list[dict],
        quality: dict,
    ) -> dict:

        cfg = self.cfg

        dist = stats[
            "posture_time_distribution_pct"
        ]

        findings: list[
            dict
        ] = []

        valid_time = quality[
            "valid_duration_s"
        ]

        # --------------------------------------------------------------- #
        # Determine overall pattern.
        # --------------------------------------------------------------- #

        if (
            valid_time
            < cfg.min_valid_time_s
        ):

            pattern = (
                "insufficient_data"
            )

        elif (
            stats[
                "lean_measurement_coverage_pct"
            ]
            < cfg.finding_min_pct
        ):

            pattern = (
                "limited_lean_data"
            )

        else:

            sig = [
                s
                for s in (
                    "left",
                    "right",
                )
                if dist[
                    f"sustained_{s}_lean"
                ]
                >= cfg.significant_lean_pct
            ]

            if not sig:

                pattern = (
                    "generally_centered"
                )

            elif len(sig) == 1:

                pattern = (
                    f"sustained_{sig[0]}_lean"
                )

            else:

                pattern = (
                    "mixed_sustained_leaning"
                )

        # --------------------------------------------------------------- #
        # Findings.
        # --------------------------------------------------------------- #

        if pattern not in (
            "insufficient_data",
            "limited_lean_data",
        ):

            if (
                dist[
                    "generally_centered"
                ]
                >= 70
            ):

                findings.append(
                    {

                        "code": (
                            "generally_centered"
                        ),

                        "type": (
                            "observation"
                        ),

                        "metrics": {

                            "centered_pct": (
                                dist[
                                    "generally_centered"
                                ]
                            )
                        },

                        "description": (
                            f"Posture was generally centered "
                            f"for "
                            f"{dist['generally_centered']:.0f}% "
                            f"of the valid analysis time."
                        ),
                    }
                )

            # --------------------------------------------------------- #
            # Sustained lean findings.
            # --------------------------------------------------------- #

            for side in (
                "left",
                "right",
            ):

                p = dist[
                    f"sustained_{side}_lean"
                ]

                evs = [
                    e
                    for e in events
                    if e["type"]
                    == f"sustained_lean_{side}"
                ]

                if (
                    p
                    >= cfg.finding_min_pct
                    and evs
                ):

                    lg = max(
                        e["duration_s"]
                        for e in evs
                    )

                    longest_event = max(
                        evs,
                        key=lambda e: e["duration_s"],
                    )

                    total_event_time = sum(
                        e["duration_s"]
                        for e in evs
                    )

                    periods = []
                    for e in sorted(
                        evs,
                        key=lambda e: (
                            e.get("start_time_s") is None,
                            e.get("start_time_s") or 0.0,
                        ),
                    ):
                        periods.append(
                            {
                                "event_id": e.get("event_id"),
                                "start_frame": e["start_frame"],
                                "end_frame": e["end_frame"],
                                "start_time_s": e.get("start_time_s"),
                                "end_time_s": e.get("end_time_s"),
                                "start_timestamp": e.get("start_timestamp"),
                                "end_timestamp": e.get("end_timestamp"),
                                "duration_s": e.get("duration_s"),
                                "mean_deg": e.get("mean_deg"),
                                "peak_deg": e.get("peak_deg"),
                            }
                        )

                    findings.append(
                        {

                            "code": (
                                f"sustained_{side}_lean"
                            ),

                            "type": (
                                "pattern"
                            ),

                            "priority": (
                                "high"
                                if p >= 30
                                else
                                "medium"
                                if p >= 15
                                else "low"
                            ),

                            "metrics": {
                                "pct_of_valid_time": p,
                                "periods": len(evs),
                                "longest_period_s": lg,
                                "total_event_time_s": _r(total_event_time, 2),
                                "recurring": len(evs) >= 3,
                                "longest_period": {
                                    "start_time_s": longest_event.get("start_time_s"),
                                    "end_time_s": longest_event.get("end_time_s"),
                                    "start_timestamp": longest_event.get("start_timestamp"),
                                    "end_timestamp": longest_event.get("end_timestamp"),
                                    "duration_s": longest_event.get("duration_s"),
                                    "mean_deg": longest_event.get("mean_deg"),
                                    "peak_deg": longest_event.get("peak_deg"),
                                },
                                "periods_detail": periods,
                            },

                            "description": (
                                f"Sustained leaning to the {side} for {p:.0f}% of valid time across {len(evs)} period(s); longest {lg:.1f}s from {longest_event.get('start_timestamp', 'unknown')} to {longest_event.get('end_timestamp', 'unknown')}."
                            ),
                        }
                    )

            # --------------------------------------------------------- #
            # Uneven shoulders.
            # --------------------------------------------------------- #

            up = stats[
                "uneven_shoulders_pct"
            ]

            uev = [
                e
                for e in events
                if e["type"]
                == "sustained_uneven_shoulders"
            ]

            if (
                up
                >= cfg.finding_min_pct
                and uev
            ):

                by_side = Counter()

                for e in uev:

                    by_side[
                        e["side"]
                    ] += e["duration_s"]

                side = (
                    by_side
                    .most_common(1)[0][0]
                )

                uneven_periods = []
                for e in sorted(
                    uev,
                    key=lambda e: (
                        e.get("start_time_s") is None,
                        e.get("start_time_s") or 0.0,
                    ),
                ):
                    uneven_periods.append(
                        {
                            "event_id": e.get("event_id"),
                            "start_frame": e["start_frame"],
                            "end_frame": e["end_frame"],
                            "start_time_s": e.get("start_time_s"),
                            "end_time_s": e.get("end_time_s"),
                            "start_timestamp": e.get("start_timestamp"),
                            "end_timestamp": e.get("end_timestamp"),
                            "duration_s": e.get("duration_s"),
                            "mean_deg": e.get("mean_deg"),
                            "peak_deg": e.get("peak_deg"),
                        }
                    )

                findings.append(
                    {
                        "code": "uneven_shoulders",
                        "type": "pattern",
                        "priority": (
                            "high"
                            if up >= 25
                            else
                            "medium"
                            if up >= 10
                            else "low"
                        ),
                        "metrics": {
                            "pct_of_valid_time": _r(up, 2),
                            "periods": len(uev),
                            "dominant_lower_side": side,
                            "total_event_time_s": _r(
                                sum(e["duration_s"] for e in uev),
                                2,
                            ),
                            "periods_detail": uneven_periods,
                        },
                        "description": (
                            f"Shoulders were noticeably uneven ({side} shoulder lower) for {up:.0f}% of valid time across {len(uev)} period(s); the dominant lower side was {side}."
                        ),
                    }
                )

            # --------------------------------------------------------- #
            # Frequent transient movement.
            # --------------------------------------------------------- #

            if (
                dist[
                    "transient_movement"
                ]
                >= 15
            ):

                transient_events = [
                    e
                    for e in events
                    if e["type"]
                    == "transient_movement"
                ]

                findings.append(
                    {
                        "code": "frequent_transient_movement",
                        "type": "observation",
                        "priority": "low",
                        "metrics": {
                            "pct_of_valid_time": _r(
                                dist["transient_movement"],
                                2,
                            ),
                            "periods": len(transient_events),
                            "total_event_time_s": _r(
                                sum(e["duration_s"] for e in transient_events),
                                2,
                            ),
                            "periods_detail": [
                                {
                                    "event_id": e.get("event_id"),
                                    "start_time_s": e.get("start_time_s"),
                                    "end_time_s": e.get("end_time_s"),
                                    "start_timestamp": e.get("start_timestamp"),
                                    "end_timestamp": e.get("end_timestamp"),
                                    "duration_s": e.get("duration_s"),
                                }
                                for e in sorted(
                                    transient_events,
                                    key=lambda e: (
                                        e.get("start_time_s") is None,
                                        e.get("start_time_s") or 0.0,
                                    ),
                                )
                            ],
                        },
                        "description": (
                            f"Frequent brief movements ({dist['transient_movement']:.0f}% of valid time) were observed; these were treated as normal movement rather than sustained posture issues."
                        ),
                    }
                )

        # --------------------------------------------------------------- #
        # Sustained head-forward / downward posture patterns.
        # --------------------------------------------------------------- #

        for event_type, code, description in (
            (
                "PROLONGED_LOOKING_DOWN",
                "prolonged_looking_down",
                "A sustained downward head pitch was measured using the "
                "nose position relative to the visible ears.",
            ),
            (
                "FORWARD_POSTURE_SLOUCH",
                "forward_posture_slouch",
                "A sustained forward head and upper-body position was "
                "measured relative to the shoulders.",
            ),
        ):
            issue_events = [
                event
                for event in events
                if event["type"] == event_type
            ]
            if not issue_events:
                continue
            measurement_key = (
                "head_down_pitch"
                if event_type == "PROLONGED_LOOKING_DOWN"
                else "forward_depth"
            )
            measurement_time_s = stats[
                "head_posture_measurement_time_s"
            ][measurement_key]

            periods = [
                {
                    key: event.get(key)
                    for key in (
                        "event_id",
                        "start_frame",
                        "end_frame",
                        "start_time_s",
                        "end_time_s",
                        "start_timestamp",
                        "end_timestamp",
                        "duration_s",
                        *(
                            ("mean_pitch_proxy", "peak_pitch_proxy")
                            if event_type == "PROLONGED_LOOKING_DOWN"
                            else (
                                "mean_shift_shoulder_widths",
                                "peak_shift_shoulder_widths",
                            )
                        ),
                    )
                }
                for event in issue_events
            ]
            longest_event = max(
                issue_events,
                key=lambda event: event["duration_s"],
            )
            total_duration_s = sum(
                event["duration_s"]
                for event in issue_events
            )
            pct_of_valid_time = (
                100.0 * total_duration_s / measurement_time_s
                if measurement_time_s > 0
                else 0.0
            )
            findings.append(
                {
                    "code": code,
                    "type": "pattern",
                    "priority": (
                        "high"
                        if longest_event["duration_s"] >= 8
                        else "medium"
                    ),
                    "metrics": {
                        "pct_of_valid_time": _r(
                            pct_of_valid_time,
                            2,
                        ),
                        "periods": len(issue_events),
                        "measurable_time_s": measurement_time_s,
                        "longest_period_s": longest_event["duration_s"],
                        "total_event_time_s": _r(
                            total_duration_s,
                            2,
                        ),
                        "longest_period": {
                            key: longest_event.get(key)
                            for key in (
                                "start_time_s",
                                "end_time_s",
                                "start_timestamp",
                                "end_timestamp",
                                "duration_s",
                            )
                        },
                        "periods_detail": periods,
                    },
                    "description": (
                        f"{description} The longest stretch lasted "
                        f"{longest_event['duration_s']:.1f}s, from "
                        f"{longest_event['start_timestamp']} to "
                        f"{longest_event['end_timestamp']}."
                    ),
                }
            )

        # --------------------------------------------------------------- #
        # Upper-body fallback finding.
        # --------------------------------------------------------------- #

        mode_dist = stats[
            "analysis_mode_distribution_pct"
        ]

        upper_pct = mode_dist.get(
            "upper_body",
            0.0,
        )

        shoulders_only_pct = mode_dist.get(
            "shoulders_only",
            0.0,
        )

        if upper_pct >= 5:

            findings.append(
                {

                    "code": (
                        "upper_body_analysis"
                    ),

                    "type": (
                        "data_quality"
                    ),

                    "metrics": {

                        "upper_body_fallback_pct": (
                            upper_pct
                        )
                    },

                    "description": (
                        f"Upper-body fallback was used for "
                        f"{upper_pct:.0f}% of analyzed frames "
                        f"because the hips were not reliably visible. "
                        f"Lean measurements during those frames "
                        f"represent upper-body inclination, not "
                        f"full torso lean."
                    ),
                }
            )

        if shoulders_only_pct >= 5:

            findings.append(
                {

                    "code": (
                        "limited_body_landmarks"
                    ),

                    "type": (
                        "data_quality"
                    ),

                    "metrics": {

                        "shoulders_only_pct": (
                            shoulders_only_pct
                        )
                    },

                    "description": (
                        f"{shoulders_only_pct:.0f}% of analyzed "
                        f"frames had reliable shoulders but did not "
                        f"have enough additional landmarks for lean "
                        f"estimation."
                    ),
                }
            )

        # --------------------------------------------------------------- #
        # Tracking quality.
        # --------------------------------------------------------------- #

        if (
            quality[
                "reliability"
            ]
            == "low"
        ):

            findings.append(
                {

                    "code": (
                        "low_tracking_reliability"
                    ),

                    "type": (
                        "data_quality"
                    ),

                    "metrics": {

                        "valid_frame_ratio": (
                            quality[
                                "valid_frame_ratio"
                            ]
                        )
                    },

                    "description": (
                        "Pose tracking was unreliable for a large "
                        "part of the video."
                    ),
                }
            )

        # --------------------------------------------------------------- #
        # Summary text.
        # --------------------------------------------------------------- #
        issue_findings = [
            f
            for f in findings
            if f["type"] == "pattern"
        ]

        priority_order = {
            "high": 0,
            "medium": 1,
            "low": 2,
        }

        issue_findings.sort(
            key=lambda f: (
                priority_order.get(
                    f.get("priority"),
                    3,
                ),
                -float(
                    f.get(
                        "metrics",
                        {},
                    ).get(
                        "pct_of_valid_time",
                        0,
                    )
                ),
            )
        )

        priority_issues = []
        for issue in issue_findings:
            item = dict(issue)
            item.setdefault("priority", "medium")
            priority_issues.append(item)

        if (
            pattern
            == "insufficient_data"
        ):

            text = (
                "Not enough reliable pose data to analyze posture."
            )

        elif (
            pattern
            == "limited_lean_data"
        ):

            text = (
                "Shoulder posture could be analyzed, but there was "
                "not enough reliable lean data to determine a "
                "sustained leaning pattern."
            )

        else:
            non_quality_findings = [
                f
                for f in findings
                if f["type"] != "data_quality"
            ]

            if not non_quality_findings:
                text = (
                    "No sustained posture problems were detected "
                    "in the available reliable analysis."
                )
            else:
                parts = [
                    f["description"]
                    for f in non_quality_findings
                ]
                text = " ".join(parts)

        # --------------------------------------------------------------- #
        # Coaching interpretation.
        # --------------------------------------------------------------- #
        coaching_interpretation = []

        for issue in priority_issues:
            code = issue["code"]
            metrics = issue.get("metrics", {})
            pct = float(metrics.get("pct_of_valid_time", 0) or 0)

            if code.startswith("sustained_") and code.endswith("_lean"):
                side = code.replace("sustained_", "").replace("_lean", "")
                periods = int(metrics.get("periods", 0) or 0)
                longest = float(metrics.get("longest_period_s", 0) or 0)
                coaching_interpretation.append(
                    f"Sustained {side} leaning was present for {pct:.0f}% of the valid analysis time. The pattern occurred across {periods} period(s) and the longest occurrence lasted {longest:.1f}s."
                )
            elif code == "uneven_shoulders":
                dominant = metrics.get("dominant_lower_side", "unknown")
                coaching_interpretation.append(
                    f"Shoulder asymmetry was notable, with the {dominant} shoulder lower for {pct:.0f}% of valid time. This suggests a recurrent weight shift or habitual torso imbalance."
                )
            elif code == "frequent_transient_movement":
                coaching_interpretation.append(
                    "Frequent brief movements were observed, but these were treated as normal motion rather than sustained posture issues. Natural motion should not be penalized without repeated evidence."
                )
            elif code == "prolonged_looking_down":
                coaching_interpretation.append(
                    "An ear-normalized downward head pitch lasted longer "
                    "than three seconds. Review the linked moment to "
                    "determine whether the presenter was looking at notes "
                    "or reading."
                )
            elif code == "forward_posture_slouch":
                coaching_interpretation.append(
                    "A forward head and upper-body position relative to the "
                    "shoulders lasted longer than three seconds."
                )

        return {
            "posture_pattern": pattern,
            "findings": findings,
            "priority_issues": priority_issues,
            "coaching_interpretation": coaching_interpretation,
            "summary_text": text,
            "data_quality": quality,
            "interpretation_notes": [

                (
                    "Measurements are 2D projections from a single "
                    "camera; angles depend on camera position and roll."
                ),

                (
                    "'generally_centered' means the available "
                    "upper-body/torso measurement stayed within the "
                    "configured lean thresholds. It is not a judgement "
                    "of ideal posture and does not by itself indicate "
                    "effective communication."
                ),

                (
                    "When hips are not reliably visible, the analyzer "
                    "uses an upper-body fallback. Those lean measurements "
                    "must not be interpreted as full-body torso lean."
                ),

                (
                    f"Movements shorter than "
                    f"{cfg.min_sustained_s:g}s are reported as transient "
                    f"and are not treated as posture problems; natural "
                    f"movement is expected during presentations."
                ),

                (
                    "When use_baseline is on, leaning is measured relative to "
                    "the presenter's own median position in this video, not "
                    "relative to vertical. See lean_bias.baseline_deg for the "
                    "absolute offset."
                ),
                (
                    "Looking-down estimates use nose position relative to "
                    "the visible-ear midpoint, normalized by ear span, and "
                    "are skipped when the ears appear strongly turned. "
                    "Forward-lean measurements compare the nose with the "
                    "shoulder midpoint relative to the presenter's median "
                    "position. Both are camera-based estimates and may be "
                    "affected by camera angle or landmark visibility."
                ),
                (
                    "Thresholds are configurable heuristics, not "
                    "clinical standards."
                ),
            ],
        }

    # --------------------------------------------------------------------- #
    # Sign conventions.
    # --------------------------------------------------------------------- #

    def _sign_conventions(
        self,
    ) -> dict:

        pos = (
            "right"
            if self.cfg.mirrored
            else "left"
        )

        return {

            "assumes": (
                "presenter faces the camera; "
                "MediaPipe left/right landmark labels"
            ),

            "lateral_lean_deg": (
                f"positive = leaning toward the presenter's "
                f"{pos} when full-body hips are available; "
                f"in upper-body fallback, positive means "
                f"upper-body inclination toward the presenter's "
                f"{pos}"
            ),

            "upper_body_lean_deg": (
                f"positive = upper-body inclination toward the "
                f"presenter's {pos}"
            ),

            "shoulder_tilt_deg": (
                f"positive = presenter's {pos} shoulder lower"
            ),

            "hip_tilt_deg": (
                f"positive = presenter's {pos} hip lower"
            ),

            "head_offset_deg": (
                f"positive = head displaced toward the presenter's "
                f"{pos} relative to the shoulder centre"
            ),

            "head_vs_torso_deg": (
                "head offset minus available lean measurement"
            ),

            "torso_angle_deg": (
                "unsigned deviation of the available torso/upper-body "
                "line from vertical"
            ),

            "coordinates": (
                "normalised image coordinates, x right, y down"
            ),
        }

    # --------------------------------------------------------------------- #
    # Final result.
    # --------------------------------------------------------------------- #

    def _result(
        self,
        meta,
        width,
        height,
        summary,
        stats,
        records,
        events,
        warns,
        quality,
    ) -> dict:

        return {

            "module": self.name,

            "schema_version": (
                self.SCHEMA_VERSION
            ),

            "source": {

                "landmarks_file": (
                    meta.source
                ),

                "fps": meta.fps,

                "frame_width": width,

                "frame_height": height,
            },

            "analysis_config": asdict(
                self.cfg
            ),

            "sign_conventions": (
                self._sign_conventions()
            ),

            "warnings": warns,

            "overall_summary": summary,

            "temporal_statistics": stats,

            "frame_measurements": records,

            "posture_events": events,
        }

    # --------------------------------------------------------------------- #
    # Insufficient data.
    # --------------------------------------------------------------------- #

    def _insufficient(
        self,
        frames,
        reasons,
        meta,
        quality,
        events,
        warns,
    ) -> dict:

        for e in events:

            e["event_id"] = (
                e["event_id"]
                or "E000"
            )

        summary = {

            "posture_pattern": (
                "insufficient_data"
            ),

            "findings": [],

            "summary_text": (
                "Not enough reliable pose data to analyze posture."
            ),

            "data_quality": quality,

            "interpretation_notes": [
                (
                    "At least two reliable shoulder frames are "
                    "required for posture analysis."
                ),
            ],
        }

        records = [
            self._invalid_record(
                f,
                reasons[i],
            )
            for i, f
            in enumerate(frames)
        ]

        warns.append(
            "Fewer than 2 reliable upper-body frames; "
            "no posture statistics computed."
        )

        width = (
            self.cfg.frame_width
            or meta.width
        )

        height = (
            self.cfg.frame_height
            or meta.height
        )

        if not (
            width
            and height
        ):

            width = 1920
            height = 1080

        return self._result(
            meta,
            width,
            height,
            summary,
            None,
            records,
            events,
            warns,
            quality,
        )


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def main(argv=None) -> None:

    ap = argparse.ArgumentParser(
        description=(
            "Commio posture analyzer "
            "(MediaPipe landmarks)."
        )
    )

    ap.add_argument(
        "landmarks_json"
    )

    ap.add_argument(
        "-o",
        "--output",
        default=None,
    )

    ap.add_argument(
        "--fps",
        type=float,
        help=(
            "needed only if frames "
            "have no timestamps"
        ),
    )

    ap.add_argument(
        "--width",
        type=int,
    )

    ap.add_argument(
        "--height",
        type=int,
    )

    ap.add_argument(
        "--mirrored",
        action="store_true",
        help=(
            "video is a mirrored/"
            "selfie-view recording"
        ),
    )

    ap.add_argument(
        "--min-sustained-s",
        type=float,
    )

    ap.add_argument(
        "--no-baseline",
        action="store_true",
        help="classify against 0 deg instead of the presenter's own median",
    )

    args = ap.parse_args(
        argv
    )

    cfg = PostureConfig(
        frame_width=args.width,
        frame_height=args.height,
        mirrored=args.mirrored,
        use_baseline=not args.no_baseline,
    )

    if (
        args.min_sustained_s
        is not None
    ):

        cfg.min_sustained_s = (
            args.min_sustained_s
        )

    result = PostureAnalyzer(
        cfg
    ).analyze_file(
        args.landmarks_json,
        fps=args.fps,
    )

    output_path = (
        Path(args.output)
        if args.output
        else Path(args.landmarks_json).resolve().parent
        / "posture_analysis.json"
    )
    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )
    output_path.write_text(
        json.dumps(
            result,
            indent=2,
        ),
        encoding="utf-8",
    )

    print(
        result[
            "overall_summary"
        ][
            "summary_text"
        ]
    )

    print()

    print(
        "Analysis mode distribution:"
    )

    mode_dist = (
        result["temporal_statistics"] or {}
    ).get(
        "analysis_mode_distribution_pct",
        {},
    )

    for mode, pct in mode_dist.items():

        print(
            f"  {mode}: {pct:.1f}%"
        )

    print()

    for w in result[
        "warnings"
    ]:

        print(
            "WARNING:",
            w,
        )


if __name__ == "__main__":
    main()