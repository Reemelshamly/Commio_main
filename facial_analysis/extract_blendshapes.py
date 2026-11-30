import csv
import os
import sys

import cv2
import mediapipe as mp


# ============================================================
# FILE PATHS
# ============================================================

model_path = "models/face_landmarker.task"

video_path = os.environ.get(
    "COMMIO_VIDEO_PATH",
    "videos/gaze_test.mp4"
)

output_csv = os.environ.get(
    "COMMIO_OUTPUT_CSV",
    "data/gaze_test_blendshapes.csv"
)

eye_output_csv = os.environ.get(
    "COMMIO_EYE_OUTPUT_CSV",
    ""
)

# MediaPipe Face Mesh landmark indices for eyelid contours (for eye openings)
EYE_PAIRS = {
    "left": [(159, 145), (158, 153), (157, 154)],
    "right": [(386, 374), (385, 380), (384, 381)],
}


def _landmark_distance(a, b):
    return ((a.x - b.x) ** 2 + (a.y - b.y) ** 2) ** 0.5


def _calc_eye_opening(landmarks, pairs, width_pair):
    vertical = sum(
        _landmark_distance(landmarks[upper], landmarks[lower])
        for upper, lower in pairs
    ) / len(pairs)
    width = _landmark_distance(landmarks[width_pair[0]], landmarks[width_pair[1]])
    return vertical / width if width > 0 else float("nan")

# Optional contrast enhancement before detection (helps in dim / uneven
# lighting, which is common with glasses). Enable with COMMIO_CLAHE=1.
USE_CLAHE = os.environ.get("COMMIO_CLAHE", "0") == "1"
FALLBACK_CROP_SCALE = 0.2


# ============================================================
# CREATE OUTPUT DIRECTORY
# ============================================================

output_dir = os.path.dirname(output_csv)

if output_dir:
    os.makedirs(output_dir, exist_ok=True)


# ============================================================
# MEDIAPIPE SETUP
# ============================================================

BaseOptions = mp.tasks.BaseOptions
FaceLandmarker = mp.tasks.vision.FaceLandmarker
FaceLandmarkerOptions = mp.tasks.vision.FaceLandmarkerOptions
VisionRunningMode = mp.tasks.vision.RunningMode


options = FaceLandmarkerOptions(
    base_options=BaseOptions(
        model_asset_path=model_path
    ),
    running_mode=VisionRunningMode.VIDEO,
    num_faces=1,
    output_face_blendshapes=True,
    output_facial_transformation_matrixes=True
)

fallback_options = FaceLandmarkerOptions(
    base_options=BaseOptions(
        model_asset_path=model_path
    ),
    running_mode=VisionRunningMode.IMAGE,
    num_faces=1,
    output_face_blendshapes=True,
    output_facial_transformation_matrixes=True
)


# ============================================================
# OPEN VIDEO
# ============================================================

print("Opening video...", flush=True)

cap = cv2.VideoCapture(video_path)

if not cap.isOpened():

    print(f"ERROR: Could not open video: {video_path}", flush=True)
    sys.exit(1)


fps = cap.get(cv2.CAP_PROP_FPS)

frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

print(f"FPS: {fps}", flush=True)
print(f"Frames: {frame_count}", flush=True)
print(f"CLAHE preprocessing: {'on' if USE_CLAHE else 'off'}", flush=True)


if fps <= 0:

    print("ERROR: Could not determine video FPS.", flush=True)
    cap.release()
    sys.exit(1)


if frame_count <= 0:

    print(
        "WARNING: Video frame count could not be determined.",
        flush=True
    )


clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)) if USE_CLAHE else None


# ============================================================
# RUN FACE LANDMARKER
# ============================================================
# Rows are buffered and written at the end. The previous version built the
# CSV header from the FIRST frame only, so if the first frame had no face
# (no blendshape columns), later rows with extra columns would crash the
# writer or lose data.

print("Starting MediaPipe...", flush=True)

rows = []
eye_rows = []
fieldnames = []
seen_fields = set()

last_timestamp_ms = -1


