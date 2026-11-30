import os
import sys

import numpy as np
import pandas as pd


# ============================================================
# SETTINGS
# ============================================================

INPUT_CSV = os.environ.get(
    "COMMIO_INPUT_CSV",
    "data/gaze_test_blendshapes.csv"
)

OUTPUT_CSV = os.environ.get(
    "COMMIO_OUTPUT_CSV",
    "data/gaze_test_recovery_experiment.csv"
)

# Smoothing window in seconds (converted to an odd number of frames).
SMOOTH_SECONDS = 0.15

# --- Eye-in-head thresholds -------------------------------------------------
# Minimum deviations from the clip's calibrated camera baseline. The effective
# thresholds increase when the calibration pattern is noisier.

LEFT_THRESHOLD = 0.28
RIGHT_THRESHOLD = 0.28
UP_THRESHOLD = 0.30
DOWN_THRESHOLD = 0.18

# --- Head pose gate ----------------------------------------------------------
# Degrees away from the calibrated head pose before the head itself counts as
# "looking away".
YAW_LIMIT_DEG = 25.0
PITCH_LIMIT_DEG = 20.0

# --- Quality gate ------------------------------------------------------------
# Left and right eye should agree about horizontal gaze. Big disagreement
# usually means glare / occlusion, so the frame is marked UNCERTAIN.
EYE_DISAGREEMENT_MAX = 0.60

# --- Temporal logic ----------------------------------------------------------
# A look-away must last this long to be confirmed.
MIN_LOOK_AWAY_DURATION = 0.13

# A brief return to camera (or uncertainty) shorter than this, sandwiched
# between two look-aways in the SAME direction, is merged into one event.
MAX_GAP_DURATION = 0.12

# --- Blink detection ---------------------------------------------------------
# Thresholds are applied to the RISE above the person's own baseline blink
# signal (20th percentile), not to the raw value.
BLINK_RISE_THRESHOLD = 0.20
MIN_BLINK_PEAK = 0.30
MIN_BLINK_DURATION = 0.05
MAX_BLINK_DURATION = 0.40

# Frames around a blink are excluded from gaze classification, because
# closing the eyelid makes eyeLookDown spike and causes false DOWN looks.
BLINK_MARGIN_SECONDS = 0.06


# ============================================================
# HELPERS
# ============================================================

def odd_window(seconds, dt, minimum=3):
    frames = int(round(seconds / dt)) if dt > 0 else minimum
    frames = max(minimum, frames)
    if frames % 2 == 0:
        frames += 1
    return frames


def median_smooth(series, window):
    """Centered rolling median: rejects glare spikes and adds no lag."""
    return series.rolling(
        window=window,
        center=True,
        min_periods=1
    ).median()


def robust_median(values, mask, default=0.0):
    selected = values[mask]
    selected = selected[np.isfinite(selected)]
    if len(selected) == 0:
        return default
    return float(np.median(selected))


def robust_spread(values, mask):
    selected = values[mask]
    selected = selected[np.isfinite(selected)]
    if len(selected) == 0:
        return 0.0
    center = float(np.median(selected))
    return float(1.4826 * np.median(np.abs(selected - center)))


def dominant_calibration_mask(features, eligible, dt):
    """Find the most common stable gaze pattern for per-video calibration."""
    features = np.asarray(features, dtype=float)
    eligible = np.asarray(eligible, dtype=bool) & np.isfinite(features).all(axis=1)
    indices = np.flatnonzero(eligible)
    if len(indices) < 20:
        return eligible, 0.0, False

    values = features[indices]
    center = np.median(values, axis=0)
    scale = np.median(np.abs(values - center), axis=0)
    scale = np.where(scale > 1e-6, scale, 1.0)

    normalized = np.full(features.shape, np.nan, dtype=float)
    normalized[eligible] = (features[eligible] - center) / scale
    pattern_window = odd_window(0.15, dt)
    patterns = (
        pd.DataFrame(normalized)
        .rolling(window=pattern_window, center=True, min_periods=1)
        .median()
        .to_numpy()[indices]
    )

    candidate_indices = np.unique(
        np.linspace(0, len(indices) - 1, min(512, len(indices)), dtype=int)
    )
    best_index = 0
    best_count = -1
    for candidate_index in candidate_indices:
        distances = np.sqrt(np.mean((patterns - patterns[candidate_index]) ** 2, axis=1))
        count = int(np.count_nonzero(distances <= 1.5))
        if count > best_count:
            best_index = int(candidate_index)
            best_count = count

    distances = np.sqrt(np.mean((patterns - patterns[best_index]) ** 2, axis=1))
    dominant = distances <= 1.5
    support = float(np.mean(dominant))
    if dominant.sum() < max(20, int(np.ceil(0.15 * len(indices)))):
        return eligible, support, False

    calibration = np.zeros(len(eligible), dtype=bool)
    calibration[indices[dominant]] = True
    return calibration, support, True


