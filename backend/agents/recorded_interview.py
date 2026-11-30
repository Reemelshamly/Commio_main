"""Persistence and text normalization for uploaded recorded interviews."""

from __future__ import annotations

import json
import logging
import math
import os
import re
import subprocess
import tempfile
import threading
import time
import zipfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from xml.etree import ElementTree

from utils.paths import (
    candidate_audio_path,
    interviewer_audio_path,
    project_root,
    recorded_session_path,
    recordings_dir,
    live_transcript_path,
    session_dir,
    tips_cache_dir,
    video_path,
)

logger = logging.getLogger(__name__)
_SESSION_MUTEX = threading.RLock()
_SESSION_LOCKS: dict[str, threading.Lock] = {}
_SESSION_LOCKS_GUARD = threading.Lock()
ALLOWED_DOCUMENT_SUFFIXES = {".pdf", ".docx", ".txt"}
ALLOWED_VIDEO_SUFFIXES = {".mp4", ".mov", ".webm"}
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
MAX_VIDEO_BYTES = 500 * 1024 * 1024
MAX_EXTRACTED_CHARS = 40_000
SECTION_HEADINGS = {
    "education",
    "academicbackground",
    "experience",
    "workexperience",
    "employment",
    "professionalexperience",
    "projects",
    "selectedprojects",
    "personalprojects",
    "skills",
    "technicalskills",
    "technologies",
    "tools",
    "certifications",
    "certificates",
    "achievements",
    "awards",
    "honors",
    "requirements",
    "requiredskills",
    "qualifications",
    "minimumqualifications",
    "preferred",
    "preferredqualifications",
    "preferredskills",
    "nicetohave",
    "responsibilities",
    "duties",
}

# Execution order, which is also the order the progress UI renders in.
PROCESSING_STAGES = [
    "uploaded",
    "extracting_cv",
    "extracting_jd",
    "extracting_audio",
    "transcribing",
    "analyzing_speech",
    "detecting_questions",
    "analyzing_video",
    "matching_cv",
    "matching_jd",
    "fusing_analysis",
    "generating_report",
    "completed",
]

# TIPS runs as one process and writes each stage's artifact into the session's
# output directory as it finishes. The Next.js adapter then matches the CV
# against the candidate's answers and writes the Commio report, and the recorded
# status follows those files, so a stage is only ever marked complete once its
# output actually exists.
#
# Paths are relative to the tips cache root. TIPS itself never receives the CV,
# so `cv_coverage.json` is written by the adapter rather than by TIPS — it is the
# evidence behind the `matching_cv` stage.
TIPS_STAGE_ARTIFACTS: list[tuple[str, str]] = [
    ("detecting_questions", "sessions/{session_id}/tips_output/qa_pairs.json"),
    ("analyzing_video", "sessions/{session_id}/tips_output/candidate_behavior_metrics.json"),
    ("matching_cv", "sessions/{session_id}/tips_output/cv_coverage.json"),
    ("matching_jd", "sessions/{session_id}/tips_output/relevance_scores.json"),
    ("fusing_analysis", "sessions/{session_id}/tips_output/candidate_score_timeline.json"),
    ("generating_report", "results/{session_id}/result.json"),
]


def _artifact_path(session_id: str, template: str) -> Path:
    return tips_cache_dir() / template.format(session_id=session_id)


def _tips_session_state_path(session_id: str) -> Path:
    return session_dir(session_id) / "state.json"


class RecordedInterviewError(ValueError):
    """A user-correctable recorded interview input or extraction error."""


def _normalize_text(text: str) -> str:
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    normalized = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return normalized[:MAX_EXTRACTED_CHARS]


