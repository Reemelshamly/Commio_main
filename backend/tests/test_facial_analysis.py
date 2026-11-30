import csv
from pathlib import Path

from utils import facial_analysis
from utils.facial_analysis import summarize_facial_outputs


def _write_csv(path, fieldnames, rows):
    with path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def test_summarize_facial_outputs_returns_measured_scores(tmp_path):
    blendshapes = tmp_path / "blendshapes.csv"
    eye_landmarks = tmp_path / "eye_landmarks.csv"
    gaze = tmp_path / "gaze.csv"
    expressions = tmp_path / "expressions.csv"
    _write_csv(
        blendshapes,
        ["face_detected", "jawOpen", "transform_0_0"],
        [
            {"face_detected": "True", "jawOpen": "0.2", "transform_0_0": "1"},
            {"face_detected": "True", "jawOpen": "0.4", "transform_0_0": "1"},
            {"face_detected": "False", "jawOpen": "", "transform_0_0": "1"},
        ],
    )
    _write_csv(
        eye_landmarks,
        ["face_detected", "left_eye_opening", "right_eye_opening"],
        [
            {"face_detected": "True", "left_eye_opening": "0.2", "right_eye_opening": "0.3"},
            {"face_detected": "True", "left_eye_opening": "0.4", "right_eye_opening": "0.5"},
            {"face_detected": "False", "left_eye_opening": "", "right_eye_opening": ""},
        ],
    )
    _write_csv(
        gaze,
        ["timestamp", "gaze_state", "blink_event", "blink_signal"],
        [
            {"timestamp": "10000", "gaze_state": "CAMERA", "blink_event": "False", "blink_signal": "0"},
            {"timestamp": "10033", "gaze_state": "LOOK_AWAY_LEFT", "blink_event": "True", "blink_signal": "0.8"},
            {"timestamp": "10066", "gaze_state": "UNCERTAIN", "blink_event": "True", "blink_signal": "0.9"},
        ],
    )
    _write_csv(
        expressions,
        ["timestamp", "face_detected", "smile_activity", "brow_activity", "facial_expressiveness", "smile_active", "brow_raise_active"],
        [
            {"timestamp": "0", "face_detected": "True", "smile_activity": "0.2", "brow_activity": "0.4", "facial_expressiveness": "0.3", "smile_active": "True", "brow_raise_active": "False"},
            {"timestamp": "0.2", "face_detected": "True", "smile_activity": "0.4", "brow_activity": "0.6", "facial_expressiveness": "0.5", "smile_active": "True", "brow_raise_active": "True"},
            {"timestamp": "0.3", "face_detected": "False", "smile_activity": "0", "brow_activity": "0", "facial_expressiveness": "0", "smile_active": "False", "brow_raise_active": "False"},
        ],
    )

    summary = summarize_facial_outputs(blendshapes, eye_landmarks, gaze, expressions)

    assert summary["status"] == "completed"
    assert summary["frames_analyzed"] == 3
    assert summary["face_detection_rate_percent"] == 66.7
    assert summary["gaze"]["eye_contact_percent"] == 50.0
    assert summary["gaze"]["classifiable_coverage_percent"] == 66.7
    assert summary["gaze"]["direction_percentages"] == {
        "camera": 50.0,
        "left": 50.0,
    }
    assert summary["eye_landmarks"]["left_eye_opening_mean"] == 0.3
    assert summary["expressions"]["smile_events"] == 1
    assert summary["blendshape_scores"] == [{"name": "jawOpen", "mean_score": 0.3}]
    events_by_category = {event["category"]: event for event in summary["events"]}
    assert set(events_by_category) == {"gaze", "smile", "blink"}
    assert events_by_category["gaze"]["title"] == "Gaze away: left"
    assert events_by_category["gaze"]["start_seconds"] == 0.03
    assert events_by_category["gaze"]["end_seconds"] == 0.07
    assert events_by_category["smile"]["start_seconds"] == 0.0
    assert events_by_category["smile"]["end_seconds"] == 0.3
    assert "0.07 seconds" in events_by_category["blink"]["description"]