def robust_linear_slope(x_values, y_values, mask):
    """Estimate the eye-signal response to head yaw from calibration frames."""
    selected = mask & np.isfinite(x_values) & np.isfinite(y_values)
    x = np.asarray(x_values[selected], dtype=float)
    y = np.asarray(y_values[selected], dtype=float)
    if len(x) < 20 or np.ptp(x) < 1.0:
        return 0.0

    keep = np.ones(len(x), dtype=bool)
    slope = 0.0
    for _ in range(5):
        fit_x = x[keep]
        fit_y = y[keep]
        x_center = float(np.mean(fit_x))
        y_center = float(np.mean(fit_y))
        denominator = float(np.sum((fit_x - x_center) ** 2))
        if denominator <= 1e-9:
            return 0.0
        slope = float(np.sum((fit_x - x_center) * (fit_y - y_center)) / denominator)

        intercept = float(np.median(fit_y - slope * fit_x))
        residual = y - (slope * x + intercept)
        residual_center = float(np.median(residual))
        residual_spread = float(1.4826 * np.median(np.abs(residual - residual_center)))
        if residual_spread <= 1e-6:
            break

        updated = np.abs(residual - residual_center) <= 3.0 * residual_spread
        if updated.sum() < max(20, int(0.5 * len(x))) or np.array_equal(updated, keep):
            break
        keep = updated

    return slope


def find_runs(labels):
    """Run-length encode a sequence -> list of (start_idx, end_idx, label)."""
    runs = []
    if len(labels) == 0:
        return runs
    start = 0
    for i in range(1, len(labels) + 1):
        if i == len(labels) or labels[i] != labels[start]:
            runs.append((start, i - 1, labels[start]))
            start = i
    return runs


def bool_runs(mask):
    """Runs of True in a boolean array -> list of (start_idx, end_idx)."""
    runs = []
    start = None
    for i, value in enumerate(mask):
        if value and start is None:
            start = i
        elif not value and start is not None:
            runs.append((start, i - 1))
            start = None
    if start is not None:
        runs.append((start, len(mask) - 1))
    return runs


# ============================================================
# LOAD DATA
# ============================================================

df = pd.read_csv(INPUT_CSV)

df["timestamp"] = pd.to_numeric(df["timestamp"], errors="coerce")

required = [
    "face_detected",
    "eyeLookOutLeft", "eyeLookInLeft",
    "eyeLookInRight", "eyeLookOutRight",
    "eyeLookUpLeft", "eyeLookUpRight",
    "eyeLookDownLeft", "eyeLookDownRight",
    "eyeBlinkLeft", "eyeBlinkRight",
]

missing = [c for c in required if c not in df.columns]

if missing:
    print(f"ERROR: input CSV is missing columns: {missing}", flush=True)
    sys.exit(1)

df["face_detected"] = (
    df["face_detected"].astype(str).str.lower() == "true"
)

n = len(df)

if n == 0:
    print("ERROR: input CSV has no rows.", flush=True)
    sys.exit(1)

t = df["timestamp"].to_numpy(dtype=float)

dt = float(np.median(np.diff(t))) if n > 1 else 1 / 30
if not np.isfinite(dt) or dt <= 0:
    dt = 1 / 30

valid = df["face_detected"].to_numpy(dtype=bool)

WINDOW = odd_window(SMOOTH_SECONDS, dt)

print(f"Frames: {n}  |  frame interval: {dt * 1000:.1f} ms  |  smoothing window: {WINDOW}")
print(f"Frames with a detected face: {int(valid.sum())}")


