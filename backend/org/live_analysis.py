"""Upload and analyze standalone live-interview recordings with TIPS."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request as UrlRequest
from urllib.request import urlopen

from starlette.datastructures import UploadFile

logger = logging.getLogger(__name__)

MAX_RECORDING_BYTES = 500 * 1024 * 1024
MAX_CONTEXT_CHARS = 100_000
MAX_TRANSCRIPT_CHARS = 1_000_000
MAX_TRANSCRIPT_SEGMENTS = 500
TIPS_API_BASE = os.getenv("COMMIO_TIPS_API_BASE", "http://127.0.0.1:8002").rstrip("/")
SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class LiveAnalysisError(Exception):
    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


async def analyze_live_recording(request: Any) -> dict[str, Any]:
    try:
        form = await request.form()
    except Exception as exc:
        raise LiveAnalysisError("Expected a multipart recording upload.", 400) from exc

    recording = form.get("file")
    session_id = form.get("sessionId")
    cv_text = form.get("cvText", "")
    job_description = form.get("jobDescription", "")
    transcript_json = form.get("transcript")
    if not isinstance(recording, UploadFile):
        raise LiveAnalysisError("A live interview recording is required.", 400)
    if not isinstance(session_id, str) or not SESSION_ID_PATTERN.fullmatch(session_id):
        raise LiveAnalysisError("A valid sessionId is required.", 400)
    if not isinstance(cv_text, str) or len(cv_text) > MAX_CONTEXT_CHARS:
        raise LiveAnalysisError("CV text exceeds the 100,000-character limit.", 400)
    if not isinstance(job_description, str) or len(job_description) > MAX_CONTEXT_CHARS:
        raise LiveAnalysisError("Job description exceeds the 100,000-character limit.", 400)
    if not isinstance(transcript_json, str) or len(transcript_json) > MAX_TRANSCRIPT_CHARS:
        raise LiveAnalysisError("A valid live transcript is required.", 400)

    transcript = _normalize_transcript(transcript_json, session_id)
    with tempfile.TemporaryDirectory(prefix="commio-live-analysis-") as temp_dir:
        temp_path = Path(temp_dir)
        raw_path = temp_path / "recording.webm"
        bytes_written = 0
        try:
            with raw_path.open("wb") as output:
                while chunk := await recording.read(1024 * 1024):
                    bytes_written += len(chunk)
                    if bytes_written > MAX_RECORDING_BYTES:
                        raise LiveAnalysisError("Recording exceeds the 500 MB limit.", 413)
                    output.write(chunk)
        except LiveAnalysisError:
            raise
        except OSError as exc:
            logger.exception("Could not store live interview recording")
            raise LiveAnalysisError("Could not store the live interview recording.", 500) from exc
        if bytes_written == 0:
            raise LiveAnalysisError("The uploaded recording is empty.", 400)

        transcript_path = temp_path / "live_transcript.json"
        transcript_path.write_text(json.dumps(transcript, ensure_ascii=False), encoding="utf-8")
        jd_path = temp_path / "job_description.txt"
        jd_path.write_text(job_description, encoding="utf-8")
        cv_path = temp_path / "cv_raw.txt"
        cv_path.write_text(cv_text, encoding="utf-8")

        return await asyncio.to_thread(
            _prepare_and_run_pipeline,
            temp_path,
            session_id,
            jd_path,
            transcript_path,
        )


def _normalize_transcript(raw: str, session_id: str) -> dict[str, Any]:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LiveAnalysisError("The live transcript is not valid JSON.", 400) from exc
    if not isinstance(data, dict):
        raise LiveAnalysisError("The live transcript must be an object.", 400)

    normalized: dict[str, Any] = {"dataset_id": session_id}
    total_segments = 0
    for speaker in ("interviewer", "candidate"):
        source = data.get(speaker)
        if not isinstance(source, list):
            raise LiveAnalysisError(f"The {speaker} transcript must be a list.", 400)
        segments: list[dict[str, Any]] = []
        for item in source:
            if not isinstance(item, dict):
                raise LiveAnalysisError("Transcript segments must be objects.", 400)
            text = item.get("text")
            try:
                start = float(item.get("start_sec"))
                end = float(item.get("end_sec"))
            except (TypeError, ValueError) as exc:
                raise LiveAnalysisError("Transcript timestamps must be numeric.", 400) from exc
            if (
                not isinstance(text, str)
                or not text.strip()
                or len(text) > 10_000
                or not math.isfinite(start)
                or not math.isfinite(end)
                or start < 0
                or end <= start
            ):
                raise LiveAnalysisError("A transcript segment has invalid text or timing.", 400)
            segments.append(
                {"start_sec": round(start, 3), "end_sec": round(end, 3), "text": text.strip()}
            )
            total_segments += 1
            if total_segments > MAX_TRANSCRIPT_SEGMENTS:
                raise LiveAnalysisError("The transcript contains too many segments.", 400)
        normalized[speaker] = sorted(segments, key=lambda segment: segment["start_sec"])

    if not normalized["interviewer"]:
        raise LiveAnalysisError("The transcript must include the interviewer's questions.", 400)
    return normalized


def _run_command(args: list[str], description: str, timeout: int = 180) -> None:
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    except FileNotFoundError as exc:
        raise LiveAnalysisError(f"{args[0]} is required to prepare TIPS analysis.", 503) from exc
    except subprocess.TimeoutExpired as exc:
        raise LiveAnalysisError(f"{description} timed out.", 504) from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()[-800:]
        logger.error("%s failed: %s", description, detail)
        raise LiveAnalysisError(f"{description} failed. {detail}", 422)


def _prepare_and_run_pipeline(
    temp_path: Path,
    session_id: str,
    jd_path: Path,
    transcript_path: Path,
) -> dict[str, Any]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise LiveAnalysisError("FFmpeg is required to prepare TIPS analysis.", 503)

    raw_path = temp_path / "recording.webm"
    dataset_id = int.from_bytes(hashlib.sha256(session_id.encode("utf-8")).digest()[:4], "big")
    video_path = temp_path / f"{dataset_id}_candidate_video.mp4"
    candidate_audio_path = temp_path / f"{dataset_id}_candidate_audio.wav"
    interviewer_audio_path = temp_path / f"{dataset_id}_interviewer_audio.wav"
    try:
        _run_command(
            [
                ffmpeg,
                "-y",
                "-i",
                str(raw_path),
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
                "-preset",
                "ultrafast",
                str(video_path),
            ],
            "Recording conversion",
        )
    except LiveAnalysisError as transcode_error:
        if transcode_error.status_code in (503, 504):
            raise
        logger.warning("Video re-encoding failed; trying a remux: %s", transcode_error)
        try:
            _run_command(
                [ffmpeg, "-y", "-i", str(raw_path), "-c", "copy", str(video_path)],
                "Recording remux",
            )
        except LiveAnalysisError as remux_error:
            if remux_error.status_code in (503, 504):
                raise
            logger.warning("Video remux failed; passing through the original recording: %s", remux_error)
            video_path = raw_path
    _run_command(
        [
            ffmpeg,
            "-y",
            "-i",
            str(video_path),
            "-vn",
            "-c:a",
            "pcm_s16le",
            "-ar",
            "16000",
            "-ac",
            "1",
            str(candidate_audio_path),
        ],
        "Candidate audio extraction",
    )
    _run_command(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=channel_layout=mono:sample_rate=16000",
            "-t",
            "1",
            "-acodec",
            "pcm_s16le",
            "-ar",
            "16000",
            str(interviewer_audio_path),
        ],
        "Interviewer audio placeholder creation",
    )

    output_dir = temp_path / "tips_output"
    payload = {
        "candidate_video_path": str(video_path),
        "candidate_audio_path": str(candidate_audio_path),
        "interviewer_audio_path": str(interviewer_audio_path),
        "jd_path": str(jd_path),
        "transcript_path": str(transcript_path),
        "output_dir": str(output_dir),
    }
    _call_tips_service(payload)
    return {"success": True, "sessionId": session_id, "report": _build_summary_report(output_dir)}


def _call_tips_service(payload: dict[str, str]) -> None:
    body = json.dumps(payload).encode("utf-8")
    request = UrlRequest(
        f"{TIPS_API_BASE}/run-pipeline",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=1800) as response:
            if response.status < 200 or response.status >= 300:
                raise LiveAnalysisError(f"TIPS analysis failed with HTTP {response.status}.")
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[-800:]
        logger.error("TIPS service returned HTTP %s: %s", exc.code, detail)
        raise LiveAnalysisError(f"TIPS analysis failed (HTTP {exc.code}). {detail}", 502) from exc
    except URLError as exc:
        logger.exception("Could not reach the TIPS analysis service")
        raise LiveAnalysisError(
            "The TIPS service is unavailable. Start it on port 8002 and retry.",
            503,
        ) from exc
    except TimeoutError as exc:
        raise LiveAnalysisError("TIPS analysis timed out.", 504) from exc


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise LiveAnalysisError(f"TIPS did not produce a valid {path.name}.", 502) from exc
    if not isinstance(value, dict):
        raise LiveAnalysisError(f"TIPS produced an invalid {path.name}.", 502)
    return value


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        values = [json.loads(line) for line in lines if line.strip()]
    except (OSError, json.JSONDecodeError) as exc:
        raise LiveAnalysisError(f"TIPS did not produce valid {path.name}.", 502) from exc
    if not all(isinstance(value, dict) for value in values):
        raise LiveAnalysisError(f"TIPS produced an invalid {path.name}.", 502)
    return values


def _number(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def _scaled_average(values: list[Any]) -> int:
    return round(sum(_number(value) for value in values) / len(values) * 10) if values else 0


def _build_summary_report(output_dir: Path) -> dict[str, Any]:
    qa_data = _read_json(output_dir / "qa_pairs.json")
    behavior = _read_json(output_dir / "candidate_behavior_metrics.json")
    timeline = _read_jsonl(output_dir / "candidate_score_timeline.json")
    relevance = _read_jsonl(output_dir / "relevance_scores.json")
    qa_pairs = qa_data.get("qa_pairs")
    if not isinstance(qa_pairs, list):
        raise LiveAnalysisError("TIPS produced no question-and-answer results.", 502)

    checkpoints = [
        entry["checkpoint_entry"]
        for entry in timeline
        if isinstance(entry.get("checkpoint_entry"), dict)
    ]
    verdict_entry = next(
        (entry["final_verdict"] for entry in timeline if isinstance(entry.get("final_verdict"), dict)),
        None,
    )
    competency = [
        item.get("competency_scores", {})
        for item in checkpoints
        if isinstance(item.get("competency_scores"), dict)
    ]
    scores = {
        key: [_number(item.get(key)) for item in competency]
        for key in (
            "communication_clarity",
            "technical_depth",
            "system_design",
            "production_experience",
        )
    }
    behavior_segments = behavior.get("segments")
    behavior_segments = behavior_segments if isinstance(behavior_segments, list) else []
    visual = behavior.get("visual_analysis")
    visual = visual if isinstance(visual, dict) else {}
    communication_analysis = behavior.get("communication_analysis")
    communication_analysis = (
        communication_analysis if isinstance(communication_analysis, dict) else {}
    )
    communication_average = (
        sum(scores["communication_clarity"]) / len(scores["communication_clarity"])
        if scores["communication_clarity"]
        else 0.0
    )
    if communication_analysis:
        communication = round(
            (
                communication_average * 0.6
                + _number(communication_analysis.get("delivery_score")) * 0.4
            )
            * 10
        )
    else:
        communication = round(communication_average * 10)

    face_scores = [
        _number(segment.get("video_metrics", {}).get("face_presence_ratio"))
        for segment in behavior_segments
        if isinstance(segment, dict) and isinstance(segment.get("video_metrics"), dict)
    ]
    relevance_scores = [
        _number(entry.get("relevance_score"))
        for entry in relevance
        if isinstance(entry.get("relevance_score"), (int, float))
    ]
    checkpoint_relevance = [
        _number(entry.get("relevance_score"))
        for entry in checkpoints
        if isinstance(entry.get("relevance_score"), (int, float))
    ]
    kpis = {
        "communication": communication,
        "body_language": (
            round(_number(visual["body_language_score"]) * 10)
            if "body_language_score" in visual
            else _scaled_average(face_scores)
        ),
        "content": _scaled_average(scores["technical_depth"]),
        "structure": _scaled_average(scores["system_design"]),
        "presence": _scaled_average(scores["production_experience"]),
        "technical_relevance": _scaled_average(checkpoint_relevance or relevance_scores),
    }
    if "eye_contact_score" in visual:
        kpis["eye_contact"] = round(_number(visual["eye_contact_score"]) * 10)

    avg_communication = communication_average
    avg_technical = (
        sum(scores["technical_depth"]) / len(scores["technical_depth"])
        if scores["technical_depth"]
        else 0.0
    )
    avg_relevance = (
        sum(checkpoint_relevance or relevance_scores) / len(checkpoint_relevance or relevance_scores)
        if checkpoint_relevance or relevance_scores
        else 0.0
    )
    strengths = []
    improvements = []
    coaching = ["Review transcript segments alongside the recording to refine answer structure."]
    if avg_communication >= 0.5:
        strengths.append("Strong communication clarity and vocal delivery.")
    if avg_technical >= 0.4:
        strengths.append("Solid technical depth across core role concepts.")
    if avg_relevance >= 0.6:
        strengths.append("High relevance alignment with role requirements.")
    if avg_communication < 0.7:
        improvements.append("Work on clarifying technical explanations for broader audiences.")
        coaching.insert(0, "Practice explaining complex topics in 90 seconds or less.")
    if avg_technical < 0.6:
        improvements.append("Deepen technical expertise in system design and production patterns.")
        coaching.insert(0, "Study production-grade deployment patterns and failure modes.")
    if avg_relevance < 0.7:
        improvements.append("Better align answers with role-specific requirements.")

    question_results = []
    for index, qa in enumerate(qa_pairs):
        if not isinstance(qa, dict):
            continue
        answer = qa.get("answer")
        answer = answer if isinstance(answer, dict) else {}
        checkpoint = checkpoints[index] if index < len(checkpoints) else {}
        relevance_entry = next(
            (
                item
                for item in relevance
                if item.get("qa_id") == qa.get("question_id")
            ),
            {},
        )
        competency_entry = checkpoint.get("competency_scores", {})
        competency_entry = competency_entry if isinstance(competency_entry, dict) else {}
        communication_score = competency_entry.get("communication_clarity")
        if communication_score is None:
            communication_score = relevance_entry.get("relevance_score")
        question_id = str(qa.get("question_id") or f"Q{index + 1}")
        try:
            number = int(question_id.lstrip("Qq"))
        except ValueError:
            number = index + 1
        category = "Introduction" if number == 1 else "Closing" if number >= 17 else "Technical"
        question_results.append(
            {
                "id": question_id,
                "question": str(qa.get("question_text") or ""),
                "category": category,
                "candidate_answer": str(answer.get("text") or ""),
                "communication_score": round(_number(communication_score) * 10),
                "content_score": round(
                    _number(competency_entry.get("technical_depth")) * 10
                ),
                "technical_relevance_score": round(
                    _number(relevance_entry.get("relevance_score", checkpoint.get("relevance_score")))
                    * 10
                ),
                "ai_feedback": str(
                    checkpoint.get("reason")
                    or relevance_entry.get("justification")
                    or "No detailed feedback available."
                ),
            }
        )

    if verdict_entry:
        verdict = str(verdict_entry.get("verdict") or "UNKNOWN")
        confidence = str(verdict_entry.get("confidence") or "unknown").lower()
        reason = str(verdict_entry.get("reason") or "")
        summary = f"Verdict: {verdict} ({confidence} confidence). {reason}".strip()
        overall_score = round(_number(verdict_entry.get("overall_score")) * 10, 1)
    else:
        verdict = "UNKNOWN"
        confidence = "unknown"
        reason = "No final verdict was returned."
        values = list(kpis.values())
        overall_score = round(sum(values) / len(values), 1) if values else 0.0
        summary = "TIPS analysis completed without a final verdict."

    return {
        "tips_verdict": {
            "verdict": verdict,
            "confidence": confidence,
            "reason": reason,
        },
        "overall_score": overall_score,
        "kpi_scores": kpis,
        "summary": summary,
        "strengths": strengths,
        "improvements": improvements,
        "coaching_recommendations": coaching,
        "questions_analysis": question_results,
    }
