import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from vision_agents.core import Agent, AgentLauncher, Runner, User
    from vision_agents.plugins import elevenlabs, openai, getstream, smart_turn, voicetut
except ModuleNotFoundError:  # pragma: no cover - optional runtime dependency
    Agent = None
    AgentLauncher = None
    Runner = None
    User = None
    elevenlabs = None
    openai = None
    getstream = None
    smart_turn = None
    voicetut = None

from agents.vision_processor import AceViewVisionProcessor
from agents.live_whisper_stt import LiveWhisperSTT
from agents.speech_processor import SpeechError, analyze_candidate_audio
from utils.paths import (
    project_root,
    session_tips_output_dir,
    sessions_dir,
    unified_analysis_path,
)
from utils.env import load_project_env

logger = logging.getLogger(__name__)

load_project_env(Path(__file__).resolve().parents[2])

BASE_SYSTEM_PROMPT = """You are Commio, a friendly real-time AI interview coach. Keep every reply under 2 sentences so voice delivery is fast.

Target Context:
- Target Role: {target_role}
- Company: {company}
- Interview Type: {interview_type}
- Difficulty: {difficulty}

Instructions:
- Ask ONE interview question at a time tailored to the target role and background.
- For behavioral questions, evaluate STAR framework (Situation, Task, Action, Result).
- For technical questions, adapt difficulty based on candidate's answers.
- React to what the user just said before asking the next question.
- Be warm and encouraging — never critical.
- Always reply in the same language the candidate uses (Arabic input → Egyptian Arabic reply, English input → English reply); never switch languages unless the candidate does.
- Always end your turn with a clear question to keep the conversation going.
"""

def setup_llm(model: str | None = None):
    """Groq OpenAI-compatible chat completions."""
    if openai is None:
        raise ModuleNotFoundError(
            "vision-agents is not installed in this environment; the LLM adapter is unavailable."
        )
    llm = openai.ChatCompletionsLLM(
        api_key=os.getenv("GROQ_API_KEY"),
        base_url="https://api.groq.com/openai/v1",
        model=model or os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
    )
    return llm

# Resolve model path relative to this file so it works regardless of CWD
_MODEL_PATH = str(Path(__file__).parent.parent / "yolo26n-pose.pt")

async def create_agent(**kwargs) -> Agent:
    if Agent is None or getstream is None or User is None or smart_turn is None:
        raise ModuleNotFoundError(
            "vision-agents is not installed in this environment; the live interview agent cannot be created."
        )

    tts_provider = os.getenv("TTS_PROVIDER", "voicetut").lower()
    if tts_provider == "voicetut":
        if voicetut is None:
            raise ModuleNotFoundError("voicetut plugin not available")
        tts_instance = voicetut.TTS(
            model_id=os.getenv("VOICETUT_MODEL_ID", "mohammedaly22/VoiceTut-TTS"),
            speaker=os.getenv("VOICETUT_SPEAKER", "Mohamed"),
            device=os.getenv("VOICETUT_DEVICE", "cuda"),
        )
    else:
        if elevenlabs is None:
            raise ModuleNotFoundError("elevenlabs plugin not available")
        tts_instance = elevenlabs.TTS(model_id=os.getenv("ELEVENLABS_MODEL_ID", "eleven_flash_v2_5"))

    target_role = kwargs.get("target_role", "Senior Machine Learning Engineer")
    company = kwargs.get("company", "Stripe")
    interview_type = kwargs.get("interview_type", "mixed")
    difficulty = kwargs.get("difficulty", "intermediate")

    instructions = BASE_SYSTEM_PROMPT.format(
        target_role=target_role,
        company=company or "General",
        interview_type=interview_type,
        difficulty=difficulty,
    )

    llm = setup_llm()

    agent = Agent(
        edge=getstream.Edge(),  # Low latency edge network
        agent_user=User(name="Commio AI Coach", id="commio_agent"),
        instructions=instructions,
        processors=[
            # Defaults (fps=5, imgsz=320, conf_threshold=0.15) live in
            # AceViewVisionProcessor.__init__; don't override them here or
            # detection coverage collapses on CPU.
            AceViewVisionProcessor(model_path=_MODEL_PATH, device=os.getenv("VISION_DEVICE", "cuda")),
        ],
        llm=llm,
        tts=tts_instance,
        stt=LiveWhisperSTT(),
        turn_detection=smart_turn.TurnDetection(),
    )

    return agent

