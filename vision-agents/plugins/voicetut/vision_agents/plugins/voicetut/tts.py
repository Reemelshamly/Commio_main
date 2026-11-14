from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import AsyncIterator, Iterator, Optional

import numpy as np
from getstream.video.rtc.track_util import AudioFormat, PcmData
from vision_agents.core import tts
from vision_agents.core.warmup import Warmable

try:
    from voicetut_tts import VoiceTutTTS  # type: ignore
except ModuleNotFoundError:  # pragma: no cover - optional runtime dependency
    VoiceTutTTS = None  # type: ignore  # noqa: N816

logger = logging.getLogger(__name__)


class TTS(tts.TTS, Warmable[VoiceTutTTS]):
    """Text-to-Speech plugin backed by VoiceTut-TTS (Egyptian Arabic)."""

    def __init__(
        self,
        model_id: str = "mohammedaly22/VoiceTut-TTS",
        speaker: str = "Mohamed",
        sample_rate: int = 24_000,
        device: Optional[str] = None,
        client: Optional[VoiceTutTTS] = None,
        **gen_kwargs,
    ) -> None:
        super().__init__(provider_name="voicetut")

        if VoiceTutTTS is None:
            raise ImportError(
                "The 'voicetut-tts' package is not installed. "
                "``pip install voicetut-tts`` (and OmniVoice) first."
            )

        self.model_id = model_id
        self.speaker = speaker
        self.sample_rate = sample_rate
        self.device = device
        self.gen_kwargs = gen_kwargs
        self._tts = client
        self._executor = ThreadPoolExecutor(max_workers=1)

    async def on_warmup(self) -> VoiceTutTTS:
        if self._tts is not None:
            return self._tts

        loop = asyncio.get_running_loop()

        def _load():
            obj = VoiceTutTTS.from_pretrained(self.model_id)
            if self.device is not None and hasattr(obj, "to"):
                try:
                    obj = obj.to(self.device)
                except Exception:  # pragma: no cover
                    pass
            return obj

        return await loop.run_in_executor(self._executor, _load)

    def on_warmed_up(self, resource: VoiceTutTTS) -> None:
        self._tts = resource

    async def _ensure_loaded(self) -> VoiceTutTTS:
        if self._tts is None:
            resource = await self.on_warmup()
            self.on_warmed_up(resource)
        return self._tts

    async def stream_audio(
        self, text: str, *_, **__
    ) -> PcmData | Iterator[PcmData] | AsyncIterator[PcmData]:  # noqa: D401
        tts = await self._ensure_loaded()
        loop = asyncio.get_running_loop()
        done = object()

        def _gen():
            for sr, chunk in tts.stream(text, speaker=self.speaker, **self.gen_kwargs):
                arr = np.asarray(chunk)
                if arr.dtype != np.float32:
                    arr = arr.astype(np.float32)
                pcm16 = (np.clip(arr, -1.0, 1.0) * 32767.0).astype("<i2")
                yield int(sr), pcm16.tobytes()

        async def _aiter():
            generator = _gen()
            while True:
                item = await loop.run_in_executor(self._executor, next, generator, done)
                if item is done:
                    break
                sr, pcm_bytes = item
                yield PcmData.from_bytes(
                    pcm_bytes,
                    sample_rate=sr,
                    channels=1,
                    format=AudioFormat.S16,
                )

        return _aiter()

    async def stop_audio(self) -> None:
        logger.info("VoiceTut TTS stop requested (no-op)")

    async def close(self) -> None:
        try:
            await super().close()
        finally:
            self._executor.shutdown(wait=False)
