import os

from BodyLanguage.pose_detector import PoseDetector


# ============================================================
# BASE FOLDER
# ============================================================

BASE_DIR = os.path.dirname(
    os.path.abspath(__file__)
)


# ============================================================
# FILE PATHS
# ============================================================

# Input presentation video
input_video = os.path.join(
    BASE_DIR,
    "Vids",
    "Test_video.mp4"
)


# MediaPipe model
model_path = os.path.join(
    BASE_DIR,
    "models",
    "pose_landmarker_full.task"
)


# Output debug video
output_video = os.path.join(
    BASE_DIR,
    "Vids",
    "pose_debug.mp4"
)


# Output landmarks
landmarks_file = os.path.join(
    BASE_DIR,
    "Vids",
    "landmarks.json"
)


# ============================================================
# CHECK FILES
# ============================================================

if not os.path.exists(input_video):

    raise FileNotFoundError(
        f"\nVideo not found:\n{input_video}\n"
    )


if not os.path.exists(model_path):

    raise FileNotFoundError(
        f"\nMediaPipe model not found:\n{model_path}\n"
    )


# ============================================================
# CREATE POSE DETECTOR
# ============================================================

print("Loading MediaPipe Pose Landmarker...")

detector = PoseDetector(
    model_path=model_path
)


# ============================================================
# PROCESS VIDEO
# ============================================================

results = detector.process_video(
    input_video=input_video,
    output_video=output_video,
    landmarks_file=landmarks_file
)


# ============================================================
# DISPLAY RESULTS
# ============================================================

print()
print("======================================")
print("        PRESENTATION ANALYSIS")
print("======================================")

print(
    f"Total frames: "
    f"{results['total_frames']}"
)

print(
    f"Detected frames: "
    f"{results['detected_frames']}"
)

print(
    f"Detection rate: "
    f"{results['detection_percentage']:.2f}%"
)

print("--------------------------------------")

print(
    "Debug video:"
)
print(output_video)

print()

print(
    "Landmarks file:"
)
print(landmarks_file)

print("======================================")