def extract_document_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".txt":
        text = path.read_text(encoding="utf-8-sig")
    elif suffix == ".docx":
        try:
            with zipfile.ZipFile(path) as archive:
                document = ElementTree.fromstring(archive.read("word/document.xml"))
        except (KeyError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
            raise RecordedInterviewError("The DOCX document could not be read.") from exc
        paragraphs = []
        for paragraph in document.iter():
            if paragraph.tag.endswith("}p"):
                paragraphs.append(
                    "".join(
                        node.text or ""
                        for node in paragraph.iter()
                        if node.tag.endswith("}t")
                    )
                )
        text = "\n".join(paragraphs)
    elif suffix == ".pdf":
        try:
            from pypdf import PdfReader

            reader = PdfReader(str(path))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception as exc:  # noqa: BLE001 - parser errors need a safe API message
            raise RecordedInterviewError(
                "The PDF could not be read. Use a text-based PDF or upload DOCX/TXT."
            ) from exc
    else:
        raise RecordedInterviewError("CV and uploaded documents must be PDF, DOCX, or TXT.")

    normalized = _normalize_text(text)
    if not normalized:
        raise RecordedInterviewError("No readable text was found in the document.")
    return normalized


def _split_lines(text: str) -> list[str]:
    return [line.strip(" \t-*•") for line in re.split(r"[\r\n]+", text) if line.strip()]


def _section_items(text: str, headings: set[str]) -> list[str]:
    items: list[str] = []
    in_section = False
    for line in _split_lines(text):
        heading = re.sub(r"[^a-z]", "", line.lower())
        if heading in headings:
            in_section = True
            continue
        if heading in SECTION_HEADINGS:
            in_section = False
            continue
        if in_section:
            items.append(line)
    return items


def normalize_candidate_profile(raw_text: str) -> dict[str, Any]:
    """Preserve source text and derive coarse section-based candidate records."""
    skills_text = " ".join(
        _section_items(raw_text, {"skills", "technicalskills", "technologies", "tools"})
    )
    skills = [
        {"name": item.strip(), "category": _skill_category(item.strip())}
        for item in re.split(r"[,;|]", skills_text)
        if item.strip()
    ]
    experience = _section_items(
        raw_text, {"experience", "workexperience", "employment", "professionalexperience"}
    )
    projects = _section_items(raw_text, {"projects", "selectedprojects", "personalprojects"})
    education = _section_items(raw_text, {"education", "academicbackground"})
    certifications = _section_items(raw_text, {"certifications", "certificates"})
    achievements = _section_items(raw_text, {"achievements", "awards", "honors"})
    technology_names = sorted({item["name"] for item in skills}, key=str.casefold)

    return {
        "candidate": {
            "education": education,
            "experience": experience,
            "projects": [
                {"name": item.split(":", 1)[0], "description": item, "technologies": []}
                for item in projects
            ],
            "skills": skills,
            "certifications": certifications,
            "achievements": achievements,
            "technologies": technology_names,
        }
    }


def _skill_category(skill: str) -> str:
    programming = {
        "c",
        "c++",
        "c#",
        "go",
        "java",
        "javascript",
        "kotlin",
        "php",
        "python",
        "ruby",
        "rust",
        "scala",
        "swift",
        "typescript",
    }
    if skill.casefold() in programming:
        return "programming"
    return "technical"


def normalize_job_description(raw_text: str, role: str) -> dict[str, Any]:
    required = _section_items(
        raw_text,
        {"requirements", "requiredskills", "qualifications", "minimumqualifications"},
    )
    preferred = _section_items(
        raw_text,
        {"preferred", "preferredqualifications", "preferredskills", "nicetohave"},
    )
    responsibilities = _section_items(
        raw_text, {"responsibilities", "whatyoull do".replace(" ", ""), "whatyouwilldo", "duties"}
    )

    lines = _split_lines(raw_text)
    keywords = sorted(
        {
            word.lower()
            for word in re.findall(r"[A-Za-z][A-Za-z0-9+#.-]{1,}", raw_text)
            if len(word) > 2
        }
    )
    return {
        "role": role,
        "required_skills": required,
        "preferred_skills": preferred,
        "responsibilities": responsibilities,
        "experience_requirements": [
            line for line in lines if re.search(r"\b(years?|experience)\b", line, re.I)
        ],
        "education_requirements": [
            line for line in lines if re.search(r"\b(degree|bachelor|master|phd|education)\b", line, re.I)
        ],
        "technologies": sorted(
            {line for line in [*required, *preferred] if re.search(r"[A-Z][A-Za-z0-9+#.-]+", line)}
        ),
        "keywords": keywords,
    }


def create_session(
    *,
    session_id: str,
    role: str,
    company: str,
    job_description: str,
    cv_path: Path,
    video_path: Path | None,
    asr_engine: str = "whisper",
) -> dict[str, Any]:
    directory = session_dir(session_id)
    directory.mkdir(parents=True, exist_ok=True)
    cv_text_path = directory / "cv_raw.txt"
    # Named to match the TIPS runner's JD path so the same file can be handed
    # to the content pipeline without a second copy.
    jd_text_path = directory / "job_description.txt"
    context_path = directory / "interview_context.json"
    cv_text_path.write_text("", encoding="utf-8")
    jd_text_path.write_text(job_description, encoding="utf-8")

    video_path_str = str(video_path) if video_path else ""
    video_rel_path = str(video_path.relative_to(project_root())) if video_path else ""

    session = {
        "session_id": session_id,
        "mode": "recorded",
        "role": role,
        "company": company or None,
        "job_description": job_description,
        "asr_engine": asr_engine,
        "cv_file": str(cv_path.relative_to(project_root())),
        "video_file": video_rel_path,
        "status": "uploaded",
        "completed_stages": ["uploaded"],
        "error": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "context": {
            "role": role,
            "company": company or None,
            "jd": {"raw_text": job_description, "requirements": normalize_job_description(job_description, role)},
            "cv": {"raw_text": None, "candidate_profile": None},
            "video": {"path": video_path_str, "duration": None},
        },
        "files": {
            "cv": str(cv_path),
            "video": video_path_str,
            "cv_text": str(cv_text_path),
            "jd_text": str(jd_text_path),
            "context": str(context_path),
            "candidate_audio": str(candidate_audio_path(session_id)),
        },
    }
    _write_session(session_id, session)
    return session


def _set_stage(session_id: str, stage: str) -> dict[str, Any]:
    with _SESSION_MUTEX:
        session = get_session(session_id)
        if session is None:
            raise RecordedInterviewError("The recorded interview session was not found.")
        completed = session.get("completed_stages", [])
        if session["status"] not in completed:
            completed.append(session["status"])
        session["status"] = stage
        session["completed_stages"] = completed
        session["updated_at"] = datetime.now(timezone.utc).isoformat()
        _write_session(session_id, session)
        return session


def _write_silent_wav(destination: Path, seconds: float = 1.0, sample_rate: int = 16_000) -> None:
    """Write a silent mono PCM WAV without depending on FFmpeg."""
    frames = int(sample_rate * seconds)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("wb") as output:
        output.write(b"RIFF")
        output.write((36 + frames * 2).to_bytes(4, "little"))
        output.write(b"WAVEfmt ")
        output.write((16).to_bytes(4, "little"))
        output.write((1).to_bytes(2, "little"))
        output.write((1).to_bytes(2, "little"))
        output.write(sample_rate.to_bytes(4, "little"))
        output.write((sample_rate * 2).to_bytes(4, "little"))
        output.write((2).to_bytes(2, "little"))
        output.write((16).to_bytes(2, "little"))
        output.write(b"data")
        output.write((frames * 2).to_bytes(4, "little"))
        output.write(b"\x00" * (frames * 2))


def _write_tips_transcript(
    session_id: str, transcription: dict[str, Any]
) -> Path | None:
    raw_segments = transcription.get("segments")
    if not isinstance(raw_segments, list):
        return None

    segments = []
    for segment in raw_segments:
        if not isinstance(segment, dict):
            raise RecordedInterviewError("The speech transcript contains an invalid segment.")
        text = str(segment.get("text") or "").strip()
        if not text:
            continue
        try:
            start = float(segment["start"])
            end = float(segment["end"])
        except (KeyError, TypeError, ValueError) as exc:
            raise RecordedInterviewError(
                "The speech transcript contains an invalid segment timestamp."
            ) from exc
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
            raise RecordedInterviewError(
                "The speech transcript contains an invalid segment timestamp."
            )
        segments.append(
            {"start_sec": round(start, 3), "end_sec": round(end, 3), "text": text}
        )

    if not segments:
        return None

    path = live_transcript_path(session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {"dataset_id": session_id, "interviewer": [], "candidate": segments},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return path


def _prepare_tips_inputs(session_id: str, video: Path, jd_text: str) -> dict[str, str]:
    """Lay the recorded session out the way the TIPS runner expects it.

    The content pipeline is a separate Python project driven by the Next.js
    runner, so the recorded intake hands off files at their canonical cache
    locations rather than reimplementing question detection, behavior metrics,
    or scoring here.
    """
    recordings_dir().mkdir(parents=True, exist_ok=True)

    recording = video_path(session_id)
    if video.resolve() != recording.resolve():
        try:
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(video),
                    "-c:v",
                    "libx264",
                    "-c:a",
                    "aac",
                    "-movflags",
                    "+faststart",
                    "-preset",
                    "ultrafast",
                    str(recording),
                ],
                check=True,
                capture_output=True,
                timeout=1800,
            )
        except Exception:  # noqa: BLE001 - fall back to a remux, then a copy
            logger.warning("Recording transcode failed for %s; trying a remux", session_id)
            try:
                subprocess.run(
                    ["ffmpeg", "-y", "-i", str(video), "-c", "copy", str(recording)],
                    check=True,
                    capture_output=True,
                    timeout=600,
                )
            except Exception:  # noqa: BLE001 - TIPS can still read the original container
                logger.warning("Recording remux failed for %s; copying the original file", session_id)
                recording.write_bytes(video.read_bytes())

    interviewer = interviewer_audio_path(session_id)
    if not interviewer.is_file():
        try:
            subprocess.run(
                [
                    "ffmpeg",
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
                    "-ac",
                    "1",
                    str(interviewer),
                ],
                check=True,
                capture_output=True,
                timeout=60,
            )
        except Exception:  # noqa: BLE001 - a silent placeholder is all TIPS needs
            logger.warning("Silent interviewer track generation failed for %s", session_id)
            _write_silent_wav(interviewer)

    jd_path = session_dir(session_id) / "job_description.txt"
    jd_path.parent.mkdir(parents=True, exist_ok=True)
    jd_path.write_text(jd_text, encoding="utf-8")

    return {
        "recording": str(recording),
        "candidate_audio": str(candidate_audio_path(session_id)),
        "interviewer_audio": str(interviewer),
        "jd": str(jd_path),
        # The CV is not an input to TIPS. It is handed over so the Next.js
        # adapter can match CV experience, projects, and skills against the
        # candidate's answers and report what was left unsaid.
        "cv": str(session_dir(session_id) / "cv_raw.txt"),
    }


