import os
import cv2
import pandas as pd
import mediapipe as mp

VIDEO_PATH = os.environ.get("COMMIO_VIDEO_PATH", "videos/gaze_test.mp4")
OUTPUT_CSV = os.environ.get(
    "COMMIO_EYE_OUTPUT_CSV",
    "data/gaze_test_eye_landmarks.csv",
)
MODEL_PATH = "models/face_landmarker.task"
FALLBACK_CROP_SCALE = 0.2

# MediaPipe Face Mesh landmark indices for the eyelid contours.
# Each pair is an approximate upper/lower eyelid point.
EYE_PAIRS = {
    "left": [(159, 145), (158, 153), (157, 154)],
    "right": [(386, 374), (385, 380), (384, 381)],
}

def distance(a, b):
    return ((a.x - b.x) ** 2 + (a.y - b.y) ** 2) ** 0.5

def eye_opening(landmarks, pairs, width_pair):
    # Average vertical eyelid separation, normalized by eye width.
    vertical = sum(
        distance(landmarks[upper], landmarks[lower])
        for upper, lower in pairs
    ) / len(pairs)

    width = distance(
        landmarks[width_pair[0]],
        landmarks[width_pair[1]]
    )

    return vertical / width if width > 0 else float("nan")

if not os.path.exists(VIDEO_PATH):
    raise FileNotFoundError(VIDEO_PATH)

if not os.path.exists(MODEL_PATH):
    raise FileNotFoundError(MODEL_PATH)

os.makedirs(os.path.dirname(OUTPUT_CSV), exist_ok=True)

cap = cv2.VideoCapture(VIDEO_PATH)
fps = cap.get(cv2.CAP_PROP_FPS)

options = mp.tasks.vision.FaceLandmarkerOptions(
    base_options=mp.tasks.BaseOptions(model_asset_path=MODEL_PATH),
    running_mode=mp.tasks.vision.RunningMode.VIDEO,
    num_faces=1,
    output_face_blendshapes=True,
    output_facial_transformation_matrixes=True,
)

fallback_options = mp.tasks.vision.FaceLandmarkerOptions(
    base_options=mp.tasks.BaseOptions(model_asset_path=MODEL_PATH),
    running_mode=mp.tasks.vision.RunningMode.IMAGE,
    num_faces=1,
    output_face_blendshapes=True,
    output_facial_transformation_matrixes=True,
)

rows = []
frame_number = 0

with (
    mp.tasks.vision.FaceLandmarker.create_from_options(options) as landmarker,
    mp.tasks.vision.FaceLandmarker.create_from_options(fallback_options) as fallback_landmarker,
):
    while True:
        ok, frame = cap.read()
        if not ok:
            break

        timestamp = frame_number / fps if fps > 0 else 0
        timestamp_ms = round(timestamp * 1000)

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        image = mp.Image(
            image_format=mp.ImageFormat.SRGB,
            data=rgb
        )

        result = landmarker.detect_for_video(image, timestamp_ms)

        if not result.face_landmarks:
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
                data=cv2.cvtColor(face_crop, cv2.COLOR_BGR2RGB),
            )
            fallback_result = fallback_landmarker.detect(fallback_image)
            if fallback_result.face_landmarks:
                result = fallback_result

        row = {
            "frame": frame_number,
            "timestamp": timestamp,
            "face_detected": False,
            "left_eye_opening": float("nan"),
            "right_eye_opening": float("nan"),
        }

        if result.face_landmarks:
            landmarks = result.face_landmarks[0]
            row["face_detected"] = True

            # Eye-corner indices normalize opening for eye size.
            row["left_eye_opening"] = eye_opening(
                landmarks, EYE_PAIRS["left"], (33, 133)
            )
            row["right_eye_opening"] = eye_opening(
                landmarks, EYE_PAIRS["right"], (362, 263)
            )

        rows.append(row)
        frame_number += 1

        if frame_number % 300 == 0:
            print(f"Processed {frame_number} frames")

cap.release()

df = pd.DataFrame(rows)
df.to_csv(OUTPUT_CSV, index=False)

print("\nExtraction complete.")
print(f"Frames: {len(df)}")
print(f"Faces detected: {int(df['face_detected'].sum())}")
print(f"Saved: {OUTPUT_CSV}")
print("\nEye-opening summary:")
print(df[["left_eye_opening", "right_eye_opening"]].describe().round(4))
