"""Extract slide text from PDFs and transcribe speech from presentation videos."""

from __future__ import annotations

import io
import json
import logging
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from groq import APIConnectionError, APIStatusError, Groq
from pypdf import PdfReader

from content_structure_analyzer import normalize_transcript


MAX_PDF_TEXT_CHARACTERS = 80_000
VIDEO_PROCESSING_TIMEOUT_SECONDS = 300
VIDEO_POLL_INTERVAL_SECONDS = 2
TRANSCRIPTION_CHUNK_SECONDS = 600
DEFAULT_GROQ_TRANSCRIPTION_MODEL = "whisper-large-v3"
DEFAULT_GEMINI_TRANSCRIPTION_MODEL = "gemini-4-hydrogen"

LOGGER = logging.getLogger(__name__)


def extract_pdf_slides(pdf_bytes: bytes) -> list[str]:
    """Return extracted text page-by-page; PDF content remains slide evidence."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    if reader.is_encrypted and not reader.decrypt(""):
        raise ValueError("The slides PDF is password-protected.")

    slides = []
    total_characters = 0
    for page_number, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if not text:
            continue

        slide_text = f"PDF page {page_number}:\n{text}"
        total_characters += len(slide_text)
        if total_characters > MAX_PDF_TEXT_CHARACTERS:
            raise ValueError(
                "The extracted PDF text exceeds the 80,000-character limit. "
                "Upload a shorter slides PDF."
            )
        slides.append(slide_text)

    if not slides:
        raise ValueError(
            "No selectable text was found in the PDF. If the slides are "
            "scanned images, export them with selectable text before uploading."
        )
    return slides


def transcribe_video(
    video_bytes: bytes,
    filename: str,
    groq_api_key: str,
    gemini_api_key: str | None = None,
    groq_model_name: str = DEFAULT_GROQ_TRANSCRIPTION_MODEL,
    gemini_model_name: str | None = None,
) -> list[dict[str, Any]]:
    """Transcribe video speech with Groq Whisper and Gemini as an API fallback."""
    if not video_bytes:
        raise ValueError("The uploaded presentation video is empty.")
    if not groq_api_key:
        raise ValueError(
            "A Groq API key is required for Whisper transcription."
        )

    extension = Path(filename).suffix.lower()
    if extension not in {".mp4", ".mov", ".avi", ".mkv", ".webm"}:
        raise ValueError(f"Unsupported video format: {extension or 'unknown'}.")

    with tempfile.TemporaryDirectory(prefix="commio_transcription_") as work_dir:
        work_path = Path(work_dir)
        video_path = work_path / f"source{extension}"
        video_path.write_bytes(video_bytes)
        audio_chunks = _extract_audio_chunks(video_path, work_path)

        try:
            groq_client = Groq(api_key=groq_api_key, max_retries=2, timeout=120.0)
            try:
                raw_segments = []
                for chunk_index, chunk_path in enumerate(audio_chunks):
                    with chunk_path.open("rb") as audio_file:
                        response = groq_client.audio.transcriptions.create(
                            model=groq_model_name,
                            file=(
                                chunk_path.name,
                                audio_file.read(),
                                "audio/mpeg",
                            ),
                            response_format="verbose_json",
                            timestamp_granularities=["segment"],
                            temperature=0.0,
                        )
                    offset = chunk_index * TRANSCRIPTION_CHUNK_SECONDS
                    raw_segments.extend(
                        _transcription_response_segments(response, offset)
                    )
            finally:
                groq_client.close()
        except (APIConnectionError, APIStatusError) as exc:
            if not _is_recoverable_groq_error(exc):
                raise
            LOGGER.warning(
                "Groq Whisper transcription failed with a recoverable error; "
                "trying Gemini fallback: %s",
                exc,
            )
            if not gemini_api_key:
                raise RuntimeError(
                    "Groq Whisper transcription failed with a recoverable "
                    "error, but Gemini fallback is not configured. Set "
                    "GOOGLE_API_KEY or GEMINI_API_KEY to enable fallback."
                ) from exc
            return _transcribe_with_gemini(
                video_path,
                filename,
                gemini_api_key,
                gemini_model_name or DEFAULT_GEMINI_TRANSCRIPTION_MODEL,
            )

        return _normalize_transcription_segments(
            raw_segments,
            provider="Groq Whisper",
            model_name=groq_model_name,
        )


def _extract_audio_chunks(video_path: Path, output_directory: Path) -> list[Path]:
    try:
        import imageio_ffmpeg
    except ImportError as exc:
        raise RuntimeError(
            "Install imageio-ffmpeg to extract video audio: "
            "pip install imageio-ffmpeg"
        ) from exc

    output_pattern = output_directory / "audio_%04d.mp3"
    process = subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-y",
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-b:a",
            "64k",
            "-f",
            "segment",
            "-segment_time",
            str(TRANSCRIPTION_CHUNK_SECONDS),
            "-reset_timestamps",
            "1",
            "-segment_format",
            "mp3",
            str(output_pattern),
        ],
        capture_output=True,
        text=True,
        timeout=VIDEO_PROCESSING_TIMEOUT_SECONDS,
        check=False,
    )
    if process.returncode:
        detail = process.stderr.strip() or "No audio stream could be extracted."
        raise RuntimeError(f"Could not extract audio from the video: {detail}")

    audio_chunks = sorted(output_directory.glob("audio_*.mp3"))
    if not audio_chunks:
        raise RuntimeError("No audio stream could be extracted from the video.")
    return audio_chunks


def _transcription_response_segments(
    response: Any,
    timestamp_offset: float,
) -> list[dict[str, Any]]:
    response_segments = getattr(response, "segments", None)
    if response_segments:
        raw_segments = []
        for segment in response_segments:
            text = _response_value(segment, "text")
            if not text:
                continue
            start = _optional_timestamp(_response_value(segment, "start"))
            end = _optional_timestamp(_response_value(segment, "end"))
            raw_segments.append({
                "text": text,
                "start": start + timestamp_offset if start is not None else None,
                "end": end + timestamp_offset if end is not None else None,
                "source": "video_speech_transcription",
            })
        if raw_segments:
            return raw_segments

    text = getattr(response, "text", None)
    if text and text.strip():
        return [{
            "text": text.strip(),
            "start": None,
            "end": None,
            "source": "video_speech_transcription",
        }]
    raise ValueError("The transcription provider returned no speech segments.")


def _response_value(item: Any, key: str) -> Any:
    if isinstance(item, dict):
        return item.get(key)
    return getattr(item, key, None)


def _optional_timestamp(value: Any) -> float | None:
    try:
        timestamp = float(value)
    except (TypeError, ValueError):
        return None
    return timestamp if timestamp >= 0 else None


def _normalize_transcription_segments(
    raw_segments: list[dict[str, Any]],
    provider: str,
    model_name: str,
) -> list[dict[str, Any]]:
    segments = normalize_transcript(raw_segments)
    for segment in segments:
        segment["source"] = "video_speech_transcription"
        segment["transcription_provider"] = provider
        segment["transcription_model"] = model_name
        segment["transcription_temperature"] = 0.0
    return segments


def _is_recoverable_groq_error(error: Exception) -> bool:
    if isinstance(error, APIConnectionError):
        return True
    if isinstance(error, APIStatusError):
        status_code = getattr(error, "status_code", None)
        return (
            status_code in (408, 409, 429)
            or (status_code is not None and status_code >= 500)
        )
    return False


def _transcribe_with_gemini(
    video_path: Path,
    filename: str,
    api_key: str,
    model_name: str,
) -> list[dict[str, Any]]:
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError(
            "Install the Google GenAI SDK to use the transcription fallback: "
            "pip install google-genai"
        ) from exc

    mime_types = {
        ".mp4": "video/mp4",
        ".mov": "video/quicktime",
        ".avi": "video/x-msvideo",
        ".mkv": "video/x-matroska",
        ".webm": "video/webm",
    }
    client = genai.Client(api_key=api_key)
    uploaded_file = None
    try:
        uploaded_file = client.files.upload(
            file=str(video_path),
            config=types.UploadFileConfig(
                display_name=Path(filename).name,
                mime_type=mime_types[video_path.suffix.lower()],
            ),
        )
        if not uploaded_file.name:
            raise RuntimeError("Gemini did not return an uploaded video name.")

        deadline = time.monotonic() + VIDEO_PROCESSING_TIMEOUT_SECONDS
        while uploaded_file.state and uploaded_file.state.name == "PROCESSING":
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    "Gemini video processing did not finish within five minutes."
                )
            time.sleep(VIDEO_POLL_INTERVAL_SECONDS)
            uploaded_file = client.files.get(name=uploaded_file.name)

        state = uploaded_file.state.name if uploaded_file.state else "UNKNOWN"
        if state != "ACTIVE":
            reason = getattr(uploaded_file.error, "message", None)
            detail = f" Details: {reason}" if reason else ""
            raise RuntimeError(
                f"Gemini could not process the uploaded video (state: {state})."
                f"{detail}"
            )

        response = client.models.generate_content(
            model=model_name,
            contents=[
                uploaded_file,
                (
                    "Transcribe only the audible presenter speech in this "
                    "video. Do not copy, infer, or paraphrase text visible on "
                    "the slides as spoken words. Preserve the actual spoken "
                    "wording and omit non-speech sounds. Divide speech into "
                    "sequential segments of one to three complete sentences. "
                    "Include start and end times in seconds when available; "
                    "otherwise use null. Return JSON only with this shape: "
                    '{"segments":[{"start":0.0,"end":2.5,"text":"spoken words"}]}. '
                    "If no intelligible presenter speech is audible, return "
                    '{"segments":[]}.'
                ),
            ],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0,
            ),
        )
        try:
            transcription = json.loads(response.text or "")
        except json.JSONDecodeError as exc:
            raise ValueError(
                "Gemini returned an invalid transcript response."
            ) from exc

        if not isinstance(transcription, dict):
            raise ValueError("Gemini transcript response must be a JSON object.")
        raw_segments = transcription.get("segments")
        if not isinstance(raw_segments, list):
            raise ValueError("Gemini transcript response is missing its segments.")
        if not raw_segments:
            raise ValueError(
                "No intelligible presenter speech was detected in the video."
            )
        for segment in raw_segments:
            if isinstance(segment, dict):
                segment["source"] = "video_speech_transcription"
        return _normalize_transcription_segments(
            raw_segments,
            provider="Gemini fallback",
            model_name=model_name,
        )
    finally:
        if uploaded_file is not None and uploaded_file.name:
            client.files.delete(name=uploaded_file.name)