def _read_artifact(path: Path) -> Any:
    """Read a TIPS artifact, accepting both plain JSON and JSONL output."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    entries: list[Any] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            return None
    return entries


def _summarize_artifact(stage: str, payload: Any) -> dict[str, Any]:
    """A compact, stable view of one TIPS artifact for stage verification."""
    if stage == "detecting_questions" and isinstance(payload, dict):
        pairs = payload.get("qa_pairs") or []
        return {
            "question_count": len(pairs),
            "questions": [
                {
                    "question_id": pair.get("question_id"),
                    "question": pair.get("question_text"),
                    "question_start": pair.get("question_start_time"),
                    "question_end": pair.get("question_end_time"),
                }
                for pair in pairs
            ],
        }

    if stage == "analyzing_video" and isinstance(payload, dict):
        segments = payload.get("segments") or []
        summary: dict[str, Any] = {"segment_count": len(segments)}
        if segments:
            summary["window_seconds"] = {
                "start": segments[0].get("start_time"),
                "end": segments[-1].get("end_time"),
            }

            def average(key: str, subkey: str) -> float | None:
                values = [
                    float(segment.get(key, {}).get(subkey))
                    for segment in segments
                    if isinstance(segment.get(key), dict)
                    and isinstance(segment.get(key, {}).get(subkey), (int, float))
                ]
                return round(sum(values) / len(values), 4) if values else None

            summary["video_metrics"] = {
                "mean_face_presence_ratio": average("video_metrics", "face_presence_ratio"),
                "mean_head_motion": average("video_metrics", "head_motion_mean"),
                "mean_gaze_stability": average("video_metrics", "gaze_stability"),
            }
            summary["audio_metrics"] = {
                "mean_pitch": average("audio_metrics", "pitch_mean"),
                "mean_speech_rate": average("audio_metrics", "speech_rate"),
            }
        return summary

    # Relevance and timeline outputs are JSONL, so a single-entry run parses as
    # one JSON document instead of a one-element list.
    entries = payload if isinstance(payload, list) else [payload] if isinstance(payload, dict) else []

    if stage == "matching_cv" and isinstance(payload, dict):
        summary = payload.get("summary") or {}
        return {
            "available": bool(payload.get("available")),
            "discussed": summary.get("discussed"),
            "total": summary.get("total"),
            "coverage_ratio": payload.get("coverage_ratio"),
            "not_discussed": summary.get("not_discussed"),
            "not_judged": summary.get("not_judged"),
        }

    if stage == "matching_jd":
        return {"scored_answers": len(entries)}

    if stage == "fusing_analysis":
        verdict = next(
            (
                entry.get("final_verdict")
                for entry in entries
                if isinstance(entry, dict) and "final_verdict" in entry
            ),
            None,
        )
        return {
            "timeline_entries": len(entries),
            "has_final_verdict": verdict is not None,
        }

    if stage == "generating_report" and isinstance(payload, dict):
        verdict = payload.get("tips_verdict") or {}
        return {
            "overall_score": payload.get("overall_score"),
            "verdict": verdict.get("verdict"),
            "question_count": len(payload.get("question_results") or []),
            "kpi_count": len(payload.get("kpi_scores") or []),
        }

    return {}


def tips_artifacts(session_id: str) -> dict[str, Any]:
    """Per-stage view of what the TIPS pipeline has actually written."""
    session = get_session(session_id)
    if session is None:
        raise RecordedInterviewError("The recorded interview session was not found.")

    stages: list[dict[str, Any]] = []
    for stage, template in TIPS_STAGE_ARTIFACTS:
        path = _artifact_path(session_id, template)
        present = path.is_file()
        payload = _read_artifact(path) if present else None
        stages.append(
            {
                "stage": stage,
                "artifact": path.name,
                "present": present,
                "summary": _summarize_artifact(stage, payload) if present else {},
            }
        )
    return {"session_id": session_id, "output_dir": str(tips_cache_dir()), "stages": stages}


def reconcile_tips_progress(session_id: str) -> dict[str, Any] | None:
    """Advance the recorded status to match the artifacts on disk.

    Idempotent and safe to call from the status poll: a stage is marked complete
    only when the artifact behind it exists, a missing artifact leaves the session
    parked on the current stage, and a pipeline failure surfaces as ``error``
    instead of an indefinite wait.
    """
    session = get_session(session_id)
    if session is None or not (session.get("handoff") or {}).get("ready"):
        return None

    status = session.get("status")
    if status not in PROCESSING_STAGES:
        return None
    current_index = PROCESSING_STAGES.index(status)
    first_evidence_index = PROCESSING_STAGES.index(TIPS_STAGE_ARTIFACTS[0][0])
    if status in {"completed", "error"} or current_index < first_evidence_index:
        return None

    failure = _read_artifact(_tips_session_state_path(session_id))
    if isinstance(failure, dict) and failure.get("status") == "failed":
        return update_session(
            session_id,
            status="error",
            error=failure.get("error") or "The content pipeline failed.",
            updated_at=datetime.now(timezone.utc).isoformat(),
        )

    confirmed: list[str] = []
    for stage, template in TIPS_STAGE_ARTIFACTS:
        if not _artifact_path(session_id, template).is_file():
            break
        confirmed.append(stage)

    # The adapter may write the final report without every intermediate
    # artifact (e.g. cv_coverage.json for matching_cv). A completed report is
    # authoritative, so advance through generating_report/completed.
    result_path = _artifact_path(session_id, "results/{session_id}/result.json")
    if result_path.is_file() and "generating_report" not in confirmed:
        confirmed = [stage for stage, _ in TIPS_STAGE_ARTIFACTS]

    if not confirmed:
        return None

    next_index = PROCESSING_STAGES.index(confirmed[-1]) + 1
    if next_index <= current_index:
        return None
    next_stage = PROCESSING_STAGES[next_index]

    # Every stage between the current one and the next evidence-backed stage is
    # resolved at once, so a session that already has several artifacts on disk
    # (a reload mid-analysis, for instance) catches up in a single poll.
    completed = session.get("completed_stages", [])
    for stage in PROCESSING_STAGES[current_index:next_index]:
        if stage not in completed:
            completed.append(stage)
    session["completed_stages"] = completed
    session["status"] = next_stage
    session["updated_at"] = datetime.now(timezone.utc).isoformat()
    _write_session(session_id, session)
    logger.info(
        "[recorded] %s advanced to %s (artifacts confirmed: %s)",
        session_id,
        next_stage,
        ", ".join(confirmed),
    )
    return session


def process_session(session_id: str, asr_engine: str = "whisper", wait_for_facial: bool = False) -> None:
    """Perform available document/audio/speech work; fail explicitly at missing analyzers."""
    try:
        session = get_session(session_id)
        if session is None:
            return
        files = session["files"]
        cv_path = Path(files["cv"])
        video_str = files.get("video", "")
        video = Path(video_str) if video_str else None
        cv_text_path = Path(files["cv_text"])
        jd_text_path = Path(files["jd_text"])

        # If no video was uploaded, mark session as error and return
        if not video or not video.exists():
            update_session(
                session_id,
                status="error",
                error="No video file uploaded. Please upload a video using the upload-video endpoint.",
                updated_at=datetime.now(timezone.utc).isoformat(),
            )
            return

        _set_stage(session_id, "extracting_cv")
        cv_text = extract_document_text(cv_path)
        cv_text_path.write_text(cv_text, encoding="utf-8")
        session = get_session(session_id)
        assert session is not None
        context = session["context"]
        context["cv"] = {
            "raw_text": cv_text,
            "candidate_profile": normalize_candidate_profile(cv_text),
        }
        _write_context(session_id, context)

        _set_stage(session_id, "extracting_jd")
        jd_text = _normalize_text(jd_text_path.read_text(encoding="utf-8"))
        if not jd_text:
            raise RecordedInterviewError("The job description does not contain readable text.")
        context["jd"] = {
            "raw_text": jd_text,
            "requirements": normalize_job_description(jd_text, session["role"]),
        }
        context["video"]["path"] = str(video)
        duration = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(video),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
        duration_seconds = float(duration.stdout.strip())
        if not math.isfinite(duration_seconds) or duration_seconds <= 0:
            raise RecordedInterviewError("The uploaded video has no valid duration.")
        context["video"]["duration"] = duration_seconds
        context["video"]["facial_analysis"] = {"status": "processing"}
        _write_context(session_id, context)

        # Run facial analysis concurrently with audio extraction and speech transcription
        def _run_facial() -> None:
            try:
                from utils.facial_analysis import run_facial_analysis

                facial_data = run_facial_analysis(
                    video,
                    session_dir(session_id) / "facial_analysis",
                )
            except Exception as exc:
                logger.exception("Facial analysis failed for recorded session %s", session_id)
                facial_data = {
                    "status": "error",
                    "error": str(exc),
                }
            try:
                with _SESSION_MUTEX:
                    cur_session = get_session(session_id)
                    if cur_session is not None:
                        cur_context = cur_session.get("context") or {}
                        cur_context.setdefault("video", {})["facial_analysis"] = facial_data
                        cur_session["context"] = cur_context
                        context_path = Path(cur_session["files"]["context"])
                        context_path.parent.mkdir(parents=True, exist_ok=True)
                        context_path.write_text(json.dumps(cur_context, ensure_ascii=False, indent=2), encoding="utf-8")
                        _write_session(session_id, cur_session)
            except Exception:
                logger.exception("Failed to write facial analysis context for session %s", session_id)

        facial_thread = threading.Thread(
            target=_run_facial,
            name=f"facial-analysis-{session_id}",
            daemon=True,
        )
        facial_thread.start()

        _set_stage(session_id, "extracting_audio")
        audio_path = Path(files["candidate_audio"])
        audio_path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(video),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                str(audio_path),
            ],
            check=True,
            capture_output=True,
            timeout=1800,
        )

        _set_stage(session_id, "transcribing")
        from agents.speech_processor import analyze_candidate_audio

        result = analyze_candidate_audio(session_id, audio_path=str(audio_path), asr_engine=asr_engine)
        _set_stage(session_id, "analyzing_speech")
        with _SESSION_MUTEX:
            session = get_session(session_id)
            assert session is not None
            session["transcription"] = result.get("transcription")
            session["speech_metrics"] = result.get("speech_metrics")
            session["speech_timeline"] = result.get("speech_timeline")
            _write_session(session_id, session)

        tips_transcript = _write_tips_transcript(
            session_id, result.get("transcription") or {}
        )
        tips_inputs = _prepare_tips_inputs(session_id, video=video, jd_text=jd_text)
        if tips_transcript:
            tips_inputs["transcript"] = str(tips_transcript)
        with _SESSION_MUTEX:
            session = get_session(session_id)
            assert session is not None
            session["handoff"] = {
                "ready": True,
                "pipeline": "tips",
                "inputs": tips_inputs,
                "prepared_at": datetime.now(timezone.utc).isoformat(),
            }
            _write_session(session_id, session)

        # Question detection, behavior analysis, scoring, CV matching, and the
        # report all run behind the Next.js runner, driven from these files.
        _set_stage(session_id, "detecting_questions")
        if wait_for_facial:
            facial_thread.join()
    except Exception as exc:  # noqa: BLE001 - persist a visible stage failure
        logger.exception("Recorded interview processing failed for %s", session_id)
        try:
            update_session(
                session_id,
                status="error",
                error=str(exc),
                updated_at=datetime.now(timezone.utc).isoformat(),
            )
        except Exception:
            logger.exception("Could not persist recorded interview failure for %s", session_id)


def _write_context(session_id: str, context: dict[str, Any]) -> None:
    with _SESSION_MUTEX:
        current = get_session(session_id)
        if current is None:
            raise RecordedInterviewError("The recorded interview session was not found.")
        current["context"] = context
        context_path = Path(current["files"]["context"])
        context_path.parent.mkdir(parents=True, exist_ok=True)
        context_path.write_text(json.dumps(context, ensure_ascii=False, indent=2), encoding="utf-8")
        _write_session(session_id, current)


def _write_session(session_id: str, session: dict[str, Any]) -> None:
    path = recorded_session_path(session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _session_file_lock(path):
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                prefix=f"{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                json.dump(session, temporary, ensure_ascii=False, indent=2)
                temporary.flush()
                os.fsync(temporary.fileno())

            for attempt in range(5):
                try:
                    os.replace(temporary_path, path)
                    temporary_path = None
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.02 * (2 ** attempt))
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)


@contextmanager
def _session_file_lock(path: Path) -> Iterator[None]:
    key = str(path.resolve())
    with _SESSION_LOCKS_GUARD:
        thread_lock = _SESSION_LOCKS.setdefault(key, threading.Lock())

    with thread_lock:
        lock_path = path.with_suffix(".lock")
        with lock_path.open("a+b") as lock_file:
            if os.name == "nt":
                import msvcrt

                lock_file.seek(0, os.SEEK_END)
                if lock_file.tell() == 0:
                    lock_file.write(b"\0")
                    lock_file.flush()
                while True:
                    try:
                        lock_file.seek(0)
                        msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except OSError:
                        time.sleep(0.02)
                try:
                    yield
                finally:
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def get_session(session_id: str) -> dict[str, Any] | None:
    path = recorded_session_path(session_id)
    if not path.is_file():
        return None
    with _session_file_lock(path):
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))


def update_session(session_id: str, **changes: Any) -> dict[str, Any]:
    with _SESSION_MUTEX:
        session = get_session(session_id)
        if session is None:
            raise RecordedInterviewError("The recorded interview session was not found.")
        session.update(changes)
        _write_session(session_id, session)
        return session


def session_status(session: dict[str, Any]) -> dict[str, Any]:
    context = session.get("context") or {}
    video = context.get("video") or {}
    facial_analysis = video.get("facial_analysis")
    output_dir = session_dir(session["session_id"]) / "facial_analysis"
    if (
        facial_analysis is None
        or (isinstance(facial_analysis, dict) and facial_analysis.get("status") == "processing")
    ):
        summary_path = output_dir / "summary.json"
        if summary_path.is_file():
            try:
                facial_analysis = json.loads(summary_path.read_text(encoding="utf-8"))
                video["facial_analysis"] = facial_analysis
            except Exception:
                pass

    if (
        isinstance(facial_analysis, dict)
        and facial_analysis.get("status") == "completed"
        and facial_analysis.get("timeline_version", 0) < 2
    ):
        output_paths = {
            name: output_dir / f"{name}.csv"
            for name in ("blendshapes", "eye_landmarks", "gaze", "expressions")
        }
        if all(path.is_file() for path in output_paths.values()):
            from utils.facial_analysis import summarize_facial_outputs

            facial_analysis = summarize_facial_outputs(
                output_paths["blendshapes"],
                output_paths["eye_landmarks"],
                output_paths["gaze"],
                output_paths["expressions"],
            )
            video["facial_analysis"] = facial_analysis
            _write_session(session["session_id"], session)
            (output_dir / "summary.json").write_text(
                json.dumps(facial_analysis, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

    return {
        "session_id": session["session_id"],
        "mode": "recorded",
        "status": session["status"],
        "completed_stages": session.get("completed_stages", []),
        "error": session.get("error"),
        "tips_ready": bool((session.get("handoff") or {}).get("ready")),
        "facial_analysis": facial_analysis,
    }


def upload_paths(session_id: str, cv_filename: str, video_filename: str | None = None) -> tuple[Path, Path | None]:
    safe_cv_name = Path(cv_filename).name
    suffix = Path(safe_cv_name).suffix.lower()
    if suffix not in ALLOWED_DOCUMENT_SUFFIXES:
        raise RecordedInterviewError("CV must be uploaded as PDF, DOCX, or TXT.")
    session_dir(session_id).mkdir(parents=True, exist_ok=True)
    recordings_dir().mkdir(parents=True, exist_ok=True)
    cv_path = session_dir(session_id) / f"cv{suffix}"
    video_path: Path | None = None
    if video_filename:
        video_suffix = Path(video_filename).suffix.lower()
        if video_suffix not in ALLOWED_VIDEO_SUFFIXES:
            raise RecordedInterviewError("Interview video must be MP4, MOV, or WebM.")
        video_path = recordings_dir() / f"{session_id}{video_suffix}"
    return cv_path, video_path


def video_upload_path(session_id: str, video_filename: str) -> Path:
    video_suffix = Path(video_filename).suffix.lower()
    if video_suffix not in ALLOWED_VIDEO_SUFFIXES:
        raise RecordedInterviewError("Interview video must be MP4, MOV, or WebM.")
    recordings_dir().mkdir(parents=True, exist_ok=True)
    return recordings_dir() / f"{session_id}{video_suffix}"