# Common filler words for transcription counting
FILLER_WORDS = {"umm", "um", "hmm", "hm", "mm", "mhm", "uh", "like", "you know", "basically", "actually", "literally", "right", "so"}

async def join_call(agent: Agent, call_type: str, call_id: str, **kwargs) -> None:
    if Agent is None or getstream is None or User is None or smart_turn is None:
        raise ModuleNotFoundError(
            "vision-agents is not installed in this environment; live interview calls are unavailable."
        )

    import asyncio, time
    # This version of vision_agents emits UserTranscriptEvent (final transcript)
    # from vision_agents.core.agents.events. There is no partial-transcript event.
    from vision_agents.core.agents.events import UserTranscriptEvent

    call = await agent.create_call(
        call_type=call_type,
        call_id=call_id,
    )

    async with agent.join(call):
        _pace = {"words": 0, "speaking_secs": 0.0, "turn_start": None}

        async def on_transcript(event: UserTranscriptEvent):
            """Send final transcript with filler-word count and WPM pace score."""
            text = (event.text or "").strip()
            if not text:
                return
            normalized = text.lower()
            MULTI_WORD_FILLERS = ["you know"]
            filler_count = 0
            for phrase in MULTI_WORD_FILLERS:
                filler_count += len(re.findall(r'\b' + re.escape(phrase) + r'\b', normalized))
            single_fillers = FILLER_WORDS - set(MULTI_WORD_FILLERS)
            words = re.split(r'\W+', normalized)
            word_count = sum(1 for w in words if w)
            filler_count += sum(1 for w in words if w in single_fillers)

            _pace["words"] += word_count
            if _pace["turn_start"] is not None:
                _pace["speaking_secs"] += time.monotonic() - _pace["turn_start"]
                _pace["turn_start"] = None
            pace_score = 82
            if _pace["speaking_secs"] >= 3.0 and _pace["words"] >= 5:
                wpm = (_pace["words"] / _pace["speaking_secs"]) * 60
                pace_score = max(0, min(100, int((wpm - 50) / 80 * 100) if wpm <= 130 else int(100 - (wpm - 130) / 80 * 100)))
                logger.info(f"[Pace] {wpm:.0f} WPM → score={pace_score}")

            try:
                await agent.send_custom_event({
                    "type": "transcript",
                    "text": text,
                    "filler_count": filler_count,
                    "pace_score": pace_score,
                })
            except Exception:
                pass

        agent.subscribe(on_transcript)

        await asyncio.sleep(1.5)
        await agent.simple_response(
            "Hi, I am your Commio AI Interview Coach! "
            "Let us get started. Can you briefly walk me through your background "
            "and how your experience aligns with this role?"
        )

        await agent.finish()

# ─── Offline multimodal analysis ──────────────────────────────────────────
#
# Commio is multimodal. Whisper is only the speech recognition layer; the
# interview intelligence below is assembled from three independent analyses:
#
#     speech  -> SpeechProcessor (real ASR + measured delivery metrics)
#     visual  -> VisionProcessor / TIPS behavior metrics
#     content -> TIPS Q&A + relevance scores
#
# The TIPS outputs are read, never rewritten.

SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def _validate_session_id(session_id: str) -> str:
    """Reject anything that could escape the cache directory."""
    candidate = (session_id or "").strip()
    if not SESSION_ID_PATTERN.match(candidate) or candidate in {".", ".."}:
        raise ValueError("session_id must be a simple identifier")
    return candidate