# ============================================================
# RAW GAZE FEATURES
# ============================================================

df["left_h"] = df["eyeLookOutLeft"] - df["eyeLookInLeft"]
df["right_h"] = df["eyeLookInRight"] - df["eyeLookOutRight"]

df["horizontal_gaze"] = (df["left_h"] + df["right_h"]) / 2

df["vertical_up"] = (df["eyeLookUpLeft"] + df["eyeLookUpRight"]) / 2
df["vertical_down"] = (df["eyeLookDownLeft"] + df["eyeLookDownRight"]) / 2

df["blink_signal"] = (df["eyeBlinkLeft"] + df["eyeBlinkRight"]) / 2

df["eye_disagreement"] = (df["left_h"] - df["right_h"]).abs()


# ============================================================
# HEAD POSE FROM THE FACIAL TRANSFORMATION MATRIX
# ============================================================

have_pose = all(
    f"transform_{r}_{c}" in df.columns
    for r in range(3) for c in range(3)
)

if have_pose:

    r02 = df["transform_0_2"].to_numpy(dtype=float)
    r22 = df["transform_2_2"].to_numpy(dtype=float)
    r12 = df["transform_1_2"].to_numpy(dtype=float)

    # NOTE: signs depend on conventions. Only the DEVIATION from the
    # person's own median pose is used, so the sign does not matter here.
    df["yaw_deg"] = np.degrees(np.arctan2(r02, r22))
    df["pitch_deg"] = np.degrees(np.arcsin(np.clip(-r12, -1.0, 1.0)))

    df.loc[~valid, ["yaw_deg", "pitch_deg"]] = np.nan

else:

    print("WARNING: transform columns not found, head pose gating disabled.")
    df["yaw_deg"] = np.nan
    df["pitch_deg"] = np.nan


# ============================================================
# SMOOTHING (median, centered)
# ============================================================

for feature in [
    "horizontal_gaze",
    "vertical_up",
    "vertical_down",
    "eye_disagreement",
    "yaw_deg",
    "pitch_deg",
]:
    df[feature + "_smooth"] = median_smooth(df[feature], WINDOW)

# Blinks are short, so use a lighter 3-frame median for them.
df["blink_signal_smooth"] = median_smooth(df["blink_signal"], 3)


# ============================================================
# BLINK DETECTION (adaptive baseline)
# ============================================================

# Recovery-aware blink and long-closure experiment.
# Eye landmarks are aligned with blendshape rows by row order.
EYE_LANDMARKS_CSV = os.environ.get(
    "COMMIO_EYE_LANDMARKS_CSV",
    "data/gaze_test_eye_landmarks.csv"
)
eye_df = pd.read_csv(EYE_LANDMARKS_CSV)

if len(eye_df) != len(df):
    raise ValueError(
        f"Row-count mismatch: blendshapes={len(df)}, "
        f"eye landmarks={len(eye_df)}"
    )

left_open = pd.to_numeric(
    eye_df["left_eye_opening"], errors="coerce"
).to_numpy(dtype=float)
right_open = pd.to_numeric(
    eye_df["right_eye_opening"], errors="coerce"
).to_numpy(dtype=float)

EYE_OPEN_CUTOFF = 0.10
RECOVERY_FRAMES = 3

blink_values = df["blink_signal_smooth"].to_numpy(dtype=float)
blink_baseline = (
    float(np.nanpercentile(blink_values[valid], 20))
    if valid.any() else 0.0
)
blink_rise = blink_values - blink_baseline
candidate = valid & (blink_rise >= BLINK_RISE_THRESHOLD)

# A frame is considered potentially closed if either eye is below
# the provisional cutoff. Recovery requires BOTH eyes to be open.
eye_closed = (
    ~np.isfinite(left_open)
    | ~np.isfinite(right_open)
    | (left_open < EYE_OPEN_CUTOFF)
    | (right_open < EYE_OPEN_CUTOFF)
)
both_open = (
    np.isfinite(left_open)
    & np.isfinite(right_open)
    & (left_open >= EYE_OPEN_CUTOFF)
    & (right_open >= EYE_OPEN_CUTOFF)
)

blink_events = []
blink_event_mask = np.zeros(n, dtype=bool)
long_closure_mask = np.zeros(n, dtype=bool)