with (
    FaceLandmarker.create_from_options(options) as landmarker,
    FaceLandmarker.create_from_options(fallback_options) as fallback_landmarker,
):

    frame_number = 0

    while True:

        ret, frame = cap.read()

        if not ret:
            break

        frame_number += 1


        # ----------------------------------------------------
        # Timestamp (must be strictly increasing for MediaPipe)
        # ----------------------------------------------------

        timestamp = frame_number / fps

        timestamp_ms = int(timestamp * 1000)

        if timestamp_ms <= last_timestamp_ms:
            timestamp_ms = last_timestamp_ms + 1

        last_timestamp_ms = timestamp_ms


        # ----------------------------------------------------
        # Brightness / black screen
        # ----------------------------------------------------

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        mean_brightness = float(gray.mean())

        dark_pixel_ratio = float((gray < 20).mean())

        black_screen = (
            mean_brightness < 20
            and dark_pixel_ratio > 0.95
        )


        # ----------------------------------------------------
        # Optional CLAHE on the luminance channel
        # ----------------------------------------------------

        if clahe is not None:

            lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
            l_channel, a_channel, b_channel = cv2.split(lab)
            l_channel = clahe.apply(l_channel)
            frame = cv2.cvtColor(
                cv2.merge((l_channel, a_channel, b_channel)),
                cv2.COLOR_LAB2BGR
            )


        # ----------------------------------------------------
        # Detect
        # ----------------------------------------------------

        rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

        mp_image = mp.Image(
            image_format=mp.ImageFormat.SRGB,
            data=rgb_frame
        )

        results = landmarker.detect_for_video(
            mp_image,
            timestamp_ms
        )

        if not results.face_landmarks:
            height, width = frame.shape[:2]
            crop_width = max(1, int(width * FALLBACK_CROP_SCALE))
            crop_height = max(1, int(height * FALLBACK_CROP_SCALE))
            left = (width - crop_width) // 2
            top = (height - crop_height) // 2
            face_crop = cv2.resize(
                frame[top:top + crop_height, left:left + crop_width],
                (width, height),
                interpolation=cv2.INTER_CUBIC,
            )
            fallback_image = mp.Image(
                image_format=mp.ImageFormat.SRGB,
                data=cv2.cvtColor(face_crop, cv2.COLOR_BGR2RGB)
            )
            fallback_results = fallback_landmarker.detect(fallback_image)
            if fallback_results.face_landmarks:
                results = fallback_results


        # ----------------------------------------------------
        # Row for every frame
        # ----------------------------------------------------

        row = {
            "frame": frame_number,
            "timestamp": timestamp,
            "face_detected": False,
            "black_screen": black_screen,
            "mean_brightness": mean_brightness,
            "dark_pixel_ratio": dark_pixel_ratio
        }


        if results.face_landmarks:

            row["face_detected"] = True

        if results.face_blendshapes:
            for category in results.face_blendshapes[0]:

                row[category.category_name] = category.score


        if results.facial_transformation_matrixes:

            matrix = results.facial_transformation_matrixes[0]

            for r in range(4):
                for c in range(4):
                    row[f"transform_{r}_{c}"] = float(matrix[r, c])


        for key in row:

            if key not in seen_fields:
                seen_fields.add(key)
                fieldnames.append(key)


        rows.append(row)

        if eye_output_csv:
            eye_row = {
                "frame": frame_number,
                "timestamp": timestamp,
                "face_detected": False,
                "left_eye_opening": float("nan"),
                "right_eye_opening": float("nan"),
            }
            if results.face_landmarks:
                landmarks = results.face_landmarks[0]
                eye_row["face_detected"] = True
                eye_row["left_eye_opening"] = _calc_eye_opening(
                    landmarks, EYE_PAIRS["left"], (33, 133)
                )
                eye_row["right_eye_opening"] = _calc_eye_opening(
                    landmarks, EYE_PAIRS["right"], (362, 263)
                )
            eye_rows.append(eye_row)


        # ----------------------------------------------------
        # Progress
        # ----------------------------------------------------

        if frame_number % 30 == 0 or frame_number == frame_count:

            if frame_count > 0:

                percentage = frame_number / frame_count * 100

                print(
                    f"Processed {frame_number}/{frame_count} "
                    f"({percentage:.1f}%)",
                    flush=True
                )

            else:

                print(f"Processed {frame_number} frames", flush=True)


cap.release()


# ============================================================
# WRITE CSV
# ============================================================

if not rows:

    print("ERROR: No frames were read from the video.", flush=True)
    sys.exit(1)


with open(output_csv, mode="w", newline="", encoding="utf-8") as csv_file:

    writer = csv.DictWriter(
        csv_file,
        fieldnames=fieldnames,
        restval=""
    )

    writer.writeheader()
    writer.writerows(rows)


print("", flush=True)
print("Finished!", flush=True)
print(f"Blendshape data saved to: {output_csv}", flush=True)

if eye_output_csv and eye_rows:
    eye_output_dir = os.path.dirname(eye_output_csv)
    if eye_output_dir:
        os.makedirs(eye_output_dir, exist_ok=True)
    with open(eye_output_csv, mode="w", newline="", encoding="utf-8") as eye_file:
        eye_writer = csv.DictWriter(
            eye_file,
            fieldnames=["frame", "timestamp", "face_detected", "left_eye_opening", "right_eye_opening"],
            restval=""
        )
        eye_writer.writeheader()
        eye_writer.writerows(eye_rows)
    print(f"Eye landmark data saved to: {eye_output_csv}", flush=True)