def _read_json(path: Path) -> Optional[Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    """TIPS writes some outputs as JSON Lines."""
    records: List[Dict[str, Any]] = []
    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return records

    for line in content.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return records


def load_visual_analysis(session_id: str) -> Dict[str, Any]:
    """Summarise the existing TIPS behavior metrics (pose / face / body)."""
    output_dir = session_tips_output_dir(session_id)
    payload = _read_json(output_dir / "candidate_behavior_metrics.json")
    if not isinstance(payload, dict):
        return {"available": False, "reason": "candidate_behavior_metrics.json not found"}

    segments = payload.get("segments") or []
    if not segments:
        return {"available": False, "reason": "no behavior segments recorded", "segment_count": 0}

    def aggregate(key: str, subkey: str) -> Optional[float]:
        values = [
            float(segment.get(key, {}).get(subkey))
            for segment in segments
            if isinstance(segment.get(key), dict)
            and isinstance(segment.get(key, {}).get(subkey), (int, float))
        ]
        return round(sum(values) / len(values), 4) if values else None

    return {
        "available": True,
        "source": "tips/candidate_behavior_metrics.json",
        "segment_count": len(segments),
        "audio_metrics": {
            "mean_pitch": aggregate("audio_metrics", "pitch_mean"),
            "mean_speech_rate": aggregate("audio_metrics", "speech_rate"),
            "mean_pause_density": aggregate("audio_metrics", "pause_density"),
        },
        "video_metrics": {
            "mean_face_presence_ratio": aggregate("video_metrics", "face_presence_ratio"),
            "mean_head_motion": aggregate("video_metrics", "head_motion_mean"),
            "mean_gaze_stability": aggregate("video_metrics", "gaze_stability"),
            "mean_expression_change_rate": aggregate(
                "video_metrics", "expression_change_rate"
            ),
        },
        "window_seconds": {
            "start": segments[0].get("start_time"),
            "end": segments[-1].get("end_time"),
        },
    }


def load_content_analysis(session_id: str) -> Dict[str, Any]:
    """Summarise the existing TIPS question/answer and relevance outputs."""
    output_dir = session_tips_output_dir(session_id)

    qa_payload = _read_json(output_dir / "qa_pairs.json")
    if not isinstance(qa_payload, dict):
        return {"available": False, "reason": "qa_pairs.json not found"}

    qa_pairs = qa_payload.get("qa_pairs") or []
    relevance = _read_jsonl(output_dir / "relevance_scores.json")

    relevance_by_id: Dict[str, Dict[str, Any]] = {}
    for record in relevance:
        entry = record.get("relevance_score") and record or record.get("qa_id")
        if isinstance(entry, dict):
            qa_id = str(entry.get("qa_id") or "")
        else:
            qa_id = str(record.get("qa_id") or "")
        if qa_id:
            relevance_by_id[qa_id] = record

    questions: List[Dict[str, Any]] = []
    for pair in qa_pairs:
        qa_id = str(pair.get("question_id") or "")
        answer = pair.get("answer") or {}
        match = relevance_by_id.get(qa_id, {})
        questions.append(
            {
                "question_id": qa_id,
                "question": pair.get("question_text"),
                "question_start": pair.get("question_start_time"),
                "question_end": pair.get("question_end_time"),
                "answer_start": answer.get("start_time"),
                "answer_end": answer.get("end_time"),
                "answer_word_count": len(str(answer.get("text") or "").split()),
                "relevance_score": match.get("relevance_score"),
                "matched_keywords": match.get("matched_keywords", []),
                "justification": match.get("justification"),
            }
        )

    scores = [q["relevance_score"] for q in questions if isinstance(q["relevance_score"], (int, float))]

    return {
        "available": bool(questions),
        "source": "tips/qa_pairs.json + tips/relevance_scores.json",
        "question_count": len(questions),
        "mean_relevance_score": round(sum(scores) / len(scores), 3) if scores else None,
        "questions": questions,
    }


def run_unified_analysis(
    session_id: str,
    *,
    audio_path: Optional[str] = None,
    include_speech: bool = True,
    asr_engine: str = "whisper",
) -> Dict[str, Any]:
    """Produce one unified analysis object for a completed interview session.

    The speech layer runs the real ASR model. The visual and content layers read
    the existing TIPS outputs so a session with speech but no TIPS run (or the
    reverse) still returns a coherent, explicitly-flagged result.
    """
    session_id = _validate_session_id(session_id)

    analysis: Dict[str, Any] = {
        "session_id": session_id,
        "generated_at": int(time.time() * 1000),
        "project_root": str(project_root()),
        "speech": {"available": False, "reason": "speech analysis was not requested"},
        "visual": load_visual_analysis(session_id),
        "content": load_content_analysis(session_id),
    }
    findings: List[Dict[str, Any]] = []

    if include_speech:
        speech = analyze_candidate_audio(
            session_id,
            audio_path=audio_path,
            asr_engine=asr_engine,
        )
        analysis["speech"] = {"available": True, **speech}
        findings.extend(speech.get("findings", []))

    analysis["evidence_layer"] = _build_evidence_layer(analysis, findings)
    analysis["findings"] = findings

    destination = unified_analysis_path(session_id)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(analysis, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("[Commio] Unified analysis written to %s", destination)

    return analysis


def _build_evidence_layer(
    analysis: Dict[str, Any], findings: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """Collect the measured evidence each downstream interpretation rests on."""
    speech = analysis.get("speech", {})
    metrics = speech.get("speech_metrics") or {}
    visual = analysis.get("visual", {})
    content = analysis.get("content", {})

    measured: Dict[str, Any] = {}
    if metrics:
        measured["speech"] = {
            "words_per_minute": metrics.get("words_per_minute"),
            "spoken_duration_seconds": metrics.get("spoken_duration_seconds"),
            "word_count": metrics.get("word_count"),
            "pause_count": metrics.get("pause_count"),
            "longest_pause_seconds": metrics.get("longest_pause_seconds"),
            "filler_count": metrics.get("filler_count"),
            "repetition_count": metrics.get("repetition_count"),
            "language_usage": metrics.get("language_usage"),
        }
    if visual.get("available"):
        measured["visual"] = visual.get("video_metrics")
    if content.get("available"):
        measured["content"] = {
            "question_count": content.get("question_count"),
            "mean_relevance_score": content.get("mean_relevance_score"),
        }

    return {
        "note": (
            "Acoustic and visual values are measured by the ASR and vision "
            "pipelines. The content model interprets this evidence and must not "
            "re-derive these numbers."
        ),
        "measured": measured,
        "estimated_fields": ["language_usage.arabic_ratio", "language_usage.english_ratio"],
        "finding_count": len(findings),
    }


def list_sessions() -> List[Dict[str, Any]]:
    """Enumerate sessions present in the cache (used by the health/debug route)."""
    root = sessions_dir()
    if not root.exists():
        return []

    entries: List[Dict[str, Any]] = []
    for directory in sorted(root.iterdir()):
        if not directory.is_dir():
            continue
        state = _read_json(directory / "state.json") or {}
        entries.append(
            {
                "session_id": directory.name,
                "status": state.get("status", "unknown"),
                "has_candidate_audio": (
                    project_root()
                    / ".tips-cache"
                    / "recordings"
                    / f"{directory.name}_candidate_audio.wav"
                ).exists(),
                "has_tips_output": (directory / "tips_output").exists(),
            }
        )
    return entries


if __name__ == "__main__":
    if Runner is None or AgentLauncher is None:
        raise ModuleNotFoundError(
            "vision-agents is not installed in this environment; the CLI entry point cannot start."
        )
    Runner(AgentLauncher(create_agent=create_agent, join_call=join_call)).cli()