def record_eye_closure(closure_start, closure_end):
    """Record a closure using an inclusive start and exclusive end."""
    if closure_end <= closure_start:
        return

    duration = (closure_end - closure_start) * dt
    peak = float(np.nanmax(blink_rise[closure_start:closure_end]))

    if duration > MAX_BLINK_DURATION:
        long_closure_mask[closure_start:closure_end] = True
    elif duration >= MIN_BLINK_DURATION and peak >= MIN_BLINK_PEAK:
        blink_event_mask[closure_start:closure_end] = True
        blink_events.append({
            "start": float(t[closure_start]),
            "end": float(t[closure_end - 1]),
            "duration": float(duration),
            "peak_rise": peak
        })


for start, end in bool_runs(candidate):
    candidate_duration = (t[end] - t[start]) + dt
    peak = float(np.nanmax(blink_rise[start:end + 1]))

    # Preserve the original behavior for short blink candidates.
    if candidate_duration <= MAX_BLINK_DURATION:
        if (
            candidate_duration >= MIN_BLINK_DURATION
            and peak >= MIN_BLINK_PEAK
        ):
            blink_events.append({
                "start": float(t[start]),
                "end": float(t[end]),
                "duration": float(candidate_duration),
                "peak_rise": peak
            })
            blink_event_mask[start:end + 1] = True
        continue

    # For a long blink-signal run, find actual eye-closure episodes.
    # A short reopening of 1?2 frames does not end the episode.
    closure_start = None
    open_start = None

    # Look a few frames beyond the blink-signal run so recovery
    # can be confirmed even when the final open frames fall outside it.
    scan_end = min(n - 1, end + RECOVERY_FRAMES - 1)

    for idx in range(start, scan_end + 1):
        if closure_start is None:
            # Do not start a new closure outside the original candidate.
            if idx > end:
                break
            if eye_closed[idx]:
                closure_start = idx
            continue

        if both_open[idx]:
            if open_start is None:
                open_start = idx

            if idx - open_start + 1 >= RECOVERY_FRAMES:
                record_eye_closure(closure_start, open_start)
                closure_start = None
                open_start = None
                break
        else:
            open_start = None

    if closure_start is not None:
        record_eye_closure(closure_start, end + 1)


df["blink_event"] = blink_event_mask

margin_frames = max(1, int(round(BLINK_MARGIN_SECONDS / dt)))
blink_zone = np.convolve(
    blink_event_mask.astype(int),
    np.ones(2 * margin_frames + 1, dtype=int),
    mode="same"
) > 0

# Confirmed open-eye runs may pass through the normal gaze classifier,
# rather than being forced into HOLD/UNCERTAIN by the blink margin.
confirmed_open_mask = np.zeros(n, dtype=bool)
for open_start, open_end in bool_runs(both_open):
    if open_end - open_start + 1 >= RECOVERY_FRAMES:
        confirmed_open_mask[open_start:open_end + 1] = True

# Never override frames explicitly detected as part of a blink event.
usable_blink_zone = blink_zone & (
    ~confirmed_open_mask | blink_event_mask
)

print()
print("RECOVERY-AWARE EXPERIMENT")
print(f"  Eye landmarks: {EYE_LANDMARKS_CSV}")
print(f"  Eye-opening cutoff: {EYE_OPEN_CUTOFF:.2f}")
print(f"  Recovery requirement: {RECOVERY_FRAMES} consecutive frames")
print(f"  Long-closure frames: {int(long_closure_mask.sum())}")
print(f"  Blink-event frames: {int(blink_event_mask.sum())}")


# ============================================================
# PER-VIDEO CALIBRATION
# ============================================================
# The most common stable, open-eye pattern is used as the clip's camera
# baseline. This avoids letting a minority of look-away events shift the
# baseline, while adapting to each recording's face and camera geometry.

clean = valid & ~blink_zone & ~long_closure_mask

h = df["horizontal_gaze_smooth"].to_numpy(dtype=float)
up = df["vertical_up_smooth"].to_numpy(dtype=float)
down = df["vertical_down_smooth"].to_numpy(dtype=float)
yaw = df["yaw_deg_smooth"].to_numpy(dtype=float)
pitch = df["pitch_deg_smooth"].to_numpy(dtype=float)
disagreement = df["eye_disagreement_smooth"].to_numpy(dtype=float)

