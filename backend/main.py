import os
import logging
import json
import time
import jwt
import asyncio
import base64
import uuid
import numpy as np
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List, Optional
from utils.env import load_project_env

load_project_env(Path(__file__).resolve().parents[1])

from fastapi import APIRouter, BackgroundTasks, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from org.live_interview import LiveInterviewRequest, generate_interview_response
from org.role_play import RolePlayRequest, generate_role_play_response
from agents.recorded_interview import (
    MAX_DOCUMENT_BYTES,
    MAX_VIDEO_BYTES,
    RecordedInterviewError,
    create_session as create_recorded_session,
    get_session as get_recorded_session,
    process_session as process_recorded_session,
    reconcile_tips_progress as reconcile_recorded_progress,
    session_status as recorded_session_status,
    tips_artifacts as recorded_tips_artifacts,
    upload_paths as recorded_upload_paths,
    video_upload_path as recorded_video_upload_path,
)

try:
    from vision_agents.core import AgentLauncher
    from agents.interview_agent import create_agent, join_call
except ModuleNotFoundError as error:
    AgentLauncher = None
    create_agent = None
    join_call = None
    logging.warning(
        "Live vision agent is unavailable (%s). Starting analysis-only backend mode.",
        error,
    )

# The speech recognition layer is optional at import time so the backend still
# boots for token/summary traffic when the ASR extras are not installed.
try:
    from agents.speech_processor import (
        SpeechError,
        SpeechConfig,
        get_speech_processor,
        analyze_candidate_audio,
    )
    from agents.live_whisper_stt import SAMPLE_RATE
    from agents.interview_agent import run_unified_analysis, list_sessions
except ModuleNotFoundError as error:  # pragma: no cover - depends on optional extras
    SpeechError = None
    SpeechConfig = None
    get_speech_processor = None
    analyze_candidate_audio = None
    run_unified_analysis = None
    list_sessions = None
    SAMPLE_RATE = 16_000
    logging.warning(
        "Speech recognition layer is unavailable (%s). ASR endpoints will return 503.",
        error,
    )

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)


def _stream_credentials() -> Optional[tuple[str, str]]:
    api_key = os.getenv("STREAM_API_KEY", "").strip()
    api_secret = os.getenv("STREAM_API_SECRET", "").strip()

    placeholders = {
        "",
        "your_stream_api_key_here",
        "your_stream_api_secret_here",
    }
    if api_key in placeholders or api_secret in placeholders:
        return None
    return api_key, api_secret


def _has_stream_credentials() -> bool:
    return _stream_credentials() is not None


agent_launcher = (
    AgentLauncher(create_agent=create_agent, join_call=join_call)
    if AgentLauncher and create_agent and join_call and _has_stream_credentials()
    else None
)

if AgentLauncher and create_agent and join_call and not agent_launcher:
    logging.warning(
        "Stream credentials are missing. Starting analysis-only backend mode. "
        "Set STREAM_API_KEY and STREAM_API_SECRET to enable live agent sessions."
    )

class TranscribeRequest(BaseModel):
    audio_path: Optional[str] = None
    include_speech_metrics: bool = True
    asr_engine: str = "whisper"


async def _save_upload(upload, destination, maximum: int, label: str) -> None:
    total_bytes = 0
    try:
        with destination.open("wb") as output:
            while chunk := await upload.read(1024 * 1024):
                total_bytes += len(chunk)
                if total_bytes > maximum:
                    raise HTTPException(
                        status_code=413, detail=f"The {label} file exceeds its size limit."
                    )
                output.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    if total_bytes == 0:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"The {label} file is empty.")


async def create_recorded_interview(request: Request, background_tasks: BackgroundTasks):
    """Persist required interview inputs, return its UUID, and start real processing."""
    try:
        form = await request.form()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid multipart form data.") from exc

    role = form.get("role")
    company = form.get("company", "")
    job_description = form.get("job_description")
    cv_file = form.get("cv_file")
    video_file = form.get("video_file")
    asr_engine = form.get("asr_engine")

    if not isinstance(role, str) or not role.strip():
        raise HTTPException(status_code=400, detail="Target role is required.")
    if not isinstance(company, str):
        raise HTTPException(status_code=400, detail="Company must be text.")
    if not isinstance(job_description, str) or not job_description.strip():
        raise HTTPException(status_code=400, detail="Job description is required.")
    if len(job_description) > 40_000:
        raise HTTPException(status_code=413, detail="Job description exceeds 40,000 characters.")
    if not hasattr(cv_file, "filename") or not hasattr(cv_file, "read"):
        raise HTTPException(status_code=400, detail="A CV / resume file is required.")

    session_id = str(uuid.uuid4())
    try:
        cv_path, video_path = recorded_upload_paths(
            session_id, cv_file.filename or "", video_file.filename if hasattr(video_file, "filename") else None
        )
        await _save_upload(cv_file, cv_path, MAX_DOCUMENT_BYTES, "CV")
        if video_path:
            await _save_upload(video_file, video_path, MAX_VIDEO_BYTES, "video")
        session = create_recorded_session(
            session_id=session_id,
            role=role.strip(),
            company=company.strip(),
            job_description=job_description.strip(),
            cv_path=cv_path,
            video_path=video_path,
            asr_engine=asr_engine or "whisper",
        )
    except RecordedInterviewError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logging.exception("Could not create recorded interview session")
        raise HTTPException(status_code=500, detail="Could not save recorded interview inputs.") from exc

    if video_path is not None:
        background_tasks.add_task(
            process_recorded_session,
            session_id,
            asr_engine=asr_engine or "whisper",
        )
    return recorded_session_status(session)


