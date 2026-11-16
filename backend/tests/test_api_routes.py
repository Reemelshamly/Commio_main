"""FastAPI route tests for the speech recognition endpoints.

These exercise routing, response shaping, and error mapping with a stubbed ASR
call, so they run without the ~3 GB checkpoint.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import main as backend_main
from agents.speech_processor import SpeechError

ASR_SAMPLE = {
    "session_id": "session-1",
    "model": "Seif-Eldeen-Sameh/whisper-medium-arabic-codeswitched",
    "device": "cpu",
    "transcription": {
        "text": "بسم الله أنا استخدمت Python",
        "segments": [{"id": 0, "start": 0.0, "end": 4.2, "text": "بسم الله"}],
        "segment_count": 1,
        "word_count": 5,
        "duration_seconds": 63.12,
        "language": "ar-en",
        "timestamp_source": "whisper_segment_tokens",
    },
    "speech_metrics": {
        "words_per_minute": 142.0,
        "spoken_duration_seconds": 42.0,
        "duration_seconds": 63.12,
        "word_count": 100,
        "pause_count": 8,
        "longest_pause_seconds": 2.3,
        "filler_count": 6,
        "repetition_count": 4,
        "language_usage": {"estimated": True, "arabic_ratio": 0.62, "english_ratio": 0.38},
        "code_switch_events": [
            {"timestamp": 18.2, "from": "ar", "to": "en", "text": "استخدمت Python"}
        ],
    },
    "speech_timeline": {"event_count": 1, "counts": {"filler": 1}, "events": []},
    "findings": [
        {
            "observation": "Frequent filler usage",
            "evidence": {"filler_count": 6, "duration_seconds": 63.12},
            "impact": "Filled pauses lengthen answers.",
            "recommendation": "Replace filler phrases with a short silent pause.",
        }
    ],
    "outputs": {
        "transcript": "transcript.json",
        "speech_metrics": "speech_metrics.json",
        "speech_timeline": "speech_timeline.json",
    },
}


@pytest.fixture
def client() -> TestClient:
    return TestClient(backend_main.app, raise_server_exceptions=False)


class TestStreamTokenRoute:
    def test_token_reads_credentials_from_shared_env_file(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.delenv("STREAM_API_KEY", raising=False)
        monkeypatch.delenv("STREAM_API_SECRET", raising=False)
        env_file = tmp_path / ".env"
        env_file.write_text(
            "STREAM_API_KEY=test-stream-key\n"
            "STREAM_API_SECRET=test-stream-secret-with-enough-length\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(backend_main, "shared_env_file", env_file)

        response = client.post("/api/token", json={"user_id": "test-user"})

        assert response.status_code == 200
        assert response.json()["api_key"] == "test-stream-key"
        assert isinstance(response.json()["token"], str)


# ─── Health and status ────────────────────────────────────────────────────


class TestStatusRoutes:
    def test_health_still_works(self, client):
        response = client.get("/api/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"

    def test_asr_status_reports_config(self, client):
        response = client.get("/api/asr/status")
        assert response.status_code == 200

        body = response.json()
        assert body["available"] is True
        assert body["model"] == "Seif-Eldeen-Sameh/whisper-medium-arabic-codeswitched"
        assert body["device"] in {"cpu", "cuda"}
        assert body["max_new_tokens"] <= 440

    def test_sessions_route_lists_cache(self, client):
        response = client.get("/api/interview/sessions")
        assert response.status_code == 200
        assert isinstance(response.json()["sessions"], list)


class TestLiveTranscriptionSocket:
    def test_flush_transcribes_audio_below_the_normal_window(
        self, client, monkeypatch
    ):
        transcribed_sizes = []

        class FakeProcessor:
            config = SimpleNamespace(model_id="fake-model", preload=False)

            def ensure_loaded(self):
                pass

            def transcribe_samples(self, samples):
                transcribed_sizes.append(samples.size)
                return [{"text": "final answer"}]

        monkeypatch.setattr(
            backend_main, "get_speech_processor", lambda: FakeProcessor()
        )

        with client.websocket_connect("/api/transcribe/live") as websocket:
            assert websocket.receive_json()["message_type"] == "ready"
            websocket.send_json(
                {
                    "audio_base_64": base64.b64encode(bytes(16_000)).decode("ascii")
                }
            )
            websocket.send_json({"message_type": "flush"})

            assert websocket.receive_json() == {
                "message_type": "committed_transcript",
                "text": "final answer",
                "model": "fake-model",
            }
            assert websocket.receive_json()["message_type"] == "transcription_complete"

        assert transcribed_sizes == [8_000]


class TestStandaloneLiveInterviewRoutes:
    def test_interview_turn_uses_backend_question_engine(self, client, monkeypatch):
        async def fake_generate(request):
            assert request.targetRole == "AI Engineer"
            assert request.action == "start"
            return {
                "success": True,
                "response": {
                    "type": "question",
                    "question": "Tell me about a recent AI system you built.",
                    "category": "Role-specific",
                    "questionNumber": 1,
                    "totalQuestions": 5,
                },
            }

        monkeypatch.setattr(backend_main, "generate_interview_response", fake_generate)
        response = client.post(
            "/api/interview",
            json={
                "action": "start",
                "targetRole": "AI Engineer",
                "interviewType": "technical",
                "difficulty": "intermediate",
                "totalQuestions": 5,
            },
        )

        assert response.status_code == 200
        assert response.json()["response"]["questionNumber"] == 1

    def test_interview_answer_requires_current_question_and_answer(self, client):
        response = client.post(
            "/api/interview",
            json={
                "action": "answer",
                "targetRole": "AI Engineer",
                "totalQuestions": 5,
            },
        )

        assert response.status_code == 422
        assert "currentQuestion and answer are required" in response.json()["detail"]

    def test_start_live_session_returns_stream_credentials_without_invites(
        self, client, monkeypatch
    ):
        async def fake_token(_request):
            return {"token": "stream-token", "api_key": "stream-key"}

        async def fake_start(_request):
            return {"status": "ok", "agent_id": "agent-1"}

        monkeypatch.setattr(backend_main, "generate_token", fake_token)
        monkeypatch.setattr(backend_main, "start_session", fake_start)
        response = client.post(
            "/api/start-live-session",
            json={
                "userId": "candidate-test",
                "callId": "interview-test",
                "targetRole": "AI Engineer",
            },
        )

        assert response.status_code == 200
        assert response.json() == {
            "success": True,
            "token": "stream-token",
            "apiKey": "stream-key",
            "callId": "interview-test",
            "userId": "candidate-test",
            "agentId": "agent-1",
        }

    def test_live_session_allows_local_portal_origin(self, client):
        response = client.options(
            "/api/start-live-session",
            headers={
                "Origin": "http://127.0.0.1:5503",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )

        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:5503"

    def test_live_analysis_requires_timecoded_interviewer_transcript(self, client):
        response = client.post(
            "/api/live-session/analyze",
            data={
                "sessionId": "session-1",
                "transcript": json.dumps({"interviewer": [], "candidate": []}),
            },
            files={"file": ("recording.webm", b"video", "video/webm")},
        )

        assert response.status_code == 400
        assert "include the interviewer's questions" in response.json()["detail"]

    def test_live_analysis_accepts_upload_without_candidate_invite(self, client, monkeypatch):
        from org import live_analysis

        def fake_pipeline(_temp_path, session_id, _jd_path, _transcript_path):
            return {
                "success": True,
                "sessionId": session_id,
                "report": {"overall_score": 8.0},
            }

        monkeypatch.setattr(live_analysis, "_prepare_and_run_pipeline", fake_pipeline)
        response = client.post(
            "/api/live-session/analyze",
            data={
                "sessionId": "org-session-1",
                "cvText": "Python and machine learning",
                "jobDescription": "Build AI systems",
                "transcript": json.dumps(
                    {
                        "interviewer": [
                            {"start_sec": 0, "end_sec": 5, "text": "What have you built?"}
                        ],
                        "candidate": [
                            {"start_sec": 5, "end_sec": 8, "text": "I built an AI system."}
                        ],
                    }
                ),
            },
            files={"file": ("recording.webm", b"video", "video/webm")},
        )

        assert response.status_code == 200
        assert response.json()["sessionId"] == "org-session-1"
        assert response.json()["report"]["overall_score"] == 8.0


class TestRolePlayRoutes:
    def test_role_play_turn_uses_backend_service(self, client, monkeypatch):
        async def fake_generate(request):
            assert request.action == "setup"
            assert request.situation == "Practice a project handoff"
            return {"success": True, "type": "clarification", "question": "Who is involved?"}

        monkeypatch.setattr(backend_main, "generate_role_play_response", fake_generate)
        response = client.post(
            "/api/role-play",
            json={"action": "setup", "situation": "Practice a project handoff"},
        )

        assert response.status_code == 200
        assert response.json() == {
            "success": True,
            "type": "clarification",
            "question": "Who is involved?",
        }

    def test_role_play_setup_requires_a_situation(self, client):
        response = client.post("/api/role-play", json={"action": "setup"})

        assert response.status_code == 422
        assert "Describe the situation" in response.json()["detail"]


class TestRecordedInterviewRoutes:
    def test_creates_recorded_session_and_returns_uuid(self, client, monkeypatch, tmp_path):
        monkeypatch.setenv("COMMIO_PROJECT_ROOT", str(tmp_path))
        monkeypatch.setattr(backend_main, "process_recorded_session", lambda _session_id: None)

        response = client.post(
            "/api/recorded-interviews",
            data={
                "role": "AI Engineer",
                "company": "Example Company",
                "job_description": "Required skills: Python, PyTorch, and RAG.",
            },
            files={
                "cv_file": ("candidate.txt", b"Skills:\nPython, PyTorch", "text/plain"),
                "video_file": ("interview.mp4", b"video-bytes", "video/mp4"),
            },
        )

        assert response.status_code == 202
        body = response.json()
        assert body["mode"] == "recorded"
        assert body["status"] == "uploaded"
        assert body["completed_stages"] == ["uploaded"]
        session_id = body["session_id"]
        assert len(session_id) == 36

        from agents.recorded_interview import get_session

        session = get_session(session_id)
        assert session is not None
        assert session["role"] == "AI Engineer"
        assert session["company"] == "Example Company"
        assert session["job_description"] == "Required skills: Python, PyTorch, and RAG."
        assert Path(session["files"]["cv"]).read_bytes() == b"Skills:\nPython, PyTorch"
        assert Path(session["files"]["video"]).read_bytes() == b"video-bytes"
        assert session["context"]["jd"]["raw_text"] == session["job_description"]

        status_response = client.get(f"/api/recorded-interviews/{session_id}")
        assert status_response.status_code == 200
        assert status_response.json()["session_id"] == session_id

    @pytest.mark.parametrize(
        "field,form,files,expected_status",
        [
            ("role", {"role": "", "job_description": "JD"}, {
                "cv_file": ("cv.txt", b"CV", "text/plain"),
                "video_file": ("video.mp4", b"video", "video/mp4"),
            }, 400),
            ("cv / resume", {"role": "AI Engineer", "job_description": "JD"}, {
                "video_file": ("video.mp4", b"video", "video/mp4"),
            }, 400),
            ("video", {"role": "AI Engineer", "job_description": "JD"}, {
                "cv_file": ("cv.txt", b"CV", "text/plain"),
            }, 202),
        ],
    )
    def test_rejects_missing_required_input(self, client, field, form, files, expected_status):
        response = client.post("/api/recorded-interviews", data=form, files=files)
        assert response.status_code == expected_status
        if expected_status == 400:
            assert field in response.json()["detail"].lower()

    def test_rejects_invalid_session_id(self, client):
        response = client.get("/api/recorded-interviews/not-a-uuid")
        assert response.status_code == 400

    def test_rejects_unknown_session(self, client):
        import uuid

        response = client.get(f"/api/recorded-interviews/{uuid.uuid4()}")
        assert response.status_code == 404


class TestRecordedInterviewProcessing:
    def test_persists_extracted_context_and_hands_off_to_content_pipeline(
        self, monkeypatch, tmp_path
    ):
        monkeypatch.setenv("COMMIO_PROJECT_ROOT", str(tmp_path))
        from agents import recorded_interview

        session_id = "f184bddd-e5ac-4932-b740-0c04a59a15e3"
        cv_path, video_path = recorded_interview.upload_paths(
            session_id, "candidate.txt", "interview.mp4"
        )
        cv_path.write_text(
            "Experience:\nBuilt a RAG assistant.\n\nSkills:\nPython, PyTorch",
            encoding="utf-8",
        )
        video_path.write_bytes(b"test video")
        recorded_interview.create_session(
            session_id=session_id,
            role="AI Engineer",
            company="Example Company",
            job_description="Requirements:\nPython and RAG",
            cv_path=cv_path,
            video_path=video_path,
        )

        def run_media_command(command, **_kwargs):
            if command[0] == "ffprobe":
                return type("Result", (), {"stdout": "12.5"})()
            Path(command[-1]).write_bytes(b"wav bytes")
            return type("Result", (), {"stdout": ""})()

        monkeypatch.setattr(recorded_interview.subprocess, "run", run_media_command)
        monkeypatch.setattr(
            "agents.speech_processor.analyze_candidate_audio",
            lambda _session_id, audio_path, **_kwargs: {
                "transcription": {
                    "text": "I built a RAG assistant",
                    "segments": [
                        {
                            "start": 0.0,
                            "end": 3.2,
                            "text": "I built a RAG assistant",
                        }
                    ],
                },
                "speech_metrics": {"word_count": 5},
                "speech_timeline": {"events": []},
            },
        )

        recorded_interview.process_session(session_id)
        session = recorded_interview.get_session(session_id)

        assert session is not None
        assert session["status"] == "detecting_questions"
        assert session["completed_stages"] == [
            "uploaded",
            "extracting_cv",
            "extracting_jd",
            "extracting_audio",
            "transcribing",
            "analyzing_speech",
        ]
        assert session["context"]["cv"]["raw_text"].startswith("Experience:")
        assert session["context"]["cv"]["candidate_profile"]["candidate"]["skills"][0] == {
            "name": "Python",
            "category": "programming",
        }
        assert session["context"]["jd"]["requirements"]["required_skills"] == [
            "Python and RAG"
        ]
        assert session["context"]["video"]["duration"] == 12.5
        assert session["transcription"]["text"] == "I built a RAG assistant"
        assert session["error"] is None

        from agents.recorded_interview import session_status

        status = session_status(session)
        assert status["tips_ready"] is True

        # Every handoff input must exist where the TIPS runner looks for it.
        handoff = session["handoff"]["inputs"]
        for key in ("recording", "candidate_audio", "interviewer_audio", "jd"):
            assert Path(handoff[key]).is_file()
        assert handoff["recording"].endswith(f"{session_id}.mp4")
        assert handoff["interviewer_audio"].endswith(f"{session_id}_interviewer_audio.wav")
        assert Path(handoff["jd"]).read_text(encoding="utf-8").startswith("Requirements:")
        # TIPS never reads the CV, but the adapter needs it to report which CV
        # items were discussed.
        assert Path(handoff["cv"]).is_file()
        assert Path(handoff["cv"]).read_text(encoding="utf-8").startswith("Experience:")
        transcript_path = recorded_interview.live_transcript_path(session_id)
        transcript = json.loads(transcript_path.read_text(encoding="utf-8"))
        assert transcript["interviewer"] == []
        assert transcript["candidate"] == [
            {
                "start_sec": 0.0,
                "end_sec": 3.2,
                "text": "I built a RAG assistant",
            }
        ]
        assert handoff["transcript"] == str(transcript_path)

    def test_empty_asr_transcript_leaves_tips_asr_fallback_available(
        self, monkeypatch, tmp_path
    ):
        monkeypatch.setenv("COMMIO_PROJECT_ROOT", str(tmp_path))
        from agents.recorded_interview import _write_tips_transcript, live_transcript_path

        assert _write_tips_transcript("session-empty", {"segments": []}) is None
        assert not live_transcript_path("session-empty").exists()

    def test_status_holds_until_question_detection_writes_its_artifact(
        self, client, monkeypatch, tmp_path
    ):
        monkeypatch.setenv("COMMIO_PROJECT_ROOT", str(tmp_path))
        from agents import recorded_interview
        from utils.paths import session_tips_output_dir

        session_id = "2c9a5a0e-1d3b-4c2a-9f61-0d5a1b7c2e44"
        cv_path, video_path = recorded_interview.upload_paths(
            session_id, "candidate.txt", "interview.mp4"
        )
        cv_path.write_text("Skills:\nPython", encoding="utf-8")
        video_path.write_bytes(b"test video")
        session = recorded_interview.create_session(
            session_id=session_id,
            role="AI Engineer",
            company="Example Company",
            job_description="Requirements:\nPython",
            cv_path=cv_path,
            video_path=video_path,
        )
        session["handoff"] = {"ready": True, "pipeline": "tips", "inputs": {}}
        session["status"] = "detecting_questions"
        recorded_interview._write_session(session_id, session)

        output_dir = session_tips_output_dir(session_id)
        output_dir.mkdir(parents=True, exist_ok=True)

        # Nothing written yet: the status must not advance on its own.
        response = client.get(f"/api/recorded-interviews/{session_id}")
        assert response.status_code == 200
        assert response.json()["status"] == "detecting_questions"

        (output_dir / "qa_pairs.json").write_text(
            json.dumps(
                {
                    "qa_pairs": [
                        {
                            "question_id": "q1",
                            "question_text": "Walk me through your RAG work.",
                            "question_start_time": 1.0,
                            "question_end_time": 6.5,
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )

        response = client.get(f"/api/recorded-interviews/{session_id}")
        assert response.json()["status"] == "analyzing_video"
        assert "detecting_questions" in response.json()["completed_stages"]

        artifacts = client.get(f"/api/recorded-interviews/{session_id}/artifacts")
        assert artifacts.status_code == 200
        stages = {entry["stage"]: entry for entry in artifacts.json()["stages"]}
        assert stages["detecting_questions"]["present"] is True
        assert stages["detecting_questions"]["summary"]["question_count"] == 1
        assert stages["analyzing_video"]["present"] is False

    def test_status_advances_to_video_analysis_on_behavior_metrics(
        self, client, monkeypatch, tmp_path
    ):
        monkeypatch.setenv("COMMIO_PROJECT_ROOT", str(tmp_path))
        from agents import recorded_interview
        from utils.paths import session_tips_output_dir

        session_id = "7b0d3f52-9a44-4c8e-b1d2-6e5f0c9a3b71"
        cv_path, video_path = recorded_interview.upload_paths(
            session_id, "candidate.txt", "interview.mp4"
        )
        cv_path.write_text("Skills:\nPython", encoding="utf-8")
        video_path.write_bytes(b"test video")
        session = recorded_interview.create_session(
            session_id=session_id,
            role="AI Engineer",
            company="Example Company",
            job_description="Requirements:\nPython",
            cv_path=cv_path,
            video_path=video_path,
        )
        session["handoff"] = {"ready": True, "pipeline": "tips", "inputs": {}}
        session["status"] = "detecting_questions"
        recorded_interview._write_session(session_id, session)

        output_dir = session_tips_output_dir(session_id)
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "qa_pairs.json").write_text(
            json.dumps({"qa_pairs": [{"question_id": "q1", "question_text": "Why?"}]}),
            encoding="utf-8",
        )
        (output_dir / "candidate_behavior_metrics.json").write_text(
            json.dumps(
                {
                    "segments": [
                        {
                            "start_time": 0.0,
                            "end_time": 30.0,
                            "video_metrics": {
                                "face_presence_ratio": 0.8,
                                "head_motion_mean": 0.2,
                                "gaze_stability": 0.6,
                            },
                            "audio_metrics": {"pitch_mean": 180.0, "speech_rate": 2.5},
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )

        body = client.get(f"/api/recorded-interviews/{session_id}").json()
        # CV matching has not run yet, so the session waits on the first stage
        # whose artifact is still outstanding.
        assert body["status"] == "matching_cv"
        assert body["completed_stages"][-2:] == ["detecting_questions", "analyzing_video"]

        stages = {
            entry["stage"]: entry
            for entry in client.get(
                f"/api/recorded-interviews/{session_id}/artifacts"
            ).json()["stages"]
        }
        assert stages["analyzing_video"]["present"] is True
        assert stages["analyzing_video"]["summary"]["segment_count"] == 1
        assert stages["analyzing_video"]["summary"]["video_metrics"][
            "mean_face_presence_ratio"
        ] == 0.8
        assert stages["analyzing_video"]["summary"]["window_seconds"] == {
            "start": 0.0,
            "end": 30.0,
        }
        assert stages["matching_cv"]["present"] is False
        assert stages["matching_jd"]["present"] is False

    def test_status_reaches_completed_once_the_report_is_written(
        self, client, monkeypatch, tmp_path
    ):
        monkeypatch.setenv("COMMIO_PROJECT_ROOT", str(tmp_path))
        from agents import recorded_interview
        from utils.paths import results_dir, session_tips_output_dir

        session_id = "f4c2a6b1-9d3e-4a70-8c55-2e91b7d04a38"
        cv_path, video_path = recorded_interview.upload_paths(
            session_id, "candidate.txt", "interview.mp4"
        )
        cv_path.write_text("Skills:\nPython", encoding="utf-8")
        video_path.write_bytes(b"test video")
        session = recorded_interview.create_session(
            session_id=session_id,
            role="AI Engineer",
            company="Example Company",
            job_description="Requirements:\nPython",
            cv_path=cv_path,
            video_path=video_path,
        )
        session["handoff"] = {"ready": True, "pipeline": "tips", "inputs": {}}
        session["status"] = "detecting_questions"
        recorded_interview._write_session(session_id, session)

        output_dir = session_tips_output_dir(session_id)
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "qa_pairs.json").write_text(
            json.dumps({"qa_pairs": [{"question_id": "q1", "question_text": "Why?"}]}),
            encoding="utf-8",
        )
        (output_dir / "candidate_behavior_metrics.json").write_text(
            json.dumps({"segments": []}), encoding="utf-8"
        )
        (output_dir / "relevance_scores.json").write_text(
            '{"qa_id": "q1", "relevance_score": 8}\n', encoding="utf-8"
        )
        (output_dir / "candidate_score_timeline.json").write_text(
            '{"timeline": 1}\n{"final_verdict": {"verdict": "STRONG_HIRE"}}\n',
            encoding="utf-8",
        )
        (output_dir / "cv_coverage.json").write_text(
            json.dumps(
                {
                    "session_id": session_id,
                    "available": True,
                    "coverage_ratio": 0.5,
                    "items": [],
                    "summary": {
                        "total": 4,
                        "discussed": 2,
                        "not_discussed": 2,
                        "not_judged": 3,
                    },
                }
            ),
            encoding="utf-8",
        )
        result_dir = results_dir() / session_id
        result_dir.mkdir(parents=True, exist_ok=True)
        (result_dir / "result.json").write_text(
            json.dumps(
                {
                    "overall_score": 82,
                    "tips_verdict": {"verdict": "STRONG_HIRE"},
                    "kpi_scores": [{"name": "Technical Depth"}],
                    "question_results": [{"question_id": "q1"}],
                }
            ),
            encoding="utf-8",
        )

        body = client.get(f"/api/recorded-interviews/{session_id}").json()
        assert body["status"] == "completed"
        assert body["completed_stages"] == [
            "uploaded",
            "detecting_questions",
            "analyzing_video",
            "matching_cv",
            "matching_jd",
            "fusing_analysis",
            "generating_report",
        ]

        stages = {
            entry["stage"]: entry
            for entry in client.get(
                f"/api/recorded-interviews/{session_id}/artifacts"
            ).json()["stages"]
        }
        assert stages["matching_cv"]["summary"] == {
            "available": True,
            "discussed": 2,
            "total": 4,
            "coverage_ratio": 0.5,
            "not_discussed": 2,
            "not_judged": 3,
        }
        assert stages["matching_jd"]["summary"]["scored_answers"] == 1
        assert stages["fusing_analysis"]["summary"] == {
            "timeline_entries": 2,
            "has_final_verdict": True,
        }
        assert stages["generating_report"]["summary"]["overall_score"] == 82

    def test_failed_content_pipeline_surfaces_as_an_error(
        self, client, monkeypatch, tmp_path
    ):
        monkeypatch.setenv("COMMIO_PROJECT_ROOT", str(tmp_path))
        from agents import recorded_interview
        from utils.paths import session_dir, session_tips_output_dir

        session_id = "b81d5c37-6e24-4f19-a0d8-77c3e95b1f60"
        cv_path, video_path = recorded_interview.upload_paths(
            session_id, "candidate.txt", "interview.mp4"
        )
        cv_path.write_text("Skills:\nPython", encoding="utf-8")
        video_path.write_bytes(b"test video")
        session = recorded_interview.create_session(
            session_id=session_id,
            role="AI Engineer",
            company="Example Company",
            job_description="Requirements:\nPython",
            cv_path=cv_path,
            video_path=video_path,
        )
        session["handoff"] = {"ready": True, "pipeline": "tips", "inputs": {}}
        session["status"] = "detecting_questions"
        recorded_interview._write_session(session_id, session)

        output_dir = session_tips_output_dir(session_id)
        output_dir.mkdir(parents=True, exist_ok=True)
        (session_dir(session_id) / "state.json").write_text(
            json.dumps({"sessionId": session_id, "status": "failed", "error": "TIPS crashed."}),
            encoding="utf-8",
        )

        body = client.get(f"/api/recorded-interviews/{session_id}").json()
        assert body["status"] == "error"
        assert body["error"] == "TIPS crashed."


# ─── Transcription ────────────────────────────────────────────────────────


class TestTranscribeRoute:
    def test_returns_structured_transcription(self, client, monkeypatch):
        captured = {}

        def fake_analysis(session_id, audio_path=None, **kwargs):
            captured["session_id"] = session_id
            captured["audio_path"] = audio_path
            return ASR_SAMPLE

        monkeypatch.setattr(backend_main, "analyze_candidate_audio", fake_analysis)

        response = client.post("/api/interview/session-123/transcribe")
        assert response.status_code == 200

        body = response.json()
        assert body["success"] is True
        assert body["session_id"] == "session-123"
        assert body["transcription"]["segments"]
        assert body["speech_metrics"]["words_per_minute"] == 142.0
        assert body["speech_metrics"]["pause_count"] == 8
        assert body["speech_metrics"]["filler_count"] == 6
        assert captured["session_id"] == "session-123"
        assert captured["audio_path"] is None

    def test_accepts_an_explicit_audio_path(self, client, monkeypatch):
        seen = {}

        def fake_analysis(session_id, audio_path=None, **kwargs):
            seen["audio_path"] = audio_path
            return ASR_SAMPLE

        monkeypatch.setattr(backend_main, "analyze_candidate_audio", fake_analysis)
        response = client.post(
            "/api/interview/session-123/transcribe", json={"audio_path": "custom.wav"}
        )
        assert response.status_code == 200
        assert seen["audio_path"] == "custom.wav"

    @pytest.mark.parametrize(
        "code,status",
        [
            ("CANDIDATE_AUDIO_NOT_FOUND", 404),
            ("AUDIO_CORRUPT", 422),
            ("AUDIO_EMPTY", 422),
            ("ASR_EMPTY_TRANSCRIPT", 422),
            ("ASR_MODEL_LOAD_FAILED", 503),
            ("ASR_OUT_OF_MEMORY", 503),
            ("FFMPEG_UNAVAILABLE", 503),
            ("ASR_GENERATION_FAILED", 500),
        ],
    )
    def test_errors_map_to_meaningful_status_codes(
        self, client, monkeypatch, code, status
    ):
        def boom(session_id, audio_path=None, **kwargs):
            raise SpeechError(code, "A clean, user-facing message.")

        monkeypatch.setattr(backend_main, "analyze_candidate_audio", boom)

        response = client.post("/api/interview/session-123/transcribe")
        assert response.status_code == status

        body = response.json()
        assert body["success"] is False
        assert body["error"]["code"] == code
        assert "Traceback" not in json.dumps(body)
        assert "File \"" not in json.dumps(body)

    def test_speech_error_includes_details_when_present(self, client, monkeypatch):
        def boom(session_id, audio_path=None, **kwargs):
            raise SpeechError(
                "ASR_GENERATION_FAILED",
                "The speech recognition model failed on this audio segment.",
                details="RuntimeError: CUDA error: out of memory",
            )

        monkeypatch.setattr(backend_main, "analyze_candidate_audio", boom)

        response = client.post("/api/interview/session-123/transcribe")
        assert response.status_code == 500

        body = response.json()
        assert body["success"] is False
        assert body["error"]["code"] == "ASR_GENERATION_FAILED"
        assert body["error"]["details"] == "RuntimeError: CUDA error: out of memory"

    def test_speech_error_omits_details_when_absent(self, client, monkeypatch):
        def boom(session_id, audio_path=None, **kwargs):
            raise SpeechError("ASR_EMPTY_TRANSCRIPT", "No speech was recognised.")

        monkeypatch.setattr(backend_main, "analyze_candidate_audio", boom)

        response = client.post("/api/interview/session-123/transcribe")
        assert response.status_code == 422

        body = response.json()
        assert "details" not in body["error"]

    def test_unexpected_errors_do_not_leak_stack_traces(self, client, monkeypatch):
        def boom(session_id, audio_path=None, **kwargs):
            raise RuntimeError("internal detail /secret/path.py line 42")

        monkeypatch.setattr(backend_main, "analyze_candidate_audio", boom)

        response = client.post("/api/interview/session-123/transcribe")
        assert response.status_code == 500

        body = response.json()
        assert body["error"]["code"] == "ASR_UNEXPECTED_ERROR"
        assert "secret" not in json.dumps(body)

    def test_invalid_session_id_is_rejected(self, client, monkeypatch):
        def fake_analysis(session_id, audio_path=None, **kwargs):
            raise ValueError("session_id must be a simple identifier")

        monkeypatch.setattr(backend_main, "analyze_candidate_audio", fake_analysis)

        response = client.post("/api/interview/..%2F..%2Fescape/transcribe")
        assert response.status_code in (400, 404)

    def test_missing_asr_layer_returns_503(self, client, monkeypatch):
        monkeypatch.setattr(backend_main, "analyze_candidate_audio", None)
        response = client.post("/api/interview/session-123/transcribe")
        assert response.status_code == 503


# ─── Reading persisted speech output ──────────────────────────────────────


class TestSpeechReadRoute:
    def test_returns_404_when_no_transcript_exists(self, client, monkeypatch, tmp_path):
        monkeypatch.setenv("COMMIO_PROJECT_ROOT", str(tmp_path))

        response = client.get("/api/interview/session-missing/speech")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "TRANSCRIPT_NOT_FOUND"

    def test_returns_the_persisted_outputs(self, client, monkeypatch, tmp_path):
        monkeypatch.setenv("COMMIO_PROJECT_ROOT", str(tmp_path))

        from utils.paths import session_tips_output_dir

        output_dir = session_tips_output_dir("session-read")
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "transcript.json").write_text(
            json.dumps(
                {
                    "session_id": "session-read",
                    "status": "completed",
                    "text": "مرحبا Python",
                    "segments": [{"id": 0, "start": 0.0, "end": 2.0, "text": "مرحبا"}],
                }
            ),
            encoding="utf-8",
        )
        (output_dir / "speech_metrics.json").write_text(
            json.dumps({"basic": {"words_per_minute": 142.0}}), encoding="utf-8"
        )
        (output_dir / "speech_timeline.json").write_text(
            json.dumps({"event_count": 0, "events": []}), encoding="utf-8"
        )

        response = client.get("/api/interview/session-read/speech")
        assert response.status_code == 200

        body = response.json()
        assert body["success"] is True
        assert body["transcription"]["text"] == "مرحبا Python"
        assert body["speech_metrics"]["basic"]["words_per_minute"] == 142.0
        assert body["speech_timeline"]["events"] == []

    def test_post_requires_a_json_body(self, client):
        response = client.post("/api/interview/session-1/transcribe", content=b"not json")
        assert response.status_code in (400, 422)


# ─── Unified analysis ─────────────────────────────────────────────────────


class TestAnalyzeRoute:
    def test_returns_unified_analysis(self, client, monkeypatch):
        monkeypatch.setattr(
            backend_main,
            "run_unified_analysis",
            lambda session_id, **kwargs: {
                "session_id": session_id,
                "speech": {"available": True, **ASR_SAMPLE},
                "visual": {"available": True, "segment_count": 214},
                "content": {"available": True, "question_count": 6},
                "evidence_layer": {"measured": {"speech": {"words_per_minute": 142.0}}},
            },
        )

        response = client.post("/api/interview/session-123/analyze")
        assert response.status_code == 200

        body = response.json()
        assert body["success"] is True
        assert body["analysis"]["visual"]["available"] is True
        assert body["analysis"]["content"]["available"] is True
        assert body["analysis"]["speech"]["available"] is True
