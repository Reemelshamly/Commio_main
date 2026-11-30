import json
import math
import subprocess
import sys
from pathlib import Path
import time

from BodyLanguage.llm_coach import load_feedback
from BodyLanguage.pose_detector import PoseDetector

# Ensure UTF-8 output on Windows (avoids charmap errors for ✓ etc.)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")


# ============================================================
# PATHS
# ============================================================

BASE_DIR = Path(__file__).resolve().parent

BODY_LANGUAGE_DIR = BASE_DIR / "BodyLanguage"
VIDS_DIR = BASE_DIR / "Vids"

# Shared analysis output paths
LANDMARKS_FILE = VIDS_DIR / "landmarks.json"

POSTURE_FILE = VIDS_DIR / "posture_analysis.json"
GESTURE_FILE = VIDS_DIR / "gesture_analysis.json"
BODY_MOVEMENT_FILE = VIDS_DIR / "body_movement_analysis.json"
HEAD_MOVEMENT_FILE = VIDS_DIR / "head_movement_analysis.json"

BODY_LANGUAGE_FEEDBACK_FILE = VIDS_DIR / "body_language_feedback.json"
FINAL_COACHING_FILE = VIDS_DIR / "final_coaching_feedback.json"


# ============================================================
# PYTHON COMMAND
# ============================================================

PYTHON = sys.executable


# ============================================================
# HELPER
# ============================================================

def run_command(command, step_name):
    """
    Run one analysis step and stop if it fails.
    """

    print()
    print("=" * 70)
    print(step_name)
    print("=" * 70)

    print("Command:")
    print(" ".join(str(x) for x in command))
    print()

   
    stage_start = time.perf_counter()

    result = subprocess.run(
        command,
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True
    )

    elapsed = time.perf_counter() - stage_start

    if result.stdout:
        print(result.stdout)

    if result.stderr:
        print(result.stderr)

    print(f"Time taken: {elapsed:.2f} seconds")

    if result.returncode != 0:
        raise RuntimeError(
            f"{step_name} failed.\n\n"
            f"Exit code: {result.returncode}\n\n"
            f"Error:\n{result.stderr}"
        )

    print(f"✓ {step_name} completed in {elapsed:.2f} seconds.")



# ============================================================
# MAIN PIPELINE
# ============================================================

