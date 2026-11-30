
import os
import numpy as np
import pandas as pd


# ============================================================
# SETTINGS
# ============================================================

INPUT_CSV = os.getenv(
    "COMMIO_INPUT_CSV",
    "data/gaze_test_blendshapes.csv"
)

OUTPUT_CSV = os.getenv(
    "COMMIO_EXPRESSION_OUTPUT_CSV",
    "data/facial_expression_analysis.csv"
)

# More sensitive expression detection
MIN_EVENT_DURATION = 0.15
MAX_GAP = 0.12
#THRESHOLD_PERCENTILE = 88

SMILE_THRESHOLD_PERCENTILE = 95
BROW_THRESHOLD_PERCENTILE = 90

# Minimum signal levels to filter tiny fluctuations
MIN_SIGNAL_THRESHOLD = 0.05

# Activity-score scaling
ACTIVITY_SCALE_PERCENTILE = 75
MIN_ACTIVITY_SCALE = 0.08

# Shorter smoothing preserves brief movements
SMOOTHING_WINDOW = 3


# ============================================================
# LOAD DATA
# ============================================================

print("Loading blendshape data...")

df = pd.read_csv(INPUT_CSV)

print(f"Frames: {len(df)}")

if df.empty:
    raise ValueError("Input CSV contains no frames.")


# ============================================================
# TIMESTAMP
# ============================================================

if "timestamp" in df.columns:
    timestamps = pd.to_numeric(
        df["timestamp"], errors="coerce"
    ).to_numpy(dtype=float)

    if not np.all(np.isfinite(timestamps)):
        timestamps = np.arange(len(df)) / 30.0
else:
    timestamps = np.arange(len(df)) / 30.0


# ============================================================
# FACE DETECTION
# ============================================================

if "face_detected" in df.columns:
    face_detected = (
        df["face_detected"]
        .fillna(False)
        .astype(bool)
        .to_numpy()
    )
else:
    face_detected = np.ones(len(df), dtype=bool)

print(f"Frames with detected face: {face_detected.sum()}")

if not face_detected.any():
    raise ValueError("No frames with a detected face.")


# ============================================================
# HELPER FUNCTIONS
# ============================================================

def get_column(name):
    """Return a numeric blendshape column."""
    if name in df.columns:
        return (
            pd.to_numeric(df[name], errors="coerce")
            .fillna(0)
            .to_numpy(dtype=float)
        )

    print(f"Warning: {name} not found; using zeros.")
    return np.zeros(len(df), dtype=float)


def smooth(values, window=SMOOTHING_WINDOW):
    """Median smoothing with less loss of brief movements."""
    return (
        pd.Series(values)
        .rolling(window=window, center=True, min_periods=1)
        .median()
        .to_numpy()
    )


def get_threshold(signal, percentile):
    """Calculate a sensitive, noise-resistant threshold."""
    valid = signal[face_detected]

    if len(valid) == 0:
        return MIN_SIGNAL_THRESHOLD

    return max(
        float(np.percentile(valid, percentile)),
        MIN_SIGNAL_THRESHOLD
    )



def fill_short_gaps(active, timestamps):
    """Fill brief inactive gaps between detected movements."""
    active = active.copy()
    indices = np.flatnonzero(active)

    for i in range(len(indices) - 1):
        current = indices[i]
        following = indices[i + 1]

        # Only fill gaps that contain inactive frames.
        if following - current > 1:
            gap_duration = (
                timestamps[following] - timestamps[current]
            )

            if gap_duration <= MAX_GAP:
                active[current:following + 1] = True

    return active


def find_events(signal, timestamps, face_detected, threshold):
    """Convert active frames into timed expression events."""
    active = (signal >= threshold) & face_detected
    active = fill_short_gaps(active, timestamps)

    indices = np.flatnonzero(active)
    events = []

    if len(indices) == 0:
        return events

    start = previous = indices[0]

    for index in indices[1:]:
        if index - previous > 1:
            end = previous

            duration = timestamps[end] - timestamps[start]

            if duration >= MIN_EVENT_DURATION:
                events.append({
                    "start_time": float(timestamps[start]),
                    "end_time": float(timestamps[end]),
                    "duration": float(duration),
                    "peak": float(np.max(signal[start:end + 1]))
                })

            start = index

        previous = index

    # Final event
    end = previous
    duration = timestamps[end] - timestamps[start]

    if duration >= MIN_EVENT_DURATION:
        events.append({
            "start_time": float(timestamps[start]),
            "end_time": float(timestamps[end]),
            "duration": float(duration),
            "peak": float(np.max(signal[start:end + 1]))
        })

    return events


