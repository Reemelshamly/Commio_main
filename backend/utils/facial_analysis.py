"""Run the local facial-analysis scripts and summarize their CSV outputs."""

from __future__ import annotations

import csv
import json
import math
import os
import subprocess
import sys
from pathlib import Path
from statistics import median
from typing import Any

from utils.paths import project_root


_NON_BLENDSHAPE_COLUMNS = {
    "frame",
    "timestamp",
    "face_detected",
    "black_screen",
    "mean_brightness",
    "dark_pixel_ratio",
}
FACIAL_TIMELINE_VERSION = 2


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as source:
        return list(csv.DictReader(source))


def _is_true(value: str | None) -> bool:
    return (value or "").strip().casefold() in {"true", "1", "yes"}


def _finite_mean(values: list[str | None]) -> float | None:
    numbers: list[float] = []
    for value in values:
        try:
            number = float(value or "")
        except ValueError:
            continue
        if math.isfinite(number):
            numbers.append(number)
    return round(sum(numbers) / len(numbers), 4) if numbers else None


def _normalize_timed_rows(
    rows: list[dict[str, str]],
) -> tuple[list[dict[str, str]], list[float]]:
    timed_rows: list[tuple[float, int, dict[str, str]]] = []
    for index, row in enumerate(rows):
        try:
            timestamp = float(row.get("timestamp", ""))
        except (TypeError, ValueError):
            timestamp = float("nan")
        timed_rows.append((
            timestamp if math.isfinite(timestamp) else index / 30,
            index,
            row,
        ))
    timed_rows.sort(key=lambda item: (item[0], item[1]))
    if not timed_rows:
        return [], []

    raw_timestamps = [item[0] for item in timed_rows]
    intervals = [
        raw_timestamps[index] - raw_timestamps[index - 1]
        for index in range(1, len(raw_timestamps))
    ]
    scale = 0.001 if intervals and median(intervals) >= 1.0 else 1.0
    origin = raw_timestamps[0] * scale
    return (
        [item[2] for item in timed_rows],
        [timestamp * scale - origin for timestamp in raw_timestamps],
    )


def _active_events(
    rows: list[dict[str, str]],
    column: str,
    signal_column: str,
    *,
    minimum_duration: float,
    maximum_gap: float = 0.0,
) -> list[dict[str, float]]:
    rows, timestamps = _normalize_timed_rows(rows)
    active = [_is_true(row.get(column)) for row in rows]
    if not rows:
        return []

    active_indices = [index for index, value in enumerate(active) if value]
    intervals = [
        timestamps[index] - timestamps[index - 1]
        for index in range(1, len(timestamps))
        if timestamps[index] > timestamps[index - 1]
    ]
    frame_period = median(intervals) if intervals else 1 / 30
    for current, following in zip(active_indices, active_indices[1:]):
        if (
            following - current > 1
            and timestamps[following] - timestamps[current] <= maximum_gap
        ):
            active[current:following + 1] = [True] * (following - current + 1)

    events: list[dict[str, float]] = []
    start: int | None = None
    for index, value in enumerate([*active, False]):
        if value and start is None:
            start = index
        elif not value and start is not None:
            end_seconds = (
                timestamps[index]
                if index < len(timestamps)
                else timestamps[-1] + frame_period
            )
            duration = end_seconds - timestamps[start]
            if duration >= minimum_duration:
                signals: list[float] = []
                for row in rows[start:index]:
                    try:
                        signal = float(row.get(signal_column, ""))
                    except ValueError:
                        continue
                    if math.isfinite(signal):
                        signals.append(signal)
                events.append({
                    "start_seconds": round(timestamps[start], 2),
                    "end_seconds": round(end_seconds, 2),
                    "duration_seconds": round(duration, 2),
                    "peak": round(max(signals), 4) if signals else 0.0,
                })
            start = None
    return events