def analyze_presentation(
    video_path,
    progress_callback=None,
    pose_progress_callback=None,
    use_llm_coaching=True,
):
    """
    Run the complete Commio presentation analysis pipeline.

    Parameters
    ----------
    video_path : str or Path
        Uploaded video file.

    progress_callback : callable, optional
        Main Streamlit progress callback.

        Receives:
            progress_callback(
                step_number,
                total_steps,
                message,
                step_progress,
                detail
            )

    pose_progress_callback : callable, optional
        Optional callback receiving:

            processed_frames,
            total_frames

        This is automatically connected to the main
        progress callback when possible.

    use_llm_coaching : bool
        Generate explanations with Qwen when true; set false to use
        the rule-based report if the local model is unavailable.

    Returns
    -------
    dict
        Evidence-based coaching with timestamped analyzer events.
    """

    video_path = Path(video_path)

    if not video_path.exists():
        raise FileNotFoundError(
            f"Video file not found: {video_path}"
        )

    VIDS_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    total_steps = 7

    # ========================================================
    # MAIN STEP PROGRESS
    # ========================================================

    def update(
        step,
        message,
        step_progress=None,
        detail=None
    ):
        """
        Update the overall pipeline progress.

        step_progress:
            0.0 → 1.0 for progress inside the current step.

        detail:
            Optional detailed information such as:
            "Frame 5,420 / 10,941"
        """

        print(
            f"\n[{step}/{total_steps}] {message}"
        )

        if detail:
            print(detail)

        if progress_callback:

            progress_callback(
                step,
                total_steps,
                message,
                step_progress,
                detail
            )


    # ========================================================
    # POSE FRAME PROGRESS
    # ========================================================

    def update_pose_progress(
        processed_frames,
        total_frames
    ):
        """
        Receive real frame-level progress from
        PoseDetector and forward it to Streamlit.
        """

        if total_frames > 0:

            step_progress = (
                processed_frames /
                total_frames
            )

            step_progress = min(
                max(step_progress, 0.0),
                1.0
            )

            remaining_frames = max(
                total_frames - processed_frames,
                0
            )

            detail = (
                f"Frame {processed_frames:,} / "
                f"{total_frames:,}  •  "
                f"{remaining_frames:,} frames remaining"
            )

        else:

            step_progress = None

            detail = (
                f"Frame {processed_frames:,}"
            )

        # Print to terminal too
        print(
            f"\r{detail}",
            end="",
            flush=True
        )

        # Forward to the externally supplied callback
        if pose_progress_callback:

            pose_progress_callback(
                processed_frames,
                total_frames
            )

        # Forward to the main Streamlit callback
        if progress_callback:

            progress_callback(
                2,
                total_steps,
                "Detecting body pose and extracting landmarks...",
                step_progress,
                detail
            )


    # --------------------------------------------------------
    # STEP 1
    # --------------------------------------------------------

    update(
        1,
        "Preparing video...",
        1.0
    )


    # --------------------------------------------------------
    # STEP 2
    # --------------------------------------------------------

    update(
        2,
        "Detecting body pose and extracting landmarks...",
        0.0,
        "Preparing frame processing..."
    )

    model_path = (
        BASE_DIR /
        "models" /
        "pose_landmarker_full.task"
    )

    if not model_path.exists():

        raise FileNotFoundError(
            f"Could not find MediaPipe pose model:\n"
            f"{model_path}"
        )

    if __package__:
        from .BodyLanguage.pose_detector import PoseDetector
    else:
        from BodyLanguage.pose_detector import PoseDetector

    pose_start = time.perf_counter()

    detector = PoseDetector(
        model_path=str(model_path)
    )

    detector.process_video(
        input_video=str(video_path),
        output_video=None,
        landmarks_file=str(LANDMARKS_FILE),
        progress_callback=update_pose_progress,
    )

    print(
        f"\nPose detection total: "
        f"{time.perf_counter() - pose_start:.2f} seconds"
    )


    if not LANDMARKS_FILE.exists():

        raise RuntimeError(
            "Pose detection finished, but "
            "landmarks.json was not created."
        )


    # --------------------------------------------------------
    # STEP 3
    # --------------------------------------------------------

    update(
        3,
        "Analyzing posture, gestures, movement and head movement...",
        0.0
    )


    # ========================================================
    # POSTURE
    # ========================================================

    posture_script = (
        BODY_LANGUAGE_DIR /
        "posture_analyzer.py"
    )

    run_command(
        [
            PYTHON,
            str(posture_script),
            str(LANDMARKS_FILE),
            "--fps",
            "24",
            "--width",
            "1280",
            "--height",
            "720",
            "-o",
            str(POSTURE_FILE)
        ],
        "Posture analysis"
    )


    # ========================================================
    # GESTURES
    # ========================================================

    gesture_script = (
        BODY_LANGUAGE_DIR /
        "gesture_analyzer.py"
    )

    run_command(
        [
            PYTHON,
            str(gesture_script),
            str(LANDMARKS_FILE),
            "--fps",
            "24",
            "--width",
            "1280",
            "--height",
            "720",
            "--posture-analysis",
            str(POSTURE_FILE),
            "-o",
            str(GESTURE_FILE)
        ],
        "Gesture analysis"
    )


    # ========================================================
    # BODY MOVEMENT
    # ========================================================

    body_movement_script = (
        BODY_LANGUAGE_DIR /
        "body_movement_analyzer.py"
    )

    run_command(
        [
            PYTHON,
            str(body_movement_script),
            str(LANDMARKS_FILE),
            "--fps",
            "24",
            "-o",
            str(BODY_MOVEMENT_FILE)
        ],
        "Body movement analysis"
    )


    # ========================================================
    # HEAD MOVEMENT
    # ========================================================

    head_movement_script = (
        BODY_LANGUAGE_DIR /
        "head_movement_analyzer.py"
    )

    run_command(
        [
            PYTHON,
            str(head_movement_script),
            str(LANDMARKS_FILE),
            "--fps",
            "24",
            "--width",
            "1280",
            "--height",
            "720",
            "-o",
            str(HEAD_MOVEMENT_FILE)
        ],
        "Head movement analysis"
    )


    # Step 3 finished
    update(
        3,
        "Analyzing posture, gestures, movement and head movement...",
        1.0
    )


    # --------------------------------------------------------
    # STEP 4
    # --------------------------------------------------------

    update(
        4,
        "Combining body-language analysis...",
        0.0
    )

    feedback_script = (
        BODY_LANGUAGE_DIR /
        "body_language_feedback.py"
    )

    run_command(
        [
            PYTHON,
            str(feedback_script),
            "--posture",
            str(POSTURE_FILE),
            "--gesture",
            str(GESTURE_FILE),
            "--body-movement",
            str(BODY_MOVEMENT_FILE),
            "--head-movement",
            str(HEAD_MOVEMENT_FILE),
            "--output",
            str(BODY_LANGUAGE_FEEDBACK_FILE),
        ],
        "Body-language feedback"
    )

    if not BODY_LANGUAGE_FEEDBACK_FILE.exists():

        raise RuntimeError(
            "body_language_feedback.py finished, but "
            "body_language_feedback.json was not created."
        )

    update(
        4,
        "Combining body-language analysis...",
        1.0
    )


    # --------------------------------------------------------
    # STEP 5
    # --------------------------------------------------------

    update(
        5,
        "Building an evidence-based coaching report...",
        0.0,
        "Combining verified analyzer findings and video timestamps..."
    )

    if __package__:
        from .BodyLanguage.llm_coach import (
            load_feedback,
            generate_coaching,
        )
    else:
        from BodyLanguage.llm_coach import (
            load_feedback,
            generate_coaching,
        )


    coaching_start = time.perf_counter()

    feedback = load_feedback(
        BODY_LANGUAGE_FEEDBACK_FILE
    )

    generate_coaching(
        feedback,
        output_path=FINAL_COACHING_FILE,
        use_llm=use_llm_coaching,
    )

    print(
        f"Coaching generation total: "
        f"{time.perf_counter() - coaching_start:.2f} seconds"
    )


    if not FINAL_COACHING_FILE.exists():

        raise RuntimeError(
            "Coaching report generation finished, but "
            "final_coaching_feedback.json was not created."
        )

    update(
        5,
        "Building an evidence-based coaching report...",
        1.0,
        "✓ Evidence-based coaching report generated."
    )


    # --------------------------------------------------------
    # STEP 6
    # --------------------------------------------------------

    update(
        6,
        "Validating final coaching results...",
        0.0
    )

    with open(
        FINAL_COACHING_FILE,
        "r",
        encoding="utf-8"
    ) as f:

        final_result = json.load(f)

    required_fields = {
        "summary",
        "strengths",
        "areas_to_improve",
        "recommendations"
    }

    if set(final_result) != required_fields:
        raise RuntimeError(
            "Final coaching result must contain exactly: "
            + ", ".join(sorted(required_fields))
        )

    if not isinstance(final_result["summary"], str):
        raise RuntimeError(
            "Final coaching summary must be a string."
        )

    for field in ("strengths", "areas_to_improve", "recommendations"):
        if not isinstance(final_result[field], list):
            raise RuntimeError(
                f"Final coaching {field} must be a list."
            )
        if field not in ("areas_to_improve", "strengths") and not all(
            isinstance(item, str)
            for item in final_result[field]
        ):
            raise RuntimeError(
                f"Final coaching {field} must contain only strings."
            )

    def validate_timed_item(item, label):
        if not isinstance(item, dict) or set(item) not in (
            {
                "text",
                "start_time_s",
                "end_time_s",
                "timestamp",
            },
            {
                "text",
                "start_time_s",
                "end_time_s",
                "timestamp",
                "evidence_ranges",
            },
        ):
            raise RuntimeError(
                f"Each timed {label} must include text, numeric start/end "
                "times, and its source timestamp range."
            )
        if (
            not isinstance(item["text"], str)
            or not isinstance(item["start_time_s"], (int, float))
            or not isinstance(item["end_time_s"], (int, float))
            or not math.isfinite(item["start_time_s"])
            or not math.isfinite(item["end_time_s"])
            or item["start_time_s"] < 0
            or item["end_time_s"] <= item["start_time_s"]
            or not isinstance(item["timestamp"], str)
            or not item["timestamp"].strip()
        ):
            raise RuntimeError(
                f"A timed {label} contains invalid timestamp data."
            )
        if "evidence_ranges" in item:
            evidence_ranges = item["evidence_ranges"]
            if not isinstance(evidence_ranges, list) or not evidence_ranges:
                raise RuntimeError(
                    f"Timed {label} evidence ranges must be a non-empty list."
                )
            for evidence_range in evidence_ranges:
                if not isinstance(evidence_range, dict) or set(
                    evidence_range
                ) != {
                    "start_time_s",
                    "end_time_s",
                    "timestamp",
                }:
                    raise RuntimeError(
                        f"Each {label} evidence range must contain numeric "
                        "start/end times and its source timestamp."
                    )
                if (
                    not isinstance(
                        evidence_range["start_time_s"],
                        (int, float),
                    )
                    or not isinstance(
                        evidence_range["end_time_s"],
                        (int, float),
                    )
                    or not math.isfinite(evidence_range["start_time_s"])
                    or not math.isfinite(evidence_range["end_time_s"])
                    or evidence_range["start_time_s"] < 0
                    or evidence_range["end_time_s"]
                    <= evidence_range["start_time_s"]
                    or not isinstance(evidence_range["timestamp"], str)
                    or not evidence_range["timestamp"].strip()
                ):
                    raise RuntimeError(
                        f"A {label} evidence range contains invalid "
                        "timestamp data."
                    )
            if not any(
                evidence_range["start_time_s"] == item["start_time_s"]
                and evidence_range["end_time_s"] == item["end_time_s"]
                and evidence_range["timestamp"] == item["timestamp"]
                for evidence_range in evidence_ranges
            ):
                raise RuntimeError(
                    f"The primary {label} timestamp must match one of its "
                    "evidence ranges."
                )

    for strength in final_result["strengths"]:
        if isinstance(strength, dict):
            validate_timed_item(strength, "strength")
        elif not isinstance(strength, str):
            raise RuntimeError(
                "Final coaching strengths must be strings or timed items."
            )

    for area in final_result["areas_to_improve"]:
        validate_timed_item(area, "improvement area")

    update(
        6,
        "Validating final coaching results...",
        1.0
    )


    # --------------------------------------------------------
    # STEP 7
    # --------------------------------------------------------

    update(
        7,
        "Analysis complete.",
        1.0,
        "✓ All 7 analysis steps completed."
    )

    return final_result


