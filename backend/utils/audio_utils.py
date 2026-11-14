"""Audio normalization helpers for Commio speech recognition.

The only audio contract required by the ASR layer is:

* 16 000 Hz sample rate
* mono (1 channel)
* PCM (integer) WAV container

Commio already records ``session-<id>_candidate_audio.wav`` in exactly that
format, so the common path is a metadata probe with **no re-encoding**. Anything
else is converted with FFmpeg (never MoviePy) into a temporary file that the
caller is responsible for removing via :func:`cleanup_prepared_audio`.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional

logger = logging.getLogger(__name__)

__all__ = [
    "AudioError",
    "AudioInfo",
    "PreparedAudio",
    "AudioChunk",
    "TARGET_SAMPLE_RATE",
    "TARGET_CHANNELS",
    "ffmpeg_path",
    "ffprobe_path",
    "probe_audio",
    "convert_to_pcm16k_mono",
    "prepare_audio",
    "load_audio_array",
    "iter_audio_chunks",
    "cleanup_prepared_audio",
]

TARGET_SAMPLE_RATE = 16_000
TARGET_CHANNELS = 1

#: PCM WAV sub-codec accepted by Whisper. ``pcm_s16le`` is the default; the other
#: PCM variants decode identically once the samples are loaded as floats.
_PCM_CODECS = {"pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le", "pcm_u8"}


class AudioError(RuntimeError):
    """Raised when audio cannot be found, probed, or normalized.

    ``code`` is a stable machine-readable identifier surfaced to API clients.
    """

    def __init__(self, code: str, message: str, details: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


@dataclass(frozen=True)
class AudioInfo:
    """Container/stream facts needed to decide whether conversion is required."""

    sample_rate: int
    channels: int
    codec: str
    duration_seconds: float
    container: str

    @property
    def is_whisper_ready(self) -> bool:
        return (
            self.sample_rate == TARGET_SAMPLE_RATE
            and self.channels == TARGET_CHANNELS
            and self.codec in _PCM_CODECS
            and self.container == "wav"
        )


@dataclass(frozen=True)
class PreparedAudio:
    """Result of :func:`prepare_audio`."""

    path: Path
    duration_seconds: float
    sample_rate: int
    channels: int
    converted: bool
    is_temporary: bool
    source: Path

    def __str__(self) -> str:  # pragma: no cover - trivial
        return str(self.path)


@dataclass(frozen=True)
class AudioChunk:
    """A Whisper-sized slice of a longer recording."""

    index: int
    start: float
    end: float
    start_sample: int
    end_sample: int
    samples: "object"  # numpy.ndarray, typed loosely to keep numpy optional at import


# ─── Binary discovery ──────────────────────────────────────────────────────


def ffmpeg_path() -> Optional[str]:
    return os.getenv("COMMIO_FFMPEG_PATH", "").strip() or shutil.which("ffmpeg")


def ffprobe_path() -> Optional[str]:
    return os.getenv("COMMIO_FFPROBE_PATH", "").strip() or shutil.which("ffprobe")


# ─── Probing ───────────────────────────────────────────────────────────────


def _probe_with_ffprobe(path: Path) -> Optional[AudioInfo]:
    binary = ffprobe_path()
    if not binary:
        return None

    command = [
        binary,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_streams",
        "-show_format",
        str(path),
    ]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:  # pragma: no cover - env specific
        logger.warning("[Commio ASR] ffprobe unavailable: %s", exc)
        return None

    if completed.returncode != 0:
        logger.warning(
            "[Commio ASR] ffprobe failed for %s: %s", path.name, completed.stderr.strip()
        )
        return None

    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError:  # pragma: no cover - defensive
        return None

    streams = [
        s
        for s in payload.get("streams", [])
        if s.get("codec_type") == "audio"
    ]
    if not streams:
        return None

    stream = streams[0]
    duration = _first_float(
        stream.get("duration"),
        (payload.get("format") or {}).get("duration"),
    )

    return AudioInfo(
        sample_rate=int(stream.get("sample_rate") or 0),
        channels=int(stream.get("channels") or 0),
        codec=str(stream.get("codec_name") or ""),
        duration_seconds=duration,
        container=str((payload.get("format") or {}).get("format_name") or "").lower(),
    )


def _probe_with_soundfile(path: Path) -> Optional[AudioInfo]:
    try:
        import soundfile as sf
    except ImportError:  # pragma: no cover - soundfile is a declared dependency
        return None

    try:
        info = sf.info(str(path))
    except Exception as exc:  # soundfile raises a variety of low-level errors
        logger.warning("[Commio ASR] soundfile could not read %s: %s", path.name, exc)
        return None

    codec = "pcm_s16le" if info.subtype in ("PCM_16", "PCM_S8", "U8") else info.subtype
    return AudioInfo(
        sample_rate=int(info.samplerate),
        channels=int(info.channels),
        codec=codec,
        duration_seconds=float(info.frames) / float(info.samplerate or 1),
        container=str(info.format or "").lower(),
    )


def _first_float(*values) -> float:
    for value in values:
        if value is None:
            continue
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            continue
        if parsed > 0:
            return parsed
    return 0.0


def probe_audio(source: str | os.PathLike[str]) -> AudioInfo:
    """Inspect ``source`` and return its stream facts.

    Raises:
        AudioError: ``AUDIO_NOT_FOUND``, ``AUDIO_EMPTY`` or ``AUDIO_CORRUPT``.
    """
    path = Path(source).expanduser()
    if not path.exists() or not path.is_file():
        raise AudioError("AUDIO_NOT_FOUND", f"Audio file was not found: {path.name}")

    if path.stat().st_size == 0:
        raise AudioError("AUDIO_EMPTY", f"Audio file is empty: {path.name}")

    info = _probe_with_ffprobe(path) or _probe_with_soundfile(path)
    if info is None:
        raise AudioError(
            "AUDIO_CORRUPT",
            f"Audio file could not be decoded: {path.name}",
            details="Neither ffprobe nor soundfile could read the stream.",
        )

    if info.sample_rate <= 0 or info.channels <= 0:
        raise AudioError("AUDIO_CORRUPT", f"Audio file has an invalid stream: {path.name}")

    if info.duration_seconds <= 0:
        raise AudioError("AUDIO_EMPTY", f"Audio file has no playable samples: {path.name}")

    return info


# ─── Conversion ────────────────────────────────────────────────────────────


def convert_to_pcm16k_mono(
    source: str | os.PathLike[str], destination: str | os.PathLike[str]
) -> Path:
    """Transcode ``source`` to 16 kHz mono PCM WAV at ``destination`` using FFmpeg."""
    binary = ffmpeg_path()
    if not binary:
        raise AudioError(
            "FFMPEG_UNAVAILABLE",
            "FFmpeg is required to normalize audio but was not found on PATH.",
        )

    src = Path(source)
    dest = Path(destination)
    dest.parent.mkdir(parents=True, exist_ok=True)

    command = [
        binary,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(src),
        "-vn",
        "-ac",
        str(TARGET_CHANNELS),
        "-ar",
        str(TARGET_SAMPLE_RATE),
        "-acodec",
        "pcm_s16le",
        "-f",
        "wav",
        str(dest),
    ]

    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=1_800, check=False
        )
    except subprocess.TimeoutExpired as exc:
        raise AudioError(
            "FFMPEG_FAILED",
            "FFmpeg timed out while converting the candidate audio.",
            details=str(exc),
        ) from exc
    except OSError as exc:
        raise AudioError(
            "FFMPEG_FAILED", "FFmpeg could not be executed.", details=str(exc)
        ) from exc

    if completed.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
        raise AudioError(
            "FFMPEG_FAILED",
            "FFmpeg failed to convert the candidate audio.",
            details=completed.stderr.strip() or f"ffmpeg exit code {completed.returncode}",
        )

    return dest


# ─── Normalization ─────────────────────────────────────────────────────────


def prepare_audio(
    source: str | os.PathLike[str],
    *,
    work_dir: str | os.PathLike[str] | None = None,
    force_convert: bool = False,
) -> PreparedAudio:
    """Return a Whisper-ready path for ``source``.

    The original file is returned untouched when it already satisfies the
    16 kHz / mono / PCM-WAV contract, so recording uploads are never re-encoded
    unnecessarily.

    Raises:
        AudioError: on missing, empty, corrupt, unconvertible, or unsupported input.
    """
    path = Path(source).expanduser()
    info = probe_audio(path)

    if info.is_whisper_ready and not force_convert:
        logger.info(
            "[Commio ASR] Audio already normalized (%d Hz, %d ch, %s, %.1fs): %s",
            info.sample_rate,
            info.channels,
            info.codec,
            info.duration_seconds,
            path.name,
        )
        return PreparedAudio(
            path=path,
            duration_seconds=info.duration_seconds,
            sample_rate=info.sample_rate,
            channels=info.channels,
            converted=False,
            is_temporary=False,
            source=path,
        )

    logger.info(
        "[Commio ASR] Normalizing audio %s -> %d Hz mono PCM (%d Hz, %d ch, %s)",
        path.name,
        TARGET_SAMPLE_RATE,
        info.sample_rate,
        info.channels,
        info.codec,
    )

    directory = Path(work_dir) if work_dir else Path(tempfile.gettempdir()) / "commio-asr"
    directory.mkdir(parents=True, exist_ok=True)

    destination = directory / f"{path.stem}_16k_mono.wav"
    convert_to_pcm16k_mono(path, destination)

    converted_info = _probe_with_ffprobe(destination) or _probe_with_soundfile(destination)
    if converted_info is None:
        raise AudioError(
            "AUDIO_CORRUPT",
            "Converted audio could not be re-read.",
            details=str(destination.name),
        )

    return PreparedAudio(
        path=destination,
        duration_seconds=converted_info.duration_seconds,
        sample_rate=converted_info.sample_rate,
        channels=converted_info.channels,
        converted=True,
        is_temporary=work_dir is None,
        source=path,
    )


def cleanup_prepared_audio(prepared: Optional[PreparedAudio]) -> None:
    """Remove the temporary artifact created by :func:`prepare_audio`, if any."""
    if prepared is None or not prepared.is_temporary:
        return
    try:
        if prepared.path.exists():
            prepared.path.unlink()
    except OSError as exc:  # pragma: no cover - best effort cleanup
        logger.warning("[Commio ASR] Could not remove temp audio: %s", exc)


# ─── Loading and chunking ──────────────────────────────────────────────────


def load_audio_array(
    source: str | os.PathLike[str], sample_rate: int = TARGET_SAMPLE_RATE
):
    """Load ``source`` as a mono ``float32`` numpy array in ``[-1, 1]``.

    Stereo (or multi-channel) input is averaged down to mono; a mismatched
    sample rate is resampled linearly rather than re-encoding the file on disk.
    """
    import numpy as np
    import soundfile as sf

    try:
        data, file_rate = sf.read(str(source), dtype="float32", always_2d=True)
    except Exception as exc:
        raise AudioError(
            "AUDIO_CORRUPT",
            "Audio samples could not be read.",
            details=str(exc),
        ) from exc

    if data.size == 0:
        raise AudioError("AUDIO_EMPTY", "Audio file contains no samples.")

    mono = data.mean(axis=1)

    if file_rate != sample_rate:
        logger.info(
            "[Commio ASR] Resampling in memory: %d Hz -> %d Hz", file_rate, sample_rate
        )
        duration = mono.shape[0] / float(file_rate)
        target_length = max(1, int(round(duration * sample_rate)))
        source_positions = np.linspace(0.0, mono.shape[0], num=mono.shape[0], endpoint=False)
        target_positions = np.linspace(0.0, mono.shape[0], num=target_length, endpoint=False)
        mono = np.interp(target_positions, source_positions, mono).astype(np.float32)

    return np.ascontiguousarray(mono, dtype=np.float32)


def iter_audio_chunks(
    samples,
    sample_rate: int,
    chunk_seconds: float = 30.0,
    overlap_seconds: float = 2.0,
) -> Iterator[AudioChunk]:
    """Split ``samples`` into overlapping Whisper-sized windows.

    Consecutive chunks overlap by ``overlap_seconds`` so a word straddling a
    boundary is still fully inside at least one window. Callers de-duplicate the
    overlap when merging transcripts.
    """
    import numpy as np

    total_samples = int(samples.shape[0])
    if total_samples == 0:
        return

    chunk_size = max(1, int(chunk_seconds * sample_rate))
    overlap_size = int(max(0.0, overlap_seconds) * sample_rate)
    overlap_size = min(overlap_size, chunk_size - 1)
    stride = max(1, chunk_size - overlap_size)

    index = 0
    for start_sample in range(0, total_samples, stride):
        end_sample = min(start_sample + chunk_size, total_samples)
        window = np.array(samples[start_sample:end_sample], dtype=np.float32, copy=True)

        yield AudioChunk(
            index=index,
            start=start_sample / float(sample_rate),
            end=end_sample / float(sample_rate),
            start_sample=start_sample,
            end_sample=end_sample,
            samples=window,
        )

        index += 1

        if end_sample >= total_samples:
            break
