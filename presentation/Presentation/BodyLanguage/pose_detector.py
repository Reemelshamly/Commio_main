import cv2
import mediapipe as mp
import json
import os

from mediapipe.tasks import python
from mediapipe.tasks.python import vision


class PoseDetector:

    def __init__(self, model_path):

        # MediaPipe base options
        base_options = python.BaseOptions(
            model_asset_path=model_path
        )

        # Configure Pose Landmarker
        options = vision.PoseLandmarkerOptions(
            base_options=base_options,

            # We are processing a video
            running_mode=vision.RunningMode.VIDEO,

            # Detect only one presenter
            num_poses=1,

            # Detection confidence
            min_pose_detection_confidence=0.5,

            # Pose presence confidence
            min_pose_presence_confidence=0.5,

            # Tracking confidence
            min_tracking_confidence=0.5,

            # We don't need segmentation yet
            output_segmentation_masks=False
        )

        # Create Pose Landmarker
        self.landmarker = (
            vision.PoseLandmarker.create_from_options(
                options
            )
        )

    def process_video(
        self,
        input_video,
        output_video,
        landmarks_file,
        progress_callback=None,
    ):

        """
        Process a presentation video.

        Input:
            input_video:
                Path to the original presentation video.

            output_video:
                Path where the optional debug video will be saved.

            landmarks_file:
                Path where detected landmarks will be saved.

            progress_callback:
                Optional callback receiving:

                    processed_frames,
                    total_frames

        Output:
            Dictionary containing processing statistics.
        """

        # ====================================================
        # OPEN VIDEO
        # ====================================================

        cap = cv2.VideoCapture(
            input_video
        )

        if not cap.isOpened():

            raise ValueError(
                f"Could not open video: {input_video}"
            )


        # ====================================================
        # VIDEO INFORMATION
        # ====================================================

        fps = cap.get(
            cv2.CAP_PROP_FPS
        )

        width = int(
            cap.get(
                cv2.CAP_PROP_FRAME_WIDTH
            )
        )

        height = int(
            cap.get(
                cv2.CAP_PROP_FRAME_HEIGHT
            )
        )


        # ====================================================
        # VALID FPS
        # ====================================================

        if fps <= 0:
            fps = 30


        # ====================================================
        # OPTIONAL DEBUG VIDEO
        # ====================================================

        out = None

        if output_video is not None:

            fourcc = cv2.VideoWriter_fourcc(
                *"mp4v"
            )

            out = cv2.VideoWriter(
                output_video,
                fourcc,
                fps,
                (width, height)
            )


        # ====================================================
        # STORAGE
        # ====================================================

        all_landmarks = []

        frame_number = 0
        detected_frames = 0

        total_frames = int(
            cap.get(
                cv2.CAP_PROP_FRAME_COUNT
            )
        )


        # ====================================================
        # PROGRESS INTERVAL
        # ====================================================

        # Update approximately 100 times for long videos.
        # For short videos, update more frequently so the
        # Streamlit progress feels smooth.

        if total_frames > 0:

            progress_interval = max(
                1,
                total_frames // 100
            )

        else:

            progress_interval = 30


        # ====================================================
        # RESIZE FOR INFERENCE
        # ====================================================

        scale = min(
            1.0,
            640 / max(
                width,
                height
            )
        )

        inference_size = (
            max(
                1,
                round(width * scale)
            ),
            max(
                1,
                round(height * scale)
            )
        )


        print(
            "Starting video processing..."
        )

        print()


        # ====================================================
        # FRAME LOOP
        # ====================================================

        while True:

            # ------------------------------------------------
            # READ FRAME
            # ------------------------------------------------

            success, frame = cap.read()

            if not success:
                break

            frame_number += 1


            # ------------------------------------------------
            # RESIZE FOR INFERENCE
            # ------------------------------------------------

            inference_frame = frame

            if scale < 1.0:

                inference_frame = cv2.resize(
                    frame,
                    inference_size,
                    interpolation=cv2.INTER_AREA
                )


            # ------------------------------------------------
            # BGR → RGB
            # ------------------------------------------------

            rgb_frame = cv2.cvtColor(
                inference_frame,
                cv2.COLOR_BGR2RGB
            )


            # ------------------------------------------------
            # MEDIA PIPE IMAGE
            # ------------------------------------------------

            mp_image = mp.Image(
                image_format=mp.ImageFormat.SRGB,
                data=rgb_frame
            )


            # ------------------------------------------------
            # TIMESTAMP
            # ------------------------------------------------

            timestamp_ms = int(
                (frame_number / fps) * 1000
            )


            # ------------------------------------------------
            # POSE DETECTION
            # ------------------------------------------------

            result = (
                self.landmarker.detect_for_video(
                    mp_image,
                    timestamp_ms
                )
            )


            # ------------------------------------------------
            # FRAME LANDMARK DATA
            # ------------------------------------------------

            frame_landmarks = {
                "frame": frame_number,
                "timestamp_ms": timestamp_ms,
                "landmarks": []
            }


            # ------------------------------------------------
            # CHECK POSE
            # ------------------------------------------------

            if result.pose_landmarks:

                detected_frames += 1

                # Use the first detected person
                pose = result.pose_landmarks[0]


                # Extract all 33 landmarks
                for landmark_id, landmark in enumerate(
                    pose
                ):

                    frame_landmarks[
                        "landmarks"
                    ].append({

                        "id": landmark_id,

                        "x": landmark.x,

                        "y": landmark.y,

                        "z": landmark.z,

                        "visibility":
                            landmark.visibility,

                        "presence":
                            landmark.presence
                    })


                # Draw only when debug output is enabled
                if out is not None:

                    self.draw_landmarks(
                        frame,
                        pose
                    )


            # ------------------------------------------------
            # SAVE FRAME DATA
            # ------------------------------------------------

            all_landmarks.append(
                frame_landmarks
            )


            # ------------------------------------------------
            # DEBUG VIDEO
            # ------------------------------------------------

            if out is not None:

                cv2.putText(
                    frame,
                    f"Frame: {frame_number}",
                    (20, 40),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    1,
                    (255, 255, 255),
                    2
                )

                out.write(frame)


            # =================================================
            # FRAME PROGRESS CALLBACK
            # =================================================

            if progress_callback is not None:

                should_update = (

                    frame_number == 1

                    or
                    frame_number % progress_interval == 0

                    or
                    (
                        total_frames > 0
                        and
                        frame_number == total_frames
                    )
                )

                if should_update:

                    progress_callback(
                        frame_number,
                        total_frames
                    )


        # ====================================================
        # RELEASE RESOURCES
        # ====================================================

        cap.release()

        if out is not None:
            out.release()

        self.landmarker.close()


        # ====================================================
        # SAVE LANDMARKS
        # ====================================================

        with open(
            landmarks_file,
            "w",
            encoding="utf-8"
        ) as file:

            json.dump(
                all_landmarks,
                file,
                separators=(",", ":")
            )


        # ====================================================
        # DETECTION RATE
        # ====================================================

        detection_percentage = 0

        if frame_number > 0:

            detection_percentage = (
                detected_frames /
                frame_number
            ) * 100


        # ====================================================
        # TERMINAL OUTPUT
        # ====================================================

        print()
        print(
            "Processing completed."
        )

        print(
            f"Total frames: "
            f"{frame_number}"
        )

        print(
            f"Frames with detected pose: "
            f"{detected_frames}"
        )

        print(
            f"Pose detection rate: "
            f"{detection_percentage:.2f}%"
        )


        # ====================================================
        # RETURN STATISTICS
        # ====================================================

        return {

            "total_frames":
                frame_number,

            "detected_frames":
                detected_frames,

            "detection_percentage":
                detection_percentage
        }


    # ========================================================
    # DRAW LANDMARKS
    # ========================================================

    def draw_landmarks(
        self,
        frame,
        landmarks
    ):

        """
        Draw the 33 pose landmarks
        and their connections.
        """

        height, width, _ = frame.shape


        # ----------------------------------------------------
        # MEDIA PIPE POSE CONNECTIONS
        # ----------------------------------------------------

        connections = [

            (11, 12),

            (11, 13),
            (13, 15),

            (12, 14),
            (14, 16),

            (11, 23),
            (12, 24),

            (23, 24),

            (23, 25),
            (25, 27),

            (24, 26),
            (26, 28),

            (15, 17),
            (15, 19),
            (15, 21),

            (16, 18),
            (16, 20),
            (16, 22),

            (27, 29),
            (29, 31),

            (28, 30),
            (30, 32)
        ]


        # ----------------------------------------------------
        # DRAW CONNECTIONS
        # ----------------------------------------------------

        for start_id, end_id in connections:

            start = landmarks[start_id]
            end = landmarks[end_id]


            start_x = int(
                start.x * width
            )

            start_y = int(
                start.y * height
            )


            end_x = int(
                end.x * width
            )

            end_y = int(
                end.y * height
            )


            cv2.line(
                frame,
                (start_x, start_y),
                (end_x, end_y),
                (255, 255, 255),
                2
            )


        # ----------------------------------------------------
        # DRAW LANDMARKS
        # ----------------------------------------------------

        for landmark in landmarks:

            x = int(
                landmark.x * width
            )

            y = int(
                landmark.y * height
            )

            cv2.circle(
                frame,
                (x, y),
                5,
                (255, 255, 255),
                -1
            )