# ============================================================
# COMMAND LINE TEST
# ============================================================

if __name__ == "__main__":

    print()
    print("=" * 70)
    print("COMMIO PRESENTATION ANALYSIS PIPELINE")
    print("=" * 70)

    input_video = (
        BASE_DIR /
        "Vids" /
        "Test_video.mp4"
    )

    print()
    print("Input video:")
    print(input_video)

    if not input_video.exists():

        print()
        print("ERROR:")
        print("Test_video.mp4 was not found.")
        print()

        print(
            "Put a video here:"
        )

        print(input_video)

        sys.exit(1)

    try:

        result = analyze_presentation(
            input_video
        )

        print()
        print("=" * 70)
        print("FINAL COACHING")
        print("=" * 70)

        print()
        print("SUMMARY:")
        print(result["summary"])

        print()
        print("STRENGTHS:")

        for item in result["strengths"]:
            if isinstance(item, dict):
                print(f"• {item['text']}")
                print(f"  {item['timestamp']}")
            else:
                print(f"• {item}")

        print()
        print("AREAS TO IMPROVE:")

        for item in result["areas_to_improve"]:
            if isinstance(item, dict):
                print(f"• {item['text']}")
                print(f"  {item['timestamp']}")
            else:
                print(f"• {item}")

        print()
        print("RECOMMENDATIONS:")

        for item in result["recommendations"]:
            print(f"• {item}")

        print()
        print("=" * 70)
        print("✓ PIPELINE COMPLETED SUCCESSFULLY")
        print("=" * 70)

    except Exception as e:

        print()
        print("=" * 70)
        print("PIPELINE FAILED")
        print("=" * 70)

        print(str(e))

        sys.exit(1)