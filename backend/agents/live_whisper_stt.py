"""Live Vision Agents STT adapter backed by Commio's Arabic-English Whisper model."""

from __future__ import annotations

import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

try:
    from getstream.video.rtc.track_util import AudioFormat, PcmData
except ModuleNotFoundError:  # pragma: no cover - optional realtime dependency
    class AudioFormat:
        F32 = "f32"

    class PcmData:
        def __init__(self, sample_rate: int = 16_000, channels: int = 1, format: Optional[str] = None):
            self.sample_rate = sample_rate
            self.channels = channels
            self.format = format or AudioFormat.F32
            self.samples = __import__("numpy").zeros(0, dtype=__import__("numpy").float32)
            self.duration_ms = 0

        def append(self, other):
            return self

        def resample(self, sample_rate: int, channels: int):
            return self

        def to_float32(self):
            return self

try:
    from vision_agents.core import stt
    from vision_agents.core.edge.types import Participant
    from vision_agents.core.stt import TranscriptResponse
    from vision_agents.core.warmup import Warmable
except ModuleNotFoundError:  # pragma: no cover - optional runtime dependency
    class _MissingSTT:
        def __init__(self, *args, **kwargs):
            pass

    class _MissingWarmable:
        def __init__(self, *args, **kwargs):
            pass

        def __class_getitem__(cls, item):
            return cls

    class _MissingParticipant:  # type: ignore[no-redef]
        pass

    class _MissingTranscriptResponse:  # type: ignore[no-redef]
        def __init__(self, *args, **kwargs):
            pass

    stt = type("stt", (), {"STT": _MissingSTT})()
    Participant = _MissingParticipant
    TranscriptResponse = _MissingTranscriptResponse
    Warmable = _MissingWarmable

from agents.speech_processor import SpeechProcessor, get_speech_processor

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16_000
MIN_BUFFER_DURATION_MS = 1_000
MAX_BUFFER_DURATION_MS = 8_000
PROCESS_INTERVAL_MS = 2_000


class LiveWhisperSTT(stt.STT, Warmable[SpeechProcessor]):
    """Buffer live audio and transcribe it with the shared Whisper checkpoint."""

    def __init__(self, processor: Optional[SpeechProcessor] = None) -> None:
        stt.STT.__init__(self, provider_name="commio_whisper")
        self.processor = processor
        self._audio_buffer = PcmData(
            sample_rate=SAMPLE_RATE, channels=1, format=AudioFormat.F32
        )
        self._last_process_time = time.monotonic()
        self._executor = ThreadPoolExecutor(max_workers=1)
        self._participant: Optional[Participant] = None

    async def on_warmup(self) -> SpeechProcessor:
        processor = self.processor or get_speech_processor()
        await asyncio.get_running_loop().run_in_executor(
            self._executor, processor.ensure_loaded
        )
        return processor

    def on_warmed_up(self, processor: SpeechProcessor) -> None:
        self.processor = processor

    async def process_audio(
        self, pcm_data: PcmData, participant: Participant
    ) -> None:
        if self.closed:
            return
        if self.processor is None:
            raise RuntimeError("LiveWhisperSTT must be warmed up before use")
        if pcm_data.samples.size == 0:
            return

        self._participant = participant
        self._audio_buffer = self._audio_buffer.append(
            pcm_data.resample(SAMPLE_RATE, 1).to_float32()
        )
        elapsed_ms = (time.monotonic() - self._last_process_time) * 1000
        if (
            self._audio_buffer.duration_ms >= MIN_BUFFER_DURATION_MS
            and (
                elapsed_ms >= PROCESS_INTERVAL_MS
                or self._audio_buffer.duration_ms >= MAX_BUFFER_DURATION_MS
            )
        ):
            await self._process_buffer()

    async def _process_buffer(self) -> None:
        if self.processor is None or self._participant is None:
            return

        buffer = self._audio_buffer
        self._audio_buffer = PcmData(
            sample_rate=SAMPLE_RATE, channels=1, format=AudioFormat.F32
        )
        self._last_process_time = time.monotonic()
        started = time.monotonic()
        segments = await asyncio.get_running_loop().run_in_executor(
            self._executor,
            self.processor.transcribe_samples,
            buffer.samples,
        )
        processing_time_ms = (time.monotonic() - started) * 1000
        text = " ".join(segment["text"].strip() for segment in segments).strip()
        if not text:
            return

        response = TranscriptResponse(
            language=self.processor.config.language or "auto",
            processing_time_ms=processing_time_ms,
            audio_duration_ms=buffer.duration_ms,
            model_name=self.processor.config.model_id,
        )
        self._emit_transcript_event(
            text,
            self._participant,
            response,
            mode="final",
        )

    async def close(self) -> None:
        await super().close()
        self._executor.shutdown(wait=False)