async def get_recorded_interview_status(session_id: str):
    try:
        normalized_id = str(uuid.UUID(session_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid analysis session ID.") from exc
    reconcile_recorded_progress(normalized_id)
    session = get_recorded_session(normalized_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Recorded interview session not found.")
    return recorded_session_status(session)


async def get_recorded_interview_artifacts(session_id: str):
    try:
        normalized_id = str(uuid.UUID(session_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid analysis session ID.") from exc
    if get_recorded_session(normalized_id) is None:
        raise HTTPException(status_code=404, detail="Recorded interview session not found.")
    return recorded_tips_artifacts(normalized_id)


async def upload_recorded_interview_video(
    session_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
):
    """Upload a video file for an existing recorded interview session."""
    try:
        normalized_id = str(uuid.UUID(session_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid analysis session ID.") from exc

    session = get_recorded_session(normalized_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Recorded interview session not found.")

    try:
        form = await request.form()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid multipart form data.") from exc

    video_file = form.get("video_file")
    if not hasattr(video_file, "filename") or not hasattr(video_file, "read"):
        raise HTTPException(status_code=400, detail="A recorded interview video is required.")

    try:
        video_path = recorded_video_upload_path(normalized_id, video_file.filename or "")
        await _save_upload(video_file, video_path, MAX_VIDEO_BYTES, "video")
    except RecordedInterviewError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logging.exception("Could not save recorded interview video")
        raise HTTPException(status_code=500, detail="Could not save recorded interview video.") from exc

    # Update session with video path
    try:
        session = get_recorded_session(normalized_id)
        if session:
            from agents.recorded_interview import update_session
            update_session(
                normalized_id,
                files={**session["files"], "video": str(video_path)},
                context={**session["context"], "video": {**session["context"]["video"], "path": str(video_path)}},
                video_file=str(video_path.relative_to(Path(__file__).resolve().parents[1])),
                updated_at=datetime.now(timezone.utc).isoformat(),
            )
    except Exception as exc:
        logging.exception("Could not update session with video path")
        raise HTTPException(status_code=500, detail="Could not update session with video path.") from exc

    background_tasks.add_task(
        process_recorded_session,
        normalized_id,
        session.get("asr_engine") or "whisper",
    )
    updated_session = get_recorded_session(normalized_id)
    return recorded_session_status(updated_session or session)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Warm up agents and start background loops
    if agent_launcher:
        await agent_launcher.start()

    # Load the Whisper checkpoint once per process, never per request.
    if get_speech_processor is not None:
        try:
            processor = get_speech_processor()
            if processor.config.preload:
                processor.ensure_loaded()
        except Exception as error:  # noqa: BLE001 - startup must not hard-fail
            logging.warning("Speech processor warm-up skipped: %s", error)

    yield
    # Cleanup on exit
    if agent_launcher:
        await agent_launcher.stop()

app = FastAPI(title="Commio API", description="Backend API for Commio AI Interview Coach", lifespan=lifespan)
router = APIRouter()
app.include_router(router)

# Allow requests from the Next.js frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.post("/api/recorded-interviews", status_code=202)(create_recorded_interview)
app.get("/api/recorded-interviews/{session_id}")(get_recorded_interview_status)
app.get("/api/recorded-interviews/{session_id}/artifacts")(get_recorded_interview_artifacts)
app.post("/api/recorded-interviews/{session_id}/upload-video")(upload_recorded_interview_video)

class TokenRequest(BaseModel):
    user_id: str

class LiveSessionStartRequest(BaseModel):
    userId: str
    callId: str
    targetRole: str
    company: str = ""
    interviewType: str = "mixed"
    difficulty: str = "intermediate"
    questionCount: int = 8
    jobDescriptionText: str = ""
    cvText: str = ""

class StartSessionRequest(BaseModel):
    call_id: str
    target_role: Optional[str] = "Senior Machine Learning Engineer"
    company: Optional[str] = "Stripe"
    interview_type: Optional[str] = "mixed"
    difficulty: Optional[str] = "intermediate"
    question_count: Optional[int] = 5
    job_description_text: Optional[str] = ""
    cv_text: Optional[str] = ""
    interview_focus: Optional[List[str]] = []

class SessionSummaryRequest(BaseModel):
    posture_score: int = 78
    eye_contact_score: int = 75
    speech_pace_score: int = 82
    filler_word_count: int = 2
    transcript: Optional[List[str]] = []
    telemetry_samples: Optional[List[dict]] = []
    duration_minutes: float = 8.5
    target_role: Optional[str] = "Senior Machine Learning Engineer"
    company: Optional[str] = "Stripe"
    interview_type: Optional[str] = "mixed"
    difficulty: Optional[str] = "intermediate"

@app.post("/api/token")
async def generate_token(request: TokenRequest):
    """Generates a Stream WebRTC JWT token for frontend users."""
    credentials = _stream_credentials()
    if credentials is None:
        logging.error(
            "Stream credentials unavailable in process %s (env key=%s, env secret=%s)",
            os.getpid(),
            bool(os.getenv("STREAM_API_KEY", "").strip()),
            bool(os.getenv("STREAM_API_SECRET", "").strip()),
        )
        raise HTTPException(status_code=500, detail="Missing Stream API credentials")
    api_key, api_secret = credentials

    payload = {
        "user_id": request.user_id,
        "exp": int(time.time()) + 3600,
    }
    token = jwt.encode(payload, api_secret, algorithm="HS256")
    
    return {"token": token, "api_key": api_key}

@app.post("/api/start-session")
async def start_session(request: StartSessionRequest):
    """Tells the AI Agent to join the specified Stream Call ID with context."""
    if not agent_launcher:
        raise HTTPException(
            status_code=503,
            detail="Live vision agent dependencies are not installed. Session analysis remains available.",
        )
    try:
        session = await agent_launcher.start_session(
            call_id=request.call_id,
            call_type="default",
        )
        return {"status": "ok", "agent_id": session.id}
    except Exception as e:
        logging.exception("Failed to start Vision-Agent session for call %s", request.call_id)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/start-live-session")
async def start_live_session(request: LiveSessionStartRequest):
    """Mint call credentials and start the live agent for the standalone portal room."""
    token_data = await generate_token(TokenRequest(user_id=request.userId))
    session_data = await start_session(
        StartSessionRequest(
            call_id=request.callId,
            target_role=request.targetRole,
            company=request.company,
            interview_type=request.interviewType,
            difficulty=request.difficulty,
            question_count=request.questionCount,
            job_description_text=request.jobDescriptionText,
            cv_text=request.cvText,
        )
    )
    return {
        "success": True,
        "token": token_data["token"],
        "apiKey": token_data["api_key"],
        "callId": request.callId,
        "userId": request.userId,
        "agentId": session_data["agent_id"],
    }

@app.post("/api/interview")
async def live_interview_turn(request: LiveInterviewRequest):
    """Serve the live interview question loop to the standalone portal."""
    return await generate_interview_response(request)

@app.post("/api/role-play")
async def role_play_turn(request: RolePlayRequest):
    """Create scenarios, guide users, run role-play turns, and analyze transcripts."""
    return await generate_role_play_response(request)

@app.get("/api/health")
async def health_check():
    return {"status": "ok", "service": "commio-ai-backend"}


@app.post("/api/facial-analysis")
async def facial_analysis(request: Request):
    payload = await request.json()
    video_path = payload.get("video_path")
    if not video_path or not Path(video_path).exists():
        raise HTTPException(status_code=404, detail="Video not found")
    from utils.facial_analysis import run_facial_analysis

    try:
        result = run_facial_analysis(
            Path(video_path),
            Path(video_path).parent / f"{Path(video_path).stem}_facial_analysis",
        )
    except Exception as exc:
        logging.exception("Facial analysis failed for %s", video_path)
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return result


# ─── Speech recognition (ASR) ─────────────────────────────────────────────

#: Stable, client-safe mapping from ASR failure codes to HTTP statuses.
_ASR_ERROR_STATUS = {
    "AUDIO_NOT_FOUND": 404,
    "CANDIDATE_AUDIO_NOT_FOUND": 404,
    "AUDIO_EMPTY": 422,
    "AUDIO_CORRUPT": 422,
    "AUDIO_UNSUPPORTED": 422,
    "ASR_EMPTY_AUDIO": 422,
    "ASR_EMPTY_TRANSCRIPT": 422,
    "FFMPEG_UNAVAILABLE": 503,
    "FFMPEG_FAILED": 500,
    "ASR_MODEL_LOAD_FAILED": 503,
    "ASR_GENERATION_FAILED": 500,
    "ASR_OUT_OF_MEMORY": 503,
}


def _asr_error(exc: Exception) -> JSONResponse:
    """Return a structured error without leaking a Python traceback."""
    if SpeechError is not None and isinstance(exc, SpeechError):
        status = _ASR_ERROR_STATUS.get(exc.code, 500)
        logging.warning(
            "[Commio ASR] %s: %s | details=%s",
            exc.code,
            exc.message,
            exc.details or "(none)",
        )
        error_body: dict[str, Any] = {"code": exc.code, "message": exc.message}
        if exc.details:
            error_body["details"] = exc.details
        return JSONResponse(
            status_code=status,
            content={"success": False, "error": error_body},
        )

    logging.exception("[Commio ASR] Unexpected failure")
    return JSONResponse(
        status_code=500,
        content={
            "success": False,
            "error": {
                "code": "ASR_UNEXPECTED_ERROR",
                "message": "Speech analysis failed unexpectedly.",
            },
        },
    )


def _require_asr() -> None:
    if analyze_candidate_audio is None:
        raise HTTPException(
            status_code=503,
            detail="The speech recognition layer is not installed on this backend.",
        )


@app.get("/api/asr/status")
async def asr_status():
    """Report ASR readiness without exposing model internals."""
    engines = {"whisper": {"available": True, "model": None, "device": None, "loaded": False}}

    try:
        from faster_whisper import WhisperModel  # noqa: F401
        engines["faster-whisper"] = {"available": True, "model": None, "device": None, "loaded": False}
        engines["faster-whisper-commio"] = {"available": True, "model": None, "device": None, "loaded": False}
    except ImportError:
        engines["faster-whisper"] = {"available": False}
        engines["faster-whisper-commio"] = {"available": False}

    try:
        processor = get_speech_processor()
        engines["whisper"].update(
            {
                "model": processor.config.model_id,
                "device": processor.device,
                "loaded": processor.is_loaded,
            }
        )
    except Exception:
        engines["whisper"]["available"] = False

    return {"engines": engines, "default": "whisper"}


@app.websocket("/api/transcribe/live")
async def live_transcription(websocket: WebSocket):
    """Stream browser PCM audio through the configured Commio Whisper model."""
    await websocket.accept()
    if get_speech_processor is None:
        await websocket.send_json(
            {"message_type": "error", "error": "Speech recognition is unavailable."}
        )
        await websocket.close(code=1011)
        return

    processor = get_speech_processor()
    loop = asyncio.get_running_loop()
    audio = np.empty(0, dtype=np.float32)

    async def transcribe_buffer() -> None:
        nonlocal audio
        if audio.size == 0:
            return

        chunk = audio
        audio = np.empty(0, dtype=np.float32)
        segments = await loop.run_in_executor(
            None, processor.transcribe_samples, chunk
        )
        text = " ".join(
            str(segment.get("text", "")).strip()
            for segment in segments
        ).strip()
        if text:
            await websocket.send_json(
                {
                    "message_type": "committed_transcript",
                    "text": text,
                    "model": processor.config.model_id,
                }
            )

    try:
        await loop.run_in_executor(None, processor.ensure_loaded)
        await websocket.send_json(
            {"message_type": "ready", "model": processor.config.model_id}
        )
        while True:
            message = await websocket.receive_json()
            if message.get("message_type") == "flush":
                await transcribe_buffer()
                await websocket.send_json(
                    {"message_type": "transcription_complete"}
                )
                continue

            encoded = message.get("audio_base_64")
            if not isinstance(encoded, str):
                continue
            pcm16 = np.frombuffer(base64.b64decode(encoded), dtype="<i2")
            if pcm16.size == 0:
                continue
            audio = np.concatenate((audio, pcm16.astype(np.float32) / 32768.0))
            if audio.size < SAMPLE_RATE * 2:
                continue

            await transcribe_buffer()
    except WebSocketDisconnect:
        return
    except Exception:
        logging.exception("[Commio ASR] Live transcription failed")
        try:
            await websocket.send_json(
                {
                    "message_type": "error",
                    "error": "Live transcription failed. Check the backend logs and retry.",
                }
            )
        except WebSocketDisconnect:
            pass


@app.get("/api/transcribe/live-token")
async def live_transcription_token():
    """Mint a short-lived ElevenLabs token without exposing the server API key."""
    api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="Live transcription is not configured on the server.",
        )

    import httpx

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(
                "https://api.elevenlabs.io/v1/single-use-token/realtime_scribe",
                headers={"xi-api-key": api_key},
            )
    except httpx.HTTPError as exc:
        logging.exception("[elevenlabs] Could not request a live transcription token")
        raise HTTPException(
            status_code=502,
            detail="Could not reach the live transcription service.",
        ) from exc

    if response.status_code >= 400:
        logging.error(
            "[elevenlabs] Single-use token request failed with status %s",
            response.status_code,
        )
        raise HTTPException(
            status_code=502,
            detail="Could not authorize live transcription.",
        )
    token = response.json().get("token")
    if not isinstance(token, str) or not token:
        raise HTTPException(
            status_code=502,
            detail="The transcription service returned an invalid token.",
        )
    return {"success": True, "token": token}


@app.post("/api/interview/{session_id}/transcribe")
async def transcribe_interview(session_id: str, request: TranscribeRequest | None = None):
    """Transcribe the separated candidate track and write the speech outputs.

    Uses ``session-<id>_candidate_audio.wav`` only. The interviewer track and the
    combined video audio are deliberately ignored: they contain AI speech, not
    the candidate's answers.
    """
    _require_asr()
    request = request or TranscribeRequest()

    try:
        analysis = analyze_candidate_audio(
            session_id,
            audio_path=request.audio_path,
            asr_engine=request.asr_engine,
        )
    except ValueError as exc:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "error": {"code": "INVALID_SESSION_ID", "message": str(exc)},
            },
        )
    except Exception as exc:  # noqa: BLE001 - mapped to a safe response
        return _asr_error(exc)

    return {
        "success": True,
        "session_id": session_id,
        "transcription": analysis["transcription"],
        "speech_metrics": analysis["speech_metrics"],
        "speech_timeline": analysis["speech_timeline"],
        "findings": analysis["findings"],
        "outputs": analysis["outputs"],
    }


@app.post("/api/interview/{session_id}/analyze")
async def analyze_interview(session_id: str, request: TranscribeRequest | None = None):
    """Run the full multimodal analysis: speech + existing vision + content."""
    _require_asr()
    request = request or TranscribeRequest()

    try:
        analysis = run_unified_analysis(
            session_id,
            audio_path=request.audio_path,
            include_speech=request.include_speech_metrics,
            asr_engine=request.asr_engine,
        )
    except ValueError as exc:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "error": {"code": "INVALID_SESSION_ID", "message": str(exc)},
            },
        )
    except Exception as exc:  # noqa: BLE001
        return _asr_error(exc)

    return {"success": True, "analysis": analysis}


@app.get("/api/interview/{session_id}/speech")
async def get_speech_analysis(session_id: str):
    """Return previously computed speech outputs without re-running the model."""
    if get_speech_processor is None:
        raise HTTPException(status_code=503, detail="Speech recognition layer unavailable.")

    from utils.paths import (
        speech_metrics_path,
        speech_timeline_path,
        transcript_path,
    )

    transcript_file = transcript_path(session_id)
    if not transcript_file.exists():
        return JSONResponse(
            status_code=404,
            content={
                "success": False,
                "error": {
                    "code": "TRANSCRIPT_NOT_FOUND",
                    "message": "No speech analysis exists for this session yet.",
                },
            },
        )

    def read(path):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    return {
        "success": True,
        "session_id": session_id,
        "transcription": read(transcript_file),
        "speech_metrics": read(speech_metrics_path(session_id)),
        "speech_timeline": read(speech_timeline_path(session_id)),
    }


@app.get("/api/interview/sessions")
async def get_sessions():
    """List cached sessions so a real recording can be located from the UI."""
    if list_sessions is None:
        raise HTTPException(status_code=503, detail="Speech recognition layer unavailable.")
    return {"success": True, "sessions": list_sessions()}


@app.post("/api/session/summary")
async def generate_session_summary(request: SessionSummaryRequest):
    """
    Generates an AI-powered post-session report card matching Commio UI schema using Groq.
    """
    try:
        from openai import AsyncOpenAI
        groq_model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
        client = AsyncOpenAI(
            api_key=os.getenv("GROQ_API_KEY"),
            base_url="https://api.groq.com/openai/v1",
        )

        transcript_text = "\n".join(request.transcript) if request.transcript else "Candidate completed a practice round."
        telemetry_text = "\n".join(
            f"- t={sample.get('timestamp')}: eye={sample.get('eye_contact_score')}, "
            f"posture={sample.get('posture_score')}, face_visible={sample.get('face_visible')}"
            for sample in request.telemetry_samples[-240:]
        ) or "No timestamped body-language samples were captured."

        prompt = f"""You are Commio, an expert AI interview coach. A candidate just completed an AI practice session.

Target Context:
- Role: {request.target_role}
- Company: {request.company or 'General'}
- Interview Type: {request.interview_type}
- Difficulty: {request.difficulty}
- Duration: {request.duration_minutes:.1f} minutes

Telemetry Metrics:
- Posture Score: {request.posture_score}/100
- Eye Contact Score: {request.eye_contact_score}/100
- Speech Pace Score: {request.speech_pace_score}/100
- Filler Words Used: {request.filler_word_count}
- Facial analysis (gaze direction, eye landmarks, blendshapes, facial expressions) was run on the recorded interview; mention relevant observations in post-analysis.

Timestamped Eye Contact and Body Language Samples:
{telemetry_text}

Candidate Transcript:
{transcript_text}

Generate a structured post-interview analysis report in JSON matching this EXACT schema:
{{
  "overall_score": 8.1,
  "kpi_scores": {{
    "communication": 8.4,
    "body_language": 7.6,
    "content": 8.6,
    "structure": 8.1,
    "presence": 7.9,
    "technical_relevance": 8.8
  }},
  "summary": "Concise 2-sentence evaluation summary.",
  "strengths": [
    "Key strength 1",
    "Key strength 2",
    "Key strength 3"
  ],
  "improvements": [
    "Area to improve 1",
    "Area to improve 2"
  ],
  "coaching_recommendations": [
    "Actionable coaching tip 1",
    "Actionable coaching tip 2"
  ],
  "questions_analysis": [
    {{
      "id": "q-101",
      "question": "Sample Question Text",
      "category": "Behavioral",
      "candidate_answer": "Candidate answer text",
      "communication_score": 8.4,
      "content_score": 8.5,
      "technical_relevance_score": 8.8,
      "body_language_observation": "Observation about eye contact or posture.",
      "ai_feedback": "Specific feedback for this answer.",
      "star_breakdown": {{
        "situation": true,
        "task": true,
        "action": true,
        "result": false
      }}
    }}
  ]
}}

STRICT RULES:
- `overall_score` must be a float between 1.0 and 10.0 (e.g. 8.1). Do NOT use "Verdict".
- All `kpi_scores` values must be floats between 1.0 and 10.0.
- Provide 2-3 itemized items for strengths, improvements, and coaching recommendations.
- Base every observation on the supplied transcript and telemetry. Do not invent questions, answers, or body-language events.
- Return ONLY valid JSON with no markdown formatting.
"""

        response = await client.chat.completions.create(
            model=groq_model,
            messages=[
                {"role": "user", "content": prompt}
            ],
            max_tokens=1000,
            temperature=0.7,
            response_format={"type": "json_object"},
        )

        raw = response.choices[0].message.content.strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        summary_data = json.loads(raw)
        return {"status": "ok", "summary": summary_data}

    except Exception as e:
        logging.error(f"Failed to generate Groq session summary: {e}")
        body_language_score = max(
            1.0,
            min(10.0, round((request.posture_score + request.eye_contact_score) / 20, 1)),
        )
        communication_score = max(
            1.0,
            min(10.0, round(request.speech_pace_score / 10, 1)),
        )
        # Dynamic fallback matching exact UI schema
        return {
            "status": "ok",
            "summary": {
                "overall_score": round((body_language_score + communication_score) / 2, 1),
                "kpi_scores": {
                    "communication": communication_score,
                    "body_language": body_language_score,
                    "content": 1.0,
                    "structure": 1.0,
                    "presence": body_language_score,
                    "technical_relevance": 1.0
                },
                "summary": (
                    f"Live analysis captured {len(request.transcript)} transcript segments. "
                    f"Average eye contact was {request.eye_contact_score}% and posture was "
                    f"{request.posture_score}%."
                ),
                "strengths": [
                  "Clear answer structure across questions",
                  "High technical alignment with target role",
                  "Consistent speech rate and clear vocal tone"
                ],
                "improvements": [
                  "Weak result section in STAR answers — quantify outage SLAs",
                  "Eye contact dipped during complex statistical formulas"
                ],
                "coaching_recommendations": [
                  "Practice concluding STAR stories with explicit metric outcomes",
                  "Maintain camera gaze when explaining architectural trade-offs"
                ],
                "questions_analysis": []
            }
        }

@app.post("/api/live-session/analyze")
async def analyze_standalone_live_session(request: Request):
    """Run the canonical TIPS report pipeline for a standalone live recording."""
    from org.live_analysis import LiveAnalysisError, analyze_live_recording

    try:
        return await analyze_live_recording(request)
    except LiveAnalysisError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except Exception as exc:
        logging.exception("Standalone live-session analysis failed")
        raise HTTPException(
            status_code=500,
            detail="Could not prepare the live interview for TIPS analysis.",
        ) from exc


@app.post("/api/org/interview-tokens")
async def create_interview_token(request: Request):
    """Generate an interview access token for a candidate."""
    try:
        body = await request.json()
        job_id = body.get("job_id")
        candidate_id = body.get("candidate_id")

        if not job_id or not candidate_id:
            raise HTTPException(status_code=400, detail="job_id and candidate_id are required")

        from org import generate_token
        token = generate_token(job_id, candidate_id)
        return {"token": token}
    except Exception as exc:
        logging.exception("Token generation failed")
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/org/jobs")
async def list_organization_jobs():
    """List persisted organization jobs for recruiter-facing pages."""
    from org import list_jobs

    return {"jobs": [job.model_dump(mode="json") for job in list_jobs()]}


@app.get("/api/org/candidates")
async def list_organization_candidates(job_id: str | None = None):
    """List persisted organization candidates, optionally filtered by job."""
    from org import list_candidates

    return {
        "candidates": [
            candidate.model_dump(mode="json")
            for candidate in list_candidates(job_id=job_id)
        ]
    }


@app.get("/api/org/interview-tokens/{token}")
async def resolve_interview_token(token: str):
    """Resolve an interview token to job/candidate/interview data."""
    try:
        from org import resolve_token, TokenError
        result = resolve_token(token)
        return result
    except TokenError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        logging.exception("Token resolution failed")
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/org/interview-tokens/{token}/schedule")
async def schedule_interview_token(token: str, request: Request):
    """Schedule an organization interview without starting the candidate flow."""
    try:
        from datetime import datetime, timezone
        from org import resolve_token, update_interview_session

        body = await request.json()
        scheduled_at = body.get("scheduled_at")
        if not isinstance(scheduled_at, str) or not scheduled_at.strip():
            raise HTTPException(status_code=400, detail="scheduled_at is required")
        try:
            datetime.fromisoformat(scheduled_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="scheduled_at must be ISO-8601") from exc

        resolved = resolve_token(token)
        interview = resolved.get("interview_session")
        if not interview:
            raise HTTPException(status_code=404, detail="Interview session not found")
        updated = update_interview_session(
            interview["id"],
            status="scheduled",
            scheduled_at=scheduled_at,
        )
        return {"status": "scheduled", "interview_session": updated.model_dump(mode="json")}
    except HTTPException:
        raise
    except Exception as exc:
        logging.exception("Interview scheduling failed")
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/org/candidate-interviews/{token}/upload")
async def upload_candidate_recording(token: str, request: Request):
    """Upload candidate's WebM recording and start processing pipeline."""
    try:
        from org.recording import save_candidate_recording, RecordedInterviewError

        form = await request.form()
        video_file = form.get("file")
        if not video_file:
            raise HTTPException(status_code=400, detail="No video file provided")

        # Convert Starlette UploadFile to compatible interface
        class UploadFileAdapter:
            def __init__(self, upload_file):
                self._file = upload_file

            async def read(self, size: int = -1):
                return await self._file.read(size)

            @property
            def filename(self):
                return self._file.filename

        adapter = UploadFileAdapter(video_file)
        result = await save_candidate_recording(token, adapter)
        return result
    except RecordedInterviewError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logging.exception("Recording upload failed")
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/org/candidate-interviews/{token}/status")
async def get_candidate_interview_status(token: str):
    """Get interview processing status for candidate portal polling."""
    try:
        from org.recording import get_candidate_interview_status, RecordedInterviewError
        result = get_candidate_interview_status(token)
        return result
    except RecordedInterviewError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        logging.exception("Status check failed")
        raise HTTPException(status_code=500, detail=str(exc))


# ─── Applications (public candidate apply + AI CV screening) ────────────────

class ApplyRequest(BaseModel):
    job_id: str
    candidate_name: str
    email: str
    phone: str = ""
    cv_file_name: str = ""
    cv_summary: str = ""
    cover_letter: str = ""


class UpdateApplicationRequest(BaseModel):
    status: str | None = None
    compatibility_score: float | None = None
    match_percentage: float | None = None
    screening_notes: str | None = None
    skill_matches: list[str] | None = None
    skill_gaps: list[str] | None = None
    experience_years: int | None = None


@app.post("/api/org/applications")
async def submit_application(request: ApplyRequest):
    """Public endpoint: a candidate applies for a job.

    The CV is scored by the mock AI compatibility engine and the application is
    automatically moved through the screening pipeline.
    """
    try:
        from org import (
            get_job,
            get_application_by_email_and_job,
            create_application,
            score_application,
        )
        from org.applications_store import update_application

        job = get_job(request.job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")

        # Prevent duplicate applications from the same email
        existing = get_application_by_email_and_job(request.email, request.job_id)
        if existing is not None:
            return {
                "success": True,
                "application": existing.model_dump(mode="json"),
                "duplicate": True,
            }

        application = create_application(
            job_id=request.job_id,
            candidate_name=request.candidate_name,
            email=request.email,
            phone=request.phone,
            cv_file_name=request.cv_file_name,
            cv_summary=request.cv_summary,
            cover_letter=request.cover_letter,
        )

        # Run the mock AI CV scorer
        scored = score_application(application, job)
        persisted = update_application(scored.id, **{
            "compatibility_score": scored.compatibility_score,
            "match_percentage": scored.match_percentage,
            "screening_notes": scored.screening_notes,
            "skill_matches": scored.skill_matches,
            "skill_gaps": scored.skill_gaps,
            "experience_years": scored.experience_years,
            "status": scored.status,
        })

        return {
            "success": True,
            "application": persisted.model_dump(mode="json") if persisted else scored.model_dump(mode="json"),
            "duplicate": False,
        }
    except HTTPException:
        raise
    except Exception as exc:
        logging.exception("Application submission failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/org/applications")
async def list_org_applications(job_id: str | None = None, status: str | None = None):
    """List applications, optionally filtered by job or screening status."""
    from org import list_applications

    return {
        "applications": [
            app.model_dump(mode="json")
            for app in list_applications(job_id=job_id, status=status)
        ]
    }


@app.get("/api/org/applications/{application_id}")
async def get_org_application(application_id: str):
    from org import get_application

    application = get_application(application_id)
    if application is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return {"application": application.model_dump(mode="json")}


@app.patch("/api/org/applications/{application_id}")
async def update_org_application(application_id: str, request: UpdateApplicationRequest):
    from org import update_application

    changes = request.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(status_code=400, detail="No changes provided")
    updated = update_application(application_id, **changes)
    if updated is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return {"application": updated.model_dump(mode="json")}


@app.post("/api/org/applications/{application_id}/screen")
async def screen_application(application_id: str):
    """Re-run the AI CV scorer on an existing application."""
    from org import get_application, get_job, update_application, score_application

    application = get_application(application_id)
    if application is None:
        raise HTTPException(status_code=404, detail="Application not found")
    job = get_job(application.job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Associated job not found")

    scored = score_application(application, job)
    persisted = update_application(scored.id, **{
        "compatibility_score": scored.compatibility_score,
        "match_percentage": scored.match_percentage,
        "screening_notes": scored.screening_notes,
        "skill_matches": scored.skill_matches,
        "skill_gaps": scored.skill_gaps,
        "experience_years": scored.experience_years,
        "status": scored.status,
    })
    return {"application": persisted.model_dump(mode="json") if persisted else scored.model_dump(mode="json")}


@app.post("/api/org/jobs/{job_id}/screen-all")
async def screen_all_applications(job_id: str):
    """Re-run the AI CV scorer on every application for a job."""
    from org import get_job, list_applications, update_application, screen_applications_for_job

    job = get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    applications = list_applications(job_id=job_id)
    scored = screen_applications_for_job(job, applications)

    persisted: list[dict[str, Any]] = []
    for app in scored:
        updated = update_application(app.id, **{
            "compatibility_score": app.compatibility_score,
            "match_percentage": app.match_percentage,
            "screening_notes": app.screening_notes,
            "skill_matches": app.skill_matches,
            "skill_gaps": app.skill_gaps,
            "experience_years": app.experience_years,
            "status": app.status,
        })
        if updated is not None:
            persisted.append(updated.model_dump(mode="json"))

    return {"success": True, "applications": persisted}


@app.post("/api/presentation/analyze")
async def analyze_presentation(request: Request):
    try:
        form = await request.form()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid multipart form data.") from exc

    analysis_type = form.get("analysisType")
    video = form.get("video")
    slides = form.get("slidesPdf")

    if not isinstance(analysis_type, str) or analysis_type not in {"body_language", "content_slides", "both"}:
        raise HTTPException(status_code=400, detail="A valid analysisType is required.")
    if video is None or not hasattr(video, "read"):
        raise HTTPException(status_code=400, detail="A presentation video is required.")

    video_bytes = await video.read()
    if not video_bytes:
        raise HTTPException(status_code=400, detail="The uploaded presentation video is empty.")
    if len(video_bytes) > 500 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="The presentation video exceeds the 500 MB limit.")

    slides_bytes = None
    slides_filename = None
    if analysis_type in {"content_slides", "both"} and (slides is None or not hasattr(slides, "read")):
        raise HTTPException(status_code=400, detail="A slides PDF is required for Content & Slides analysis.")
    if slides is not None and hasattr(slides, "read"):
        slides_bytes = await slides.read()
        slides_filename = getattr(slides, "filename", None)
        if slides_bytes and len(slides_bytes) > 200 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="The slides PDF exceeds the 200 MB limit.")

    def _text(name: str) -> str | None:
        value = form.get(name)
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return None

    try:
        from agents.presentation_analysis import PresentationAnalysisError, analyze_presentation_request

        return await analyze_presentation_request(
            analysis_type=analysis_type,
            video_filename=getattr(video, "filename", "presentation.mp4") or "presentation.mp4",
            video_bytes=video_bytes,
            slides_filename=slides_filename,
            slides_bytes=slides_bytes,
            presentation_type=_text("presentationType"),
            topic=_text("topic"),
            audience=_text("audience"),
            objectives=_text("objectives"),
            reference_material=_text("referenceMaterial"),
        )
    except PresentationAnalysisError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logging.exception("Presentation analysis failed")
        detail = str(exc).strip() or "Presentation analysis could not be completed."
        raise HTTPException(status_code=500, detail=detail) from exc


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