calibration_features = [h, up, down]
if have_pose:
    calibration_features.extend([yaw, pitch])
calibration_features = np.column_stack(calibration_features)
calibration_eligible = clean & (disagreement <= EYE_DISAGREEMENT_MAX)
if calibration_eligible.sum() < 20:
    calibration_eligible = clean
calibration_mask, calibration_support, used_dominant_mode = dominant_calibration_mask(
    calibration_features, calibration_eligible, dt
)
if not used_dominant_mode:
    print("WARNING: stable calibration pattern was weak; using the clean-frame median.")

h_base = robust_median(h, calibration_mask)
up_base = robust_median(up, calibration_mask)
down_base = robust_median(down, calibration_mask)
yaw_base = robust_median(yaw, calibration_mask)
pitch_base = robust_median(pitch, calibration_mask)
if calibration_mask.sum() < 20:
    raise ValueError("Not enough clean, open-eye frames to calibrate gaze.")

print()
print("Per-video calibration (dominant stable gaze pattern):")
print(f"  mode support={calibration_support:.1%} of clean frames")
print(f"  horizontal={h_base:+.3f}  up={up_base:.3f}  down={down_base:.3f}")
print(f"  yaw={yaw_base:+.1f} deg  pitch={pitch_base:+.1f} deg  blink={blink_baseline:.3f}")

h_dev_original = h - h_base
yaw_dev = yaw - yaw_base
yaw_slope = robust_linear_slope(yaw, h, calibration_mask) if have_pose else 0.0
h_yaw_component = yaw_slope * yaw_dev
h_dev = h_dev_original - h_yaw_component

up_dev = up - up_base
down_dev = down - down_base
pitch_dev = pitch - pitch_base

left_threshold = max(LEFT_THRESHOLD, 3.0 * robust_spread(h_dev, calibration_mask))
right_threshold = max(RIGHT_THRESHOLD, 3.0 * robust_spread(h_dev, calibration_mask))
up_threshold = max(UP_THRESHOLD, 3.0 * robust_spread(up_dev, calibration_mask))
down_threshold = max(DOWN_THRESHOLD, 3.0 * robust_spread(down_dev, calibration_mask))

print(f"  yaw compensation slope={yaw_slope:+.4f} blendshape/degree")
print(
    "  adaptive thresholds: "
    f"left={left_threshold:.3f} right={right_threshold:.3f} "
    f"up={up_threshold:.3f} down={down_threshold:.3f}"
)

df["calibration_mode_support"] = calibration_support
df["calibration_used_dominant_mode"] = used_dominant_mode
df["yaw_compensation_slope"] = yaw_slope
df["h_dev_original"] = h_dev_original
df["h_yaw_component"] = h_yaw_component
df["h_dev_compensated"] = h_dev

df["h_dev"] = h_dev
df["up_dev"] = up_dev
df["down_dev"] = down_dev
df["yaw_dev"] = yaw_dev
df["pitch_dev"] = pitch_dev


# ============================================================
# FRAME-LEVEL CLASSIFICATION
# ============================================================
# Later assignments override earlier ones (lowest -> highest priority).

raw = np.full(n, "CAMERA", dtype=object)

with np.errstate(invalid="ignore"):

    # Eye-in-head direction
    raw[down_dev >= down_threshold] = "DOWN"
    raw[up_dev >= up_threshold] = "UP"
    raw[h_dev <= -right_threshold] = "RIGHT"
    raw[h_dev >= left_threshold] = "LEFT"

    # Head turned away from camera
    if have_pose:
        head_off = (
            (np.abs(yaw_dev) > YAW_LIMIT_DEG)
            | (np.abs(pitch_dev) > PITCH_LIMIT_DEG)
        )
        raw[head_off] = "HEAD"

    # Eyes disagree -> signal unreliable (glare / occlusion)
    raw[disagreement > EYE_DISAGREEMENT_MAX] = "UNCERTAIN"

    # Eyes closed for a long time
    raw[long_closure_mask] = "UNCERTAIN"

    # Around blinks: hold previous state instead of trusting the eyelid
    raw[usable_blink_zone] = "HOLD"

    # No face
    raw[~valid] = "UNKNOWN"