def _gaze_events(rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    rows, timestamps = _normalize_timed_rows(rows)
    if not rows:
        return []

    intervals = [
        timestamps[index] - timestamps[index - 1]
        for index in range(1, len(timestamps))
        if timestamps[index] > timestamps[index - 1]
    ]
    frame_period = median(intervals) if intervals else 1 / 30
    events: list[dict[str, Any]] = []
    current_state: str | None = None
    start_seconds: float | None = None
    for index in range(len(rows) + 1):
        state = None
        if index < len(rows):
            gaze_state = (rows[index].get("gaze_state") or "").strip().upper()
            if gaze_state.startswith("LOOK_AWAY_"):
                state = gaze_state

        if state == current_state and state is not None:
            continue
        if current_state is not None and start_seconds is not None:
            end_seconds = (
                timestamps[index]
                if index < len(timestamps)
                else timestamps[-1] + frame_period
            )
            direction = current_state.removeprefix("LOOK_AWAY_").casefold()
            duration = end_seconds - start_seconds
            events.append({
                "id": f"gaze-{len(events) + 1}",
                "category": "gaze",
                "start_seconds": round(start_seconds, 2),
                "end_seconds": round(end_seconds, 2),
                "title": f"Gaze away: {direction}",
                "description": f"Looked away from the camera for {duration:.2f} seconds.",
            })
        if state is not None:
            start_seconds = timestamps[index]
            current_state = state
        else:
            start_seconds = None
            current_state = None
    return events


def _timeline_events(
    gaze: list[dict[str, str]],
    expressions: list[dict[str, str]],
) -> list[dict[str, Any]]:
    events = _gaze_events(gaze)
    definitions = (
        ("smile_active", "smile", "smile", "Smile activity", 0.15, 0.12),
        ("brow_raise_active", "brow_raise", "eyebrow", "Eyebrow raise", 0.15, 0.12),
    )
    for active_column, signal_column, category, title, min_duration, max_gap in definitions:
        for index, event in enumerate(_active_events(
            expressions,
            active_column,
            signal_column,
            minimum_duration=min_duration,
            maximum_gap=max_gap,
        ), start=1):
            duration = event["duration_seconds"]
            events.append({
                "id": f"{category}-{index}-{event['start_seconds']:.2f}",
                "category": category,
                "start_seconds": event["start_seconds"],
                "end_seconds": event["end_seconds"],
                "title": title,
                "description": (
                    f"{title} detected for {duration:.2f} seconds "
                    f"(peak signal {event['peak']:.2f})."
                ),
            })

    for index, event in enumerate(_active_events(
        gaze,
        "blink_event",
        "blink_signal",
        minimum_duration=0.05,
    ), start=1):
        events.append({
            "id": f"blink-{index}-{event['start_seconds']:.2f}",
            "category": "blink",
            "start_seconds": event["start_seconds"],
            "end_seconds": event["end_seconds"],
            "title": "Blink detected",
            "description": f"Eyelid closure detected for {event['duration_seconds']:.2f} seconds.",
        })

    return sorted(events, key=lambda event: (event["start_seconds"], event["id"]))


def summarize_facial_outputs(
    blendshapes_path: Path,
    eye_landmarks_path: Path,
    gaze_path: Path,
    expressions_path: Path,
) -> dict[str, Any]:
    blendshapes = _read_csv(blendshapes_path)
    eye_landmarks = _read_csv(eye_landmarks_path)
    gaze = _read_csv(gaze_path)
    expressions = _read_csv(expressions_path)
    if not blendshapes:
        raise ValueError("Facial analysis produced no video frames.")

    face_rows = [row for row in blendshapes if _is_true(row.get("face_detected"))]
    gaze_counts: dict[str, int] = {}
    classifiable_gaze = 0
    for row in gaze:
        state = (row.get("gaze_state") or "").strip().upper()
        if state == "CAMERA":
            gaze_counts["camera"] = gaze_counts.get("camera", 0) + 1
            classifiable_gaze += 1
        elif state.startswith("LOOK_AWAY_"):
            direction = state.removeprefix("LOOK_AWAY_").casefold()
            gaze_counts[direction] = gaze_counts.get(direction, 0) + 1
            classifiable_gaze += 1

    gaze_percentages = {
        direction: round(count / classifiable_gaze * 100, 1)
        for direction, count in sorted(gaze_counts.items())
    } if classifiable_gaze else {}
    facial_events = _timeline_events(gaze, expressions)

    eye_face_rows = [
        row for row in eye_landmarks if _is_true(row.get("face_detected"))
    ]
    expression_face_rows = [
        row for row in expressions if _is_true(row.get("face_detected"))
    ]

    blendshape_columns = (
        set(blendshapes[0])
        - _NON_BLENDSHAPE_COLUMNS
        - {
            column
            for column in blendshapes[0]
            if column.startswith("transform_")
        }
    )
    blendshape_scores = [
        {"name": name, "mean_score": round(mean, 4)}
        for name in blendshape_columns
        if (mean := _finite_mean([row.get(name) for row in face_rows])) is not None
    ]
    blendshape_scores.sort(key=lambda item: (-item["mean_score"], item["name"]))

    return {
        "status": "completed",
        "timeline_version": FACIAL_TIMELINE_VERSION,
        "frames_analyzed": len(blendshapes),
        "face_detection_rate_percent": round(
            len(face_rows) / len(blendshapes) * 100, 1
        ),
        "gaze": {
            "eye_contact_percent": gaze_percentages.get("camera"),
            "classifiable_coverage_percent": round(
                classifiable_gaze / len(gaze) * 100, 1
            ) if gaze else 0.0,
            "direction_percentages": gaze_percentages,
        },
        "eye_landmarks": {
            "frames_with_landmarks": len(eye_face_rows),
            "left_eye_opening_mean": _finite_mean(
                [row.get("left_eye_opening") for row in eye_face_rows]
            ),
            "right_eye_opening_mean": _finite_mean(
                [row.get("right_eye_opening") for row in eye_face_rows]
            ),
        },
        "expressions": {
            "smile_activity_mean": _finite_mean(
                [row.get("smile_activity") for row in expression_face_rows]
            ),
            "eyebrow_activity_mean": _finite_mean(
                [row.get("brow_activity") for row in expression_face_rows]
            ),
            "facial_expressiveness_mean": _finite_mean(
                [row.get("facial_expressiveness") for row in expression_face_rows]
            ),
            "smile_events": sum(event["category"] == "smile" for event in facial_events),
            "eyebrow_raise_events": sum(
                event["category"] == "eyebrow" for event in facial_events
            ),
        },
        "blendshape_scores": blendshape_scores[:5],
        "events": facial_events,
        "note": (
            "Gaze percentages use classifiable face frames. Eye-opening values are "
            "normalized landmark ratios. Expression activity and blendshape values "
            "are relative movement signals, not emotion, intent, or interview-quality scores."
        ),
    }


def run_facial_analysis(video_path: Path, output_dir: Path) -> dict[str, Any]:
    """Run blendshape, eye-landmark, gaze, and expression analysis for a video."""
    project = project_root()
    analysis_dir = project / "facial_analysis"
    scripts = {
        "blendshapes": analysis_dir / "extract_blendshapes.py",
        "eye_landmarks": analysis_dir / "extract_eye_landmarks_test.py",
        "gaze": analysis_dir / "gaze_analysis_yaw_compensation_experiment.py",
        "expressions": analysis_dir / "facial_expression_analysis.py",
    }
    missing = [str(path) for path in scripts.values() if not path.is_file()]
    model_path = analysis_dir / "models" / "face_landmarker.task"
    if missing:
        raise FileNotFoundError(f"Facial-analysis scripts are missing: {', '.join(missing)}")
    if not model_path.is_file():
        raise FileNotFoundError(f"Facial-analysis model is missing: {model_path}")
    if not video_path.is_file():
        raise FileNotFoundError(f"Interview video is missing: {video_path}")

    output_dir.mkdir(parents=True, exist_ok=True)
    outputs = {
        "blendshapes": output_dir / "blendshapes.csv",
        "eye_landmarks": output_dir / "eye_landmarks.csv",
        "gaze": output_dir / "gaze.csv",
        "expressions": output_dir / "expressions.csv",
    }
    base_env = os.environ.copy()
    base_env["COMMIO_VIDEO_PATH"] = str(video_path.resolve())

    def run(script: Path, environment: dict[str, str]) -> None:
        subprocess.run(
            [sys.executable, str(script)],
            check=True,
            timeout=600,
            env=environment,
            cwd=str(analysis_dir),
        )

    blend_env = base_env.copy()
    blend_env["COMMIO_OUTPUT_CSV"] = str(outputs["blendshapes"])
    blend_env["COMMIO_EYE_OUTPUT_CSV"] = str(outputs["eye_landmarks"])
    run(scripts["blendshapes"], blend_env)

    # If eye_landmarks.csv was already generated in the unified pass, skip running eye_landmarks
    if not outputs["eye_landmarks"].is_file():
        eye_env = base_env.copy()
        eye_env["COMMIO_EYE_OUTPUT_CSV"] = str(outputs["eye_landmarks"])
        run(scripts["eye_landmarks"], eye_env)

    gaze_env = base_env.copy()
    gaze_env["COMMIO_INPUT_CSV"] = str(outputs["blendshapes"])
    gaze_env["COMMIO_EYE_LANDMARKS_CSV"] = str(outputs["eye_landmarks"])
    gaze_env["COMMIO_OUTPUT_CSV"] = str(outputs["gaze"])
    run(scripts["gaze"], gaze_env)

    expression_env = base_env.copy()
    expression_env["COMMIO_INPUT_CSV"] = str(outputs["blendshapes"])
    expression_env["COMMIO_EXPRESSION_OUTPUT_CSV"] = str(outputs["expressions"])
    run(scripts["expressions"], expression_env)

    result = summarize_facial_outputs(
        outputs["blendshapes"],
        outputs["eye_landmarks"],
        outputs["gaze"],
        outputs["expressions"],
    )
    summary_path = output_dir / "summary.json"
    summary_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result