def calculate_activity(signal):
    """
    Scale activity relative to the person's signal distribution.
    This is an activity score, not a probability or emotion score.
    """
    valid = signal[face_detected]

    if len(valid) == 0:
        return np.zeros(len(signal))

    scale = max(
        float(np.percentile(valid, ACTIVITY_SCALE_PERCENTILE)),
        MIN_ACTIVITY_SCALE
    )

    # Nonlinear scaling makes subtle movements more visible.
    activity = np.clip(signal / scale, 0, 2)

    activity[~face_detected] = 0

    return activity


# ============================================================
# SMILE ACTIVITY
# ============================================================

smile_left = get_column("mouthSmileLeft")
smile_right = get_column("mouthSmileRight")

# Preserve overall smile intensity while being more sensitive
# to a smile that is stronger on one side.
smile_mean = (smile_left + smile_right) / 2
smile_max = np.maximum(smile_left, smile_right)

smile = 0.90 * smile_mean + 0.10 * smile_max
smile = smooth(smile, window=5).copy()
smile[~face_detected] = 0


# ============================================================
# EYEBROW ACTIVITY
# ============================================================

brow_inner = get_column("browInnerUp")
brow_outer_left = get_column("browOuterUpLeft")
brow_outer_right = get_column("browOuterUpRight")

brow_outer_mean = (
    brow_outer_left + brow_outer_right
) / 2

brow_outer_max = np.maximum(
    brow_outer_left, brow_outer_right
)

# Keep inner-brow activity and give localized outer-brow
# movement more influence than a simple three-way average.
brow_raise = (
    0.50 * brow_inner
    + 0.30 * brow_outer_mean
    + 0.20 * brow_outer_max
)

brow_raise = smooth(brow_raise).copy()
brow_raise[~face_detected] = 0


# ============================================================
# EVENT DETECTION
# ============================================================

print("\nDetecting facial expression events...")

smile_threshold = get_threshold(
    smile, SMILE_THRESHOLD_PERCENTILE
)

brow_threshold = get_threshold(
    brow_raise, BROW_THRESHOLD_PERCENTILE
)

smile_events = find_events(
    smile, timestamps, face_detected, smile_threshold
)

brow_events = find_events(
    brow_raise, timestamps, face_detected, brow_threshold
)

smile_active = (smile >= smile_threshold) & face_detected
brow_raise_active = (brow_raise >= brow_threshold) & face_detected


# ============================================================
# ACTIVITY SCORES
# ============================================================

smile_activity = calculate_activity(smile)
brow_activity = calculate_activity(brow_raise)

facial_expressiveness = (
    smile_activity + brow_activity
) / 2

facial_expressiveness[~face_detected] = 0


# ============================================================
# OUTPUT DATAFRAME
# ============================================================

output = pd.DataFrame({
    "frame": (
        df["frame"].to_numpy()
        if "frame" in df.columns
        else np.arange(len(df))
    ),
    "timestamp": timestamps,
    "face_detected": face_detected,

    "smile": smile,
    "brow_raise": brow_raise,

    "smile_active": smile_active,
    "brow_raise_active": brow_raise_active,

    "smile_activity": smile_activity,
    "brow_activity": brow_activity,
    "facial_expressiveness": facial_expressiveness
})


# ============================================================
# SAVE
# ============================================================

output_dir = os.path.dirname(OUTPUT_CSV)

if output_dir:
    os.makedirs(output_dir, exist_ok=True)

output.to_csv(OUTPUT_CSV, index=False)


# ============================================================
# PRINT RESULTS
# ============================================================

print("\n" + "=" * 60)
print("COMMIO FACIAL EXPRESSION ANALYSIS")
print("=" * 60)

print("\nThresholds:")
print(f"  Smile:      {smile_threshold:.3f}")
print(f"  Brow raise: {brow_threshold:.3f}")

print("\nSmile:")
print(f"  Events: {len(smile_events)}")
print(f"  Mean signal: {smile[face_detected].mean():.3f}")
print(f"  Active frames: {smile_active.sum()}")

for event in smile_events:
    print(
        f"  {event['start_time']:.2f}s - "
        f"{event['end_time']:.2f}s "
        f"({event['duration']:.2f}s), "
        f"peak={event['peak']:.3f}"
    )

print("\nEyebrow raise:")
print(f"  Events: {len(brow_events)}")
print(f"  Mean signal: {brow_raise[face_detected].mean():.3f}")
print(f"  Active frames: {brow_raise_active.sum()}")

for event in brow_events:
    print(
        f"  {event['start_time']:.2f}s - "
        f"{event['end_time']:.2f}s "
        f"({event['duration']:.2f}s), "
        f"peak={event['peak']:.3f}"
    )

print("\nActivity scores:")
print(f"  Smile activity mean: {smile_activity[face_detected].mean():.3f}")
print(f"  Brow activity mean: {brow_activity[face_detected].mean():.3f}")
print(
    "  Facial expressiveness mean: "
    f"{facial_expressiveness[face_detected].mean():.3f}"
)

print(f"\nSaved: {OUTPUT_CSV}")
print("=" * 60)