# Fill blink frames using the previous reliable label.
# At the beginning of a video, use the next reliable label instead.
held = pd.Series(raw).replace("HOLD", np.nan)
held = held.ffill().bfill().fillna("UNCERTAIN")

labels = held.to_numpy(dtype=object).copy()

# Keep the direction output, but do not show unreliable frames as directions.
df["gaze_direction"] = held.where(held != "UNCERTAIN")

# ============================================================
# TEMPORAL LOGIC
# ============================================================

DIRECTIONS = {"LEFT", "RIGHT", "UP", "DOWN", "HEAD"}

# Do not let blink frames count as evidence of a look-away.
# Their labels are still held for continuity, but they are excluded
# when confirming the duration of each look-away event.
event_labels = labels.copy()
event_labels[usable_blink_zone | ~valid | long_closure_mask] = "UNCERTAIN"

# Merge only very short gaps between matching look-away directions.
runs = find_runs(event_labels)

for k in range(1, len(runs) - 1):
    prev_run, this_run, next_run = runs[k - 1], runs[k], runs[k + 1]

    if (
        prev_run[2] == next_run[2]
        and prev_run[2] in DIRECTIONS
        and this_run[2] in ("CAMERA", "UNCERTAIN")
    ):
        gap = (t[this_run[1]] - t[this_run[0]]) + dt

        if gap <= MAX_GAP_DURATION:
            event_labels[this_run[0]:this_run[1] + 1] = prev_run[2]

# Confirm look-aways using only reliable, non-blink observations.
state = np.full(n, "CAMERA", dtype=object)

for start, end, label in find_runs(event_labels):
    if label in DIRECTIONS:
        duration = (t[end] - t[start]) + dt

        if duration >= MIN_LOOK_AWAY_DURATION:
            state[start:end + 1] = "LOOK_AWAY_" + label
        else:
            state[start:end + 1] = "UNCERTAIN"

    elif label in ("UNKNOWN", "UNCERTAIN"):
        state[start:end + 1] = "UNCERTAIN"

    else:
        state[start:end + 1] = "CAMERA"

# Never report a look-away during a blink or invalid face frame.
state[usable_blink_zone | ~valid | long_closure_mask] = "UNCERTAIN"

df["gaze_state"] = state



# ============================================================
# SAVE OUTPUT
# ============================================================

output_dir = os.path.dirname(OUTPUT_CSV)

if output_dir:
    os.makedirs(output_dir, exist_ok=True)

df.to_csv(OUTPUT_CSV, index=False)


# ============================================================
# PRINT SUMMARY
# ============================================================

print()
print("=" * 70)
print("GAZE + BLINK ANALYSIS")
print("=" * 70)

print()
print("Gaze states:")
print(df["gaze_state"].value_counts())

print()
print("Blink events detected:")
print(len(blink_events))

print()
print("=" * 70)
print("BLINK EVENTS")
print("=" * 70)

if not blink_events:

    print("No blink events detected.")

else:

    for number, event in enumerate(blink_events, start=1):

        print(
            f"{number}. "
            f"{event['start']:.2f}s - "
            f"{event['end']:.2f}s "
            f"duration={event['duration']:.2f}s "
            f"peak_rise={event['peak_rise']:.3f}"
        )

print()
print("=" * 70)
print("LOOK-AWAY EVENTS")
print("=" * 70)

lookaway_events = []

for start, end, label in find_runs(state):

    if str(label).startswith("LOOK_AWAY_"):

        lookaway_events.append({
            "direction": label.replace("LOOK_AWAY_", ""),
            "start": float(t[start]),
            "end": float(t[end]),
        })

if not lookaway_events:

    print("No meaningful look-away events detected.")

else:

    for number, event in enumerate(lookaway_events, start=1):

        duration = event["end"] - event["start"]

        print(
            f"{number}. "
            f"{event['direction']:<5} "
            f"{event['start']:.2f}s - "
            f"{event['end']:.2f}s "
            f"duration={duration:.2f}s"
        )

print()
print("=" * 70)
print(f"Saved: {OUTPUT_CSV}")
print("=" * 70)