def test_run_facial_analysis_runs_all_extractors_and_persists_summary(
    tmp_path, monkeypatch
):
    project = tmp_path / "project"
    analysis_dir = project / "facial_analysis"
    model = analysis_dir / "models" / "face_landmarker.task"
    model.parent.mkdir(parents=True)
    model.touch()
    video = tmp_path / "interview.mp4"
    video.touch()
    for name in (
        "extract_blendshapes.py",
        "extract_eye_landmarks_test.py",
        "gaze_analysis_yaw_compensation_experiment.py",
        "facial_expression_analysis.py",
    ):
        (analysis_dir / name).touch()
    monkeypatch.setattr(facial_analysis, "project_root", lambda: project)
    executed = []

    def fake_run(command, *, check, timeout, env, cwd):
        assert check is True
        assert timeout == 600
        assert cwd == str(analysis_dir)
        assert env["COMMIO_VIDEO_PATH"] == str(video.resolve())
        script = Path(command[1]).name
        executed.append(script)
        output_key = {
            "extract_blendshapes.py": "COMMIO_OUTPUT_CSV",
            "extract_eye_landmarks_test.py": "COMMIO_EYE_OUTPUT_CSV",
            "gaze_analysis_yaw_compensation_experiment.py": "COMMIO_OUTPUT_CSV",
            "facial_expression_analysis.py": "COMMIO_EXPRESSION_OUTPUT_CSV",
        }[script]
        output = Path(env[output_key])
        output.parent.mkdir(parents=True, exist_ok=True)
        if script == "extract_blendshapes.py":
            output.write_text("face_detected,jawOpen\nTrue,0.2\n", encoding="utf-8")
        elif script == "extract_eye_landmarks_test.py":
            output.write_text(
                "face_detected,left_eye_opening,right_eye_opening\nTrue,0.2,0.3\n",
                encoding="utf-8",
            )
        elif script == "gaze_analysis_yaw_compensation_experiment.py":
            assert env["COMMIO_INPUT_CSV"].endswith("blendshapes.csv")
            assert env["COMMIO_EYE_LANDMARKS_CSV"].endswith("eye_landmarks.csv")
            output.write_text("gaze_state\nCAMERA\n", encoding="utf-8")
        else:
            assert env["COMMIO_INPUT_CSV"].endswith("blendshapes.csv")
            output.write_text(
                "timestamp,face_detected,smile_activity,brow_activity,facial_expressiveness,smile_active,brow_raise_active\n"
                "0,True,0.2,0.1,0.15,False,False\n",
                encoding="utf-8",
            )

    monkeypatch.setattr(facial_analysis.subprocess, "run", fake_run)

    result = facial_analysis.run_facial_analysis(video, tmp_path / "session")

    assert executed == [
        "extract_blendshapes.py",
        "extract_eye_landmarks_test.py",
        "gaze_analysis_yaw_compensation_experiment.py",
        "facial_expression_analysis.py",
    ]
    assert result["gaze"]["eye_contact_percent"] == 100.0
    assert (tmp_path / "session" / "summary.json").is_file()


def test_run_facial_analysis_single_pass_skips_second_video_extractor(
    tmp_path, monkeypatch
):
    project = tmp_path / "project"
    analysis_dir = project / "facial_analysis"
    model = analysis_dir / "models" / "face_landmarker.task"
    model.parent.mkdir(parents=True)
    model.touch()
    video = tmp_path / "interview.mp4"
    video.touch()
    for name in (
        "extract_blendshapes.py",
        "extract_eye_landmarks_test.py",
        "gaze_analysis_yaw_compensation_experiment.py",
        "facial_expression_analysis.py",
    ):
        (analysis_dir / name).touch()
    monkeypatch.setattr(facial_analysis, "project_root", lambda: project)
    executed = []

    def fake_run(command, *, check, timeout, env, cwd):
        script = Path(command[1]).name
        executed.append(script)
        if script == "extract_blendshapes.py":
            Path(env["COMMIO_OUTPUT_CSV"]).write_text(
                "face_detected,jawOpen\nTrue,0.2\n", encoding="utf-8"
            )
            # Unified pass writes eye landmarks at the same time
            assert "COMMIO_EYE_OUTPUT_CSV" in env
            Path(env["COMMIO_EYE_OUTPUT_CSV"]).write_text(
                "face_detected,left_eye_opening,right_eye_opening\nTrue,0.2,0.3\n",
                encoding="utf-8",
            )
        elif script == "gaze_analysis_yaw_compensation_experiment.py":
            Path(env["COMMIO_OUTPUT_CSV"]).write_text("gaze_state\nCAMERA\n", encoding="utf-8")
        elif script == "facial_expression_analysis.py":
            Path(env["COMMIO_EXPRESSION_OUTPUT_CSV"]).write_text(
                "timestamp,face_detected,smile_activity,brow_activity,facial_expressiveness,smile_active,brow_raise_active\n"
                "0,True,0.2,0.1,0.15,False,False\n",
                encoding="utf-8",
            )

    monkeypatch.setattr(facial_analysis.subprocess, "run", fake_run)

    result = facial_analysis.run_facial_analysis(video, tmp_path / "session")

    # extract_eye_landmarks_test.py is not executed because eye_landmarks.csv was produced in pass 1
    assert executed == [
        "extract_blendshapes.py",
        "gaze_analysis_yaw_compensation_experiment.py",
        "facial_expression_analysis.py",
    ]
    assert result["gaze"]["eye_contact_percent"] == 100.0
    assert (tmp_path / "session" / "summary.json").is_file()
