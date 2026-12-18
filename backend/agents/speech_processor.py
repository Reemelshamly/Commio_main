"""Speech recognition layer for Commio.

Whisper is the **speech recognition layer only**. It turns the separated
candidate audio track into a timestamped Arabic-English transcript; it never
produces interview judgements. Those come from the measured metrics built on
top of the transcript, the vision processor, and the content model.

The model is a Whisper Medium fine-tune selected for Arabic-English
code-switching. Its identifier, device, decoding budget, and chunking are all
environment-configurable, and the processor is a lazy singleton so the ~3 GB
checkpoint is loaded once per backend process instead of once per request.
"""

from __future__ import annotations

import json
import gc
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from utils.audio_utils import (
    AudioError,
    AudioChunk,
    PreparedAudio,
    cleanup_prepared_audio,
    iter_audio_chunks,
    load_audio_array,
    prepare_audio,
    probe_audio,
)
from utils.paths import (
    candidate_audio_path,
    speech_metrics_path,
    speech_timeline_path,
    transcript_path,
)

logger = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_ASR_MODEL",
    "SpeechError",
    "SpeechConfig",
    "SpeechProcessor",
    "TranscriptionResult",
    "get_speech_processor",
    "reset_speech_processor",
    "reset_commio_ct2_engine",
    "_transcribe_faster_whisper_commio",
    "analyze_candidate_audio",
]

DEFAULT_ASR_MODEL = "Seif-Eldeen-Sameh/whisper-medium-arabic-codeswitched"

#: Whisper decodes with the decoder start token already consumed, so the budget
#: must stay strictly below ``max_target_positions`` (448) for this model.
DEFAULT_MAX_NEW_TOKENS = 440
DEFAULT_CHUNK_SECONDS = 30.0
DEFAULT_OVERLAP_SECONDS = 2.0
DEFAULT_SAMPLE_RATE = 16_000

#: ``<|12.34|>`` timestamp markers emitted by Whisper.
_TIMESTAMP_MARKER = re.compile(r"<\|(\d+(?:[.,]\d+)?)\|>")
#: Leading task/language control tokens echoed by a multilingual decoder.
_CONTROL_TOKEN = re.compile(r"<\|[a-z]{2,3}\|>|<\|[^|]{0,24}\|>")


class SpeechError(RuntimeError):
    """ASR failure with a stable, client-safe error code."""

    def __init__(self, code: str, message: str, details: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


# ─── Configuration ─────────────────────────────────────────────────────────


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(float(raw))
    except ValueError:
        logger.warning("[Commio ASR] %s=%r is not a number; using %d", name, raw, default)
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        logger.warning("[Commio ASR] %s=%r is not a number; using %s", name, raw, default)
        return default


#: Values that mean "let the decoder decide". They are configuration
#: sentinels, not language names, so they must never reach ``generate()``.
AUTO_LANGUAGE_ALIASES = {"", "auto", "automatic", "detect", "none", "null"}


def _resolve_language(raw: str) -> Optional[str]:
    """Normalise ``COMMIO_ASR_LANGUAGE`` into a decoder language token.

    Whisper's ``language_to_id`` only accepts a language name or ISO code and
    raises on anything else, so a sentinel like ``auto`` has to become ``None``
    (leave the language unset) rather than being forwarded verbatim. An
    unrecognised value is dropped with a warning for the same reason: a typo in
    the environment should degrade to auto-detect, not fail every transcription.
    """
    if raw.casefold() in AUTO_LANGUAGE_ALIASES:
        return None

    from transformers.models.whisper.tokenization_whisper import TO_LANGUAGE_CODE

    normalized = raw.casefold()
    if normalized not in TO_LANGUAGE_CODE and normalized not in set(
        TO_LANGUAGE_CODE.values()
    ):
        logger.warning(
            "[Commio ASR] Unknown COMMIO_ASR_LANGUAGE=%r; auto-detecting instead", raw
        )
        return None

    return normalized


@dataclass(frozen=True)
class SpeechConfig:
    """Runtime ASR configuration, resolved from the environment."""

    model_id: str = DEFAULT_ASR_MODEL
    device_preference: str = "auto"
    max_new_tokens: int = DEFAULT_MAX_NEW_TOKENS
    chunk_seconds: float = DEFAULT_CHUNK_SECONDS
    overlap_seconds: float = DEFAULT_OVERLAP_SECONDS
    #: Decoder language token. ``None`` means auto-detect, i.e. no language is
    #: forced, so the transcript follows the audio instead of the config.
    language: Optional[str] = None
    preload: bool = False

    @classmethod
    def from_env(cls) -> "SpeechConfig":
        model_id = os.getenv("COMMIO_ASR_MODEL", "").strip() or DEFAULT_ASR_MODEL

        max_new_tokens = _env_int("COMMIO_ASR_MAX_NEW_TOKENS", DEFAULT_MAX_NEW_TOKENS)
        # max_target_positions is 448 for this checkpoint; never allow a config
        # value to reach or exceed it.
        max_new_tokens = max(32, min(max_new_tokens, 440))

        device_preference = (
            os.getenv("COMMIO_ASR_DEVICE", "auto").strip().lower() or "auto"
        )
        if device_preference not in {"auto", "cuda", "cpu"}:
            logger.warning(
                "[Commio ASR] Unknown COMMIO_ASR_DEVICE=%r; falling back to 'auto'",
                device_preference,
            )
            device_preference = "auto"

        overlap = _env_float("COMMIO_ASR_OVERLAP_SECONDS", DEFAULT_OVERLAP_SECONDS)
        chunk = _env_float("COMMIO_ASR_CHUNK_SECONDS", DEFAULT_CHUNK_SECONDS)
        if overlap < 0:
            overlap = 0.0
        if chunk <= 0:
            chunk = DEFAULT_CHUNK_SECONDS
        # Overlap must be shorter than the chunk or chunking cannot advance.
        if overlap >= chunk:
            logger.warning(
                "[Commio ASR] COMMIO_ASR_OVERLAP_SECONDS (%.2f) >= chunk (%.2f); clamping",
                overlap,
                chunk,
            )
            overlap = max(0.0, chunk / 2.0)

        preload = os.getenv("COMMIO_ASR_PRELOAD", "").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }

        return cls(
            model_id=model_id,
            device_preference=device_preference,
            max_new_tokens=max_new_tokens,
            chunk_seconds=chunk,
            overlap_seconds=overlap,
            language=_resolve_language(
                os.getenv("COMMIO_ASR_LANGUAGE", "").strip()
            ),
            preload=preload,
        )

    def describe(self) -> Dict[str, Any]:
        return {
            "model": self.model_id,
            "device_preference": self.device_preference,
            "max_new_tokens": self.max_new_tokens,
            "chunk_seconds": self.chunk_seconds,
            "overlap_seconds": self.overlap_seconds,
            "language": self.language or "auto",
        }


# ─── Results ───────────────────────────────────────────────────────────────


@dataclass
class TranscriptionResult:
    model: str
    device: str
    dtype: str
    text: str
    segments: List[Dict[str, Any]]
    duration_seconds: float
    language: str = "ar-en"
    chunk_count: int = 0
    timestamp_source: str = "whisper_segment_tokens"
    word_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model": self.model,
            "language": self.language,
            "duration_seconds": round(self.duration_seconds, 2),
            "text": self.text,
            "segments": self.segments,
            "segment_count": len(self.segments),
            "word_count": self.word_count,
            "chunk_count": self.chunk_count,
            "timestamp_source": self.timestamp_source,
            "device": self.device,
            "dtype": self.dtype,
        }


# ─── Overlap helpers ───────────────────────────────────────────────────────


def _normalize_for_match(text: str) -> List[str]:
    return re.findall(r"[^\W_]+", text.casefold(), re.UNICODE)


#: A run of this many consecutive identical segments is a decoder loop, not speech.
#: Whisper reliably hallucinates on trailing silence ("ترجمة من قبل ...") and loops
#: the phrase until the token budget runs out.
DEGENERATE_REPEAT_RUN = 3


def _clamp_to_duration(
    segments: List[Dict[str, Any]], duration: float
) -> List[Dict[str, Any]]:
    """Clip segment times to the recording and drop anything beyond its end."""
    clamped: List[Dict[str, Any]] = []
    for segment in segments:
        start = min(max(0.0, float(segment["start"])), duration)
        end = min(max(start, float(segment["end"])), duration)
        if end - start < 0.01:
            continue
        clamped.append({**segment, "start": round(start, 3), "end": round(end, 3)})
    return clamped


def _drop_degenerate_repeats(segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Remove loops where the decoder repeats one phrase over and over.

    A candidate genuinely repeating a short phrase is itself a delivery finding
    and is already measured from the transcript; emitting it a dozen times from
    a silent tail is not a transcription, it is decoder degeneration.
    """
    if len(segments) < DEGENERATE_REPEAT_RUN:
        return segments

    kept: List[Dict[str, Any]] = []
    run: List[Dict[str, Any]] = []

    def flush() -> None:
        if 0 < len(run) < DEGENERATE_REPEAT_RUN:
            kept.extend(run)
        elif run:
            logger.info(
                "[Commio ASR] Dropped degenerate repeat (%dx): %s",
                len(run),
                run[0].get("text", "")[:60],
            )
        run.clear()

    for segment in segments:
        key = " ".join(_normalize_for_match(segment.get("text", "")))
        if run and key == " ".join(_normalize_for_match(run[0].get("text", ""))):
            run.append(segment)
        else:
            flush()
            run.append(segment)
    flush()

    return kept


def _drop_repeated_prefix(previous_words: List[str], next_words: List[str]) -> List[str]:
    """Remove the leading words of ``next_words`` already spoken at the tail of
    the previous chunk, so overlapping audio does not duplicate text."""
    if not previous_words or not next_words:
        return next_words

    limit = min(len(previous_words), len(next_words))
    for size in range(limit, 0, -1):
        if previous_words[-size:] == next_words[:size]:
            return next_words[size:]
    return next_words


# ─── Processor ─────────────────────────────────────────────────────────────


class SpeechProcessor:
    """Loads the Whisper model once and transcribes candidate audio in chunks."""

    def __init__(self, config: Optional[SpeechConfig] = None) -> None:
        self.config = config or SpeechConfig.from_env()
        self._processor = None
        self._model = None
        self._device: Optional[str] = None
        self._dtype: Optional[str] = None
        self._load_lock = threading.Lock()
        self._inference_lock = threading.Lock()

    # ── Model lifecycle ──

    def _load_processor(self, model_id: str) -> Any:
        """Load Whisper's processor across legacy tokenizer metadata formats.

        Some Whisper checkpoints publish ``extra_special_tokens`` as a list,
        while newer Transformers expects a mapping and calls ``.keys()``.
        Keep the compatibility conversion local to processor loading so the
        rest of the tokenizer behavior remains owned by Transformers.
        """
        from transformers import AutoProcessor

        try:
            return AutoProcessor.from_pretrained(model_id)
        except AttributeError as error:
            if "'list' object has no attribute 'keys'" not in str(error):
                raise

            from transformers import PreTrainedTokenizerBase

            original = PreTrainedTokenizerBase._set_model_specific_special_tokens

            def normalize_special_tokens(tokenizer: Any, special_tokens: Any) -> None:
                if isinstance(special_tokens, list):
                    special_tokens = {
                        f"extra_special_token_{index}": token
                        for index, token in enumerate(special_tokens)
                    }
                original(tokenizer, special_tokens)

            PreTrainedTokenizerBase._set_model_specific_special_tokens = (
                normalize_special_tokens
            )
            try:
                logger.warning(
                    "[Commio ASR] Normalizing legacy extra_special_tokens metadata "
                    "for Transformers compatibility"
                )
                return AutoProcessor.from_pretrained(model_id)
            finally:
                PreTrainedTokenizerBase._set_model_specific_special_tokens = original

    @property
    def device(self) -> str:
        if self._device is None:
            self._device = self._resolve_device()
        return self._device

    def _resolve_device(self) -> str:
        import torch

        preference = self.config.device_preference
        cuda_available = torch.cuda.is_available()

        if preference == "cuda":
            if not cuda_available:
                logger.warning(
                    "[Commio ASR] COMMIO_ASR_DEVICE=cuda but CUDA is unavailable; using CPU"
                )
                return "cpu"
            return "cuda"
        if preference == "cpu":
            return "cpu"
        return "cuda" if cuda_available else "cpu"

    @property
    def dtype_name(self) -> str:
        if self._dtype is None:
            self._dtype = self._resolve_dtype()
        return self._dtype

    def _resolve_dtype(self) -> str:
        """Pick the compute dtype, defaulting to fp32.

        fp16 is unsafe here by default. On the Turing-class laptop GPUs this
        runs on (compute capability 7.5) the Whisper decoder emits a constant
        token stream under fp16 -- the whole window collapses to ``!`` with no
        error raised -- so every transcription silently loses its content while
        still reporting success. fp32 costs memory but decodes correctly.

        ``COMMIO_ASR_DTYPE`` (or the legacy ``COMMIO_ASR_COMPUTE_TYPE``) can
        still force ``float16`` on hardware verified to handle it.
        """
        configured = (
            os.getenv("COMMIO_ASR_DTYPE", "")
            or os.getenv("COMMIO_ASR_COMPUTE_TYPE", "")
        ).strip().lower()
        if configured:
            if configured not in {"float16", "float32"}:
                logger.warning(
                    "[Commio ASR] Unknown COMMIO_ASR_DTYPE=%r; using float32",
                    configured,
                )
                return "float32"
            if configured == "float16" and self.device != "cuda":
                logger.warning(
                    "[Commio ASR] COMMIO_ASR_DTYPE=float16 requires the cuda "
                    "device; using float32 on %s",
                    self.device,
                )
                return "float32"
            return configured

        return "float32"

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def load(self) -> "SpeechProcessor":
        """Load the processor and model. Safe to call repeatedly."""
        if self._model is not None:
            return self

        with self._load_lock:
            if self._model is not None:
                return self

            import torch
            from transformers import WhisperForConditionalGeneration

            device = self.device
            dtype_name = self.dtype_name
            dtype = getattr(torch, dtype_name)

            logger.info("[Commio ASR] Loading model...")
            logger.info("[Commio ASR] Model: %s", self.config.model_id)
            logger.info("[Commio ASR] Device: %s", device)

            started = time.monotonic()
            try:
                processor = self._load_processor(self.config.model_id)

                load_kwargs: Dict[str, Any] = {"low_cpu_mem_usage": True}
                try:
                    self._model = WhisperForConditionalGeneration.from_pretrained(
                        self.config.model_id, dtype=dtype, **load_kwargs
                    )
                except TypeError:
                    # transformers < 4.56 uses the ``torch_dtype`` argument name.
                    self._model = WhisperForConditionalGeneration.from_pretrained(
                        self.config.model_id, torch_dtype=dtype, **load_kwargs
                    )
            except Exception as exc:  # noqa: BLE001 - surfaced as a typed error
                raise SpeechError(
                    "ASR_MODEL_LOAD_FAILED",
                    "The speech recognition model could not be loaded.",
                    details=f"{type(exc).__name__}: {exc}",
                ) from exc

            if any(p.is_meta for p in self._model.parameters()):
                self._model.to_empty(device=device)
            else:
                self._model.to(device)
            self._model.eval()
            self._processor = processor

            self._apply_generation_defaults()

            logger.info(
                "[Commio ASR] Model loaded successfully (%.1fs, %s, %s)",
                time.monotonic() - started,
                device,
                dtype_name,
            )
            return self

    def _apply_generation_defaults(self) -> None:
        """Neutralize the checkpoint's baked-in English decoder forcing.

        The published ``config.json`` pins ``forced_decoder_ids`` to
        ``<|en|>``/``translate``, which is wrong for interview audio whose
        language is not known ahead of time. The language is therefore left
        unset unless the operator pins ``COMMIO_ASR_LANGUAGE``; an unset
        language makes the decoder auto-detect it from the audio.
        """
        generation_config = self._model.generation_config
        if getattr(generation_config, "forced_decoder_ids", None):
            generation_config.forced_decoder_ids = None
            logger.info("[Commio ASR] Cleared checkpoint forced_decoder_ids")
        generation_config.max_length = self.config.max_new_tokens
        generation_config.language = self.config.language
        generation_config.task = "transcribe"
        generation_config.return_timestamps = True

    def ensure_loaded(self) -> "SpeechProcessor":
        if self._model is None:
            return self.load()
        return self

    def unload(self) -> None:
        """Release the model. Only used by tests and shutdown paths."""
        import gc

        import torch

        self._model = None
        self._processor = None
        self._device = None
        self._dtype = None
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    # ── Inference ──

    def _generate(self, chunk_samples, chunk_start: float) -> List[Dict[str, Any]]:
        """Transcribe one Whisper-sized window, returning absolute-timed segments."""
        import torch

        self.ensure_loaded()
        processor = self._processor
        model = self._model

        features = processor(
            chunk_samples,
            sampling_rate=DEFAULT_SAMPLE_RATE,
            return_tensors="pt",
            return_attention_mask=False,
        )
        # The processor emits float32 features, but the model runs in its own
        # dtype (fp16 on CUDA). Feeding float32 into fp16 Conv1D weights raises
        # "Input type (float) and bias type (Half)", so the features must be
        # cast to the dtype the loaded weights actually use.
        #
        # The dtype is read off the weights rather than `self._dtype`: that
        # attribute caches the *name* ("float16") for the API status payload,
        # and `Tensor.to()` rejects a string.
        model_dtype = next(model.parameters()).dtype

        input_features = features["input_features"].to(device=self.device, dtype=model_dtype)

        generate_kwargs: Dict[str, Any] = {
            "max_new_tokens": self.config.max_new_tokens,
            "return_timestamps": True,
            "task": "transcribe",
        }
        # Only pin the language when configured; otherwise let the decoder detect it.
        if self.config.language:
            generate_kwargs["language"] = self.config.language

        try:
            with torch.no_grad():
                generated_ids = model.generate(input_features, **generate_kwargs)
        except torch.cuda.OutOfMemoryError as exc:
            torch.cuda.empty_cache()
            raise SpeechError(
                "ASR_OUT_OF_MEMORY",
                "The GPU ran out of memory while transcribing this interview.",
                details=str(exc),
            ) from exc
        except SpeechError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise SpeechError(
                "ASR_GENERATION_FAILED",
                "The speech recognition model failed on this audio segment.",
                details=f"{type(exc).__name__}: {exc}",
            ) from exc

        del input_features, features

        if generated_ids.numel() == 0:
            raise SpeechError(
                "ASR_INVALID_GENERATION_SHAPE",
                "The speech recognition model returned an invalid token sequence.",
                details=f"Received an empty token tensor with shape {tuple(generated_ids.shape)}.",
            )
        generated_ids = generated_ids.squeeze()
        if generated_ids.ndim == 0:
            generated_ids = generated_ids.unsqueeze(0)
        if generated_ids.ndim != 1:
            raise SpeechError(
                "ASR_INVALID_GENERATION_SHAPE",
                "The speech recognition model returned an unexpected number of token sequences.",
                details=f"Expected one token sequence for this audio chunk, received shape {tuple(generated_ids.shape)}.",
            )

        # Decode one flat sequence: the timestamp decoder iterates scalar token
        # ids and fails if generation leaves singleton dimensions around them.
        sequence = generated_ids.tolist()

        # A collapsed numeric path emits one token forever and decodes to filler like
        # "!!!!!" with no error. Reporting that as "no speech" would send the
        # user hunting for a microphone problem they do not have, so the
        # degenerate case is named for what it is.
        if len(sequence) >= 32 and len(set(sequence)) <= 2:
            raise SpeechError(
                "ASR_NUMERIC_COLLAPSE",
                "The speech model produced no usable output on this audio.",
                details=(
                    f"The decoder emitted {len(sequence)} tokens using only "
                    f"{len(set(sequence))} distinct ids in {self.dtype_name} on "
                    f"{self.device}. This is a numeric failure, not silence: "
                    "retry with COMMIO_ASR_DTYPE=float32."
                ),
            )

        decoded = processor.decode(
            sequence, skip_special_tokens=False, decode_with_timestamps=True
        )
        return self._parse_segments(decoded, chunk_start, chunk_samples)

    def transcribe_samples(self, samples) -> List[Dict[str, Any]]:
        """Transcribe an in-memory 16 kHz mono float audio buffer."""
        if len(samples) == 0:
            return []
        with self._inference_lock:
            return self._generate(samples, 0.0)

    def _parse_segments(
        self, decoded: str, chunk_start: float, chunk_samples
    ) -> List[Dict[str, Any]]:
        """Convert ``<|ts|>`` marker output into absolute-timed segments."""
        chunk_duration = len(chunk_samples) / float(DEFAULT_SAMPLE_RATE)
        markers = list(_TIMESTAMP_MARKER.finditer(decoded))

        if not markers:
            # No timestamp tokens were emitted. Report the window itself so the
            # caller can label the precision rather than invent word timings.
            text = _CONTROL_TOKEN.sub("", decoded).strip()
            if not text:
                return []
            return _drop_degenerate_repeats(
                [
                    {
                        "start": round(chunk_start, 2),
                        "end": round(chunk_start + chunk_duration, 2),
                        "text": text,
                        "timestamp_source": "chunk_bounds",
                    }
                ]
            )

        segments: List[Dict[str, Any]] = []

        for position, marker in enumerate(markers):
            text_start = marker.end()
            text_end = markers[position + 1].start() if position + 1 < len(markers) else len(decoded)

            text = _CONTROL_TOKEN.sub("", decoded[text_start:text_end]).strip()
            if not text:
                continue

            start = chunk_start + float(marker.group(1).replace(",", "."))
            if position + 1 < len(markers):
                end = chunk_start + float(markers[position + 1].group(1).replace(",", "."))
            else:
                end = chunk_start + chunk_duration

            if end <= start:
                end = min(chunk_start + chunk_duration, start + 0.5)

            segments.append(
                {
                    "start": round(start, 3),
                    "end": round(end, 3),
                    "text": text,
                    "timestamp_source": "whisper_segment_tokens",
                }
            )

        return _drop_degenerate_repeats(segments)

    def transcribe(self, audio_path: str | os.PathLike[str]) -> TranscriptionResult:
        """Transcribe a candidate audio file end to end.

        Long recordings are split into overlapping Whisper-sized windows; the
        overlap is de-duplicated on merge so no sentence is duplicated.
        """
        source = Path(audio_path).expanduser()
        prepared: Optional[PreparedAudio] = None

        try:
            prepared = prepare_audio(source)
            info = probe_audio(prepared.path)
            samples = load_audio_array(prepared.path)

            duration = float(info.duration_seconds) or (len(samples) / DEFAULT_SAMPLE_RATE)
            logger.info("[Commio ASR] Audio duration: %.1fs", duration)

            if len(samples) == 0:
                raise SpeechError("ASR_EMPTY_AUDIO", "The candidate audio contains no samples.")

            chunks = list(
                iter_audio_chunks(
                    samples,
                    DEFAULT_SAMPLE_RATE,
                    chunk_seconds=self.config.chunk_seconds,
                    overlap_seconds=self.config.overlap_seconds,
                )
            )
            logger.info("[Commio ASR] Processing %d chunks", len(chunks))

            # One generation at a time keeps peak memory flat for long interviews.
            with self._inference_lock:
                segments = self._transcribe_chunks(chunks)

            if not segments:
                raise SpeechError(
                    "ASR_EMPTY_TRANSCRIPT",
                    "No speech was recognised in the candidate audio track.",
                )

            for index, segment in enumerate(segments):
                segment["id"] = index
            segments.sort(key=lambda s: (s["start"], s["end"]))

            # The final window is usually shorter than 30s, but the decoder still
            # lays timestamps on a 30s grid, so a hallucinating tail can report
            # speech past the end of the recording. Clamp to what actually exists.
            segments = _clamp_to_duration(segments, duration)

            for index, segment in enumerate(segments):
                segment["id"] = index

            text = " ".join(s["text"].strip() for s in segments if s.get("text")).strip()
            words = _normalize_for_match(text)
            if not words:
                # Segments existed but carried no words — Whisper emitted
                # punctuation or control tokens only. That is not a transcript,
                # and letting it through would report a completed session with
                # zero words and an empty report.
                raise SpeechError(
                    "ASR_EMPTY_TRANSCRIPT",
                    "No speech was recognised in the candidate audio track.",
                )

            word_count = len(words)

            logger.info("[Commio ASR] Transcription complete")
            logger.info("[Commio ASR] Word count: %d", word_count)

            return TranscriptionResult(
                model=self.config.model_id,
                device=self.device,
                dtype=self.dtype_name,
                text=text,
                segments=segments,
                duration_seconds=duration,
                language="ar-en",
                chunk_count=len(chunks),
                word_count=word_count,
            )

        except AudioError as exc:
            raise SpeechError(exc.code, exc.message, exc.details) from exc
        finally:
            cleanup_prepared_audio(prepared)

    def _transcribe_chunks(self, chunks: Sequence[AudioChunk]) -> List[Dict[str, Any]]:
        merged: List[Dict[str, Any]] = []
        previous_tail: List[str] = []
        previous_end = 0.0

        for chunk in chunks:
            logger.info(
                "[Commio ASR] Chunk %d/%d (%.1fs–%.1fs)",
                chunk.index + 1,
                len(chunks),
                chunk.start,
                chunk.end,
            )

            chunk_segments = self._generate(chunk.samples, chunk.start)

            if not merged:
                merged.extend(chunk_segments)
            else:
                for segment in chunk_segments:
                    # Real timestamps already tell us how much of this window the
                    # previous chunk covered; anything fully behind it is dropped.
                    if segment["end"] <= previous_end - 0.25:
                        continue

                    words = _normalize_for_match(segment["text"])
                    trimmed = _drop_repeated_prefix(previous_tail, words)
                    if len(trimmed) != len(words) and trimmed:
                        segment = {**segment, "text": " ".join(trimmed)}

                    if not segment["text"].strip():
                        continue
                    merged.append(segment)

            if chunk_segments:
                previous_end = max(s["end"] for s in chunk_segments)
                previous_tail = _normalize_for_match(
                    " ".join(s["text"] for s in chunk_segments[-3:])
                )

        return merged


# ─── Singleton ─────────────────────────────────────────────────────────────

_processor_lock = threading.Lock()
_singleton: Optional[SpeechProcessor] = None


def get_speech_processor(config: Optional[SpeechConfig] = None) -> SpeechProcessor:
    """Return the process-wide :class:`SpeechProcessor` (lazily constructed)."""
    global _singleton

    if _singleton is not None and config is None:
        return _singleton

    with _processor_lock:
        if _singleton is None or config is not None:
            _singleton = SpeechProcessor(config or SpeechConfig.from_env())
        return _singleton


def reset_speech_processor() -> None:
    """Drop the singleton and free its weights."""
    global _singleton

    with _processor_lock:
        if _singleton is not None:
            _singleton.unload()
        _singleton = None


# ─── Session orchestration ─────────────────────────────────────────────────


def _write_json(path: Path, payload: Dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return path


def analyze_candidate_audio(
    session_id: str,
    *,
    audio_path: str | os.PathLike[str] | None = None,
    processor: Optional[SpeechProcessor] = None,
    write_outputs: bool = True,
    asr_engine: str = "whisper",
) -> Dict[str, Any]:
    """Transcribe the candidate track and produce the Commio speech analysis.

    Writes ``transcript.json``, ``speech_metrics.json`` and
    ``speech_timeline.json`` into the session's ``tips_output`` directory. It
    only ever adds files; existing TIPS outputs are left untouched.
    """
    from utils.speech_metrics import (
        build_speech_findings,
        build_speech_metrics,
        build_speech_timeline,
    )

    processor = processor or get_speech_processor()
    source = Path(audio_path) if audio_path else candidate_audio_path(session_id)

    if not source.exists():
        raise SpeechError(
            "CANDIDATE_AUDIO_NOT_FOUND",
            "Candidate audio was not found for this session.",
            details=f"Expected: {source.name}",
        )

    logger.info("[Commio ASR] Session: %s", session_id)

    if asr_engine == "faster-whisper-commio":
        result = _transcribe_faster_whisper_commio(session_id, source)
    elif asr_engine == "faster-whisper":
        result = _transcribe_faster_whisper(session_id, source)
    else:
        result = processor.transcribe(source)

    samples = load_audio_array(prepared_candidate := _normalized_copy(source))
    try:
        metrics = build_speech_metrics(
            text=result.text,
            segments=result.segments,
            duration_seconds=result.duration_seconds,
            samples=samples,
            sample_rate=DEFAULT_SAMPLE_RATE,
        )
    finally:
        cleanup_prepared_audio(prepared_candidate)

    timeline = build_speech_timeline(metrics)
    findings = build_speech_findings(metrics)

    transcript_document = {
        "session_id": session_id,
        "model": result.model,
        "status": "completed",
        "language": result.language,
        "duration_seconds": round(result.duration_seconds, 2),
        "text": result.text,
        "word_count": result.word_count,
        "segment_count": len(result.segments),
        "chunk_count": result.chunk_count,
        "timestamp_source": result.timestamp_source,
        "device": result.device,
        "segments": result.segments,
        "generated_at": int(time.time() * 1000),
    }

    metrics_document = {
        "session_id": session_id,
        "model": result.model,
        **metrics,
        # Observation -> Evidence -> Impact -> Recommendation, computed from the
        # measured values above. No psychological speculation.
        "findings": findings,
        "generated_at": int(time.time() * 1000),
    }

    timeline_document = {
        "session_id": session_id,
        **timeline,
        "generated_at": int(time.time() * 1000),
    }

    if write_outputs:
        _write_json(transcript_path(session_id), transcript_document)
        _write_json(speech_metrics_path(session_id), metrics_document)
        _write_json(speech_timeline_path(session_id), timeline_document)
        logger.info(
            "[Commio ASR] Saved transcript/metrics/timeline for session %s", session_id
        )

    basic = metrics["basic"]
    logger.info("[Commio ASR] WPM: %.0f", basic["words_per_minute"])

    return {
        "session_id": session_id,
        "model": result.model,
        "device": result.device,
        "transcription": {
            "text": result.text,
            "segments": result.segments,
            "segment_count": len(result.segments),
            "word_count": result.word_count,
            "duration_seconds": round(result.duration_seconds, 2),
            "language": result.language,
            "timestamp_source": result.timestamp_source,
        },
        "speech_metrics": {
            "words_per_minute": basic["words_per_minute"],
            "spoken_duration_seconds": basic["spoken_duration_seconds"],
            "duration_seconds": basic["duration_seconds"],
            "word_count": basic["word_count"],
            "pause_count": metrics["pauses"]["pause_count"],
            "longest_pause_seconds": metrics["pauses"]["longest_pause_seconds"],
            "filler_count": metrics["fillers"]["filler_count"],
            "repetition_count": metrics["repetitions"]["repetition_count"],
            "language_usage": metrics["language_usage"],
            "code_switch_events": metrics["code_switch_events"],
        },
        "speech_timeline": timeline,
        "findings": findings,
        "outputs": {
            "transcript": str(transcript_path(session_id)),
            "speech_metrics": str(speech_metrics_path(session_id)),
            "speech_timeline": str(speech_timeline_path(session_id)),
        },
    }


@dataclass(frozen=True)
class CommioCT2Config:
    model_path: str = "models/commio-whisper-medium-ct2"
    device: str = "cuda"
    compute_type: str = "float16"
    batch_size: int = 8
    beam_size: int = 2
    word_timestamps: bool = False
    language: Optional[str] = None

    @classmethod
    def from_env(cls) -> "CommioCT2Config":
        model_path = os.getenv(
            "COMMIO_CT2_MODEL", "models/commio-whisper-medium-ct2"
        ).strip() or "models/commio-whisper-medium-ct2"

        device = os.getenv("COMMIO_CT2_DEVICE", "cuda").strip().lower() or "cuda"
        if device not in {"cuda", "cpu", "auto"}:
            logger.warning(
                "[Commio ASR] Unknown COMMIO_CT2_DEVICE=%r; falling back to 'cuda'",
                device,
            )
            device = "cuda"

        compute_type = (
            os.getenv("COMMIO_CT2_COMPUTE_TYPE", "float16").strip().lower()
            or "float16"
        )
        if compute_type not in {"float16", "int8_float16", "int8", "float32"}:
            logger.warning(
                "[Commio ASR] Unknown COMMIO_CT2_COMPUTE_TYPE=%r; "
                "falling back to 'float16'",
                compute_type,
            )
            compute_type = "float16"

        batch_size = _env_int("COMMIO_CT2_BATCH_SIZE", 8)
        if batch_size < 1:
            logger.warning(
                "[Commio ASR] COMMIO_CT2_BATCH_SIZE=%d is invalid; using 8",
                batch_size,
            )
            batch_size = 8

        beam_size = _env_int("COMMIO_CT2_BEAM_SIZE", 2)
        if beam_size < 1:
            logger.warning(
                "[Commio ASR] COMMIO_CT2_BEAM_SIZE=%d is invalid; using 2",
                beam_size,
            )
            beam_size = 2

        word_timestamps = os.getenv(
            "COMMIO_CT2_WORD_TIMESTAMPS", "false"
        ).strip().lower() in {"1", "true", "yes", "on"}

        raw_language = os.getenv("COMMIO_CT2_LANGUAGE", "").strip()
        language = raw_language.casefold() if raw_language.casefold() not in AUTO_LANGUAGE_ALIASES else None
        if language is not None:
            from transformers.models.whisper.tokenization_whisper import TO_LANGUAGE_CODE

            if language not in TO_LANGUAGE_CODE and language not in set(
                TO_LANGUAGE_CODE.values()
            ):
                logger.warning(
                    "[Commio ASR] Unknown COMMIO_CT2_LANGUAGE=%r; "
                    "auto-detecting instead",
                    raw_language,
                )
                language = None

        try:
            import torch

            cuda_available = bool(torch.cuda.is_available())
        except Exception:
            cuda_available = False

        if device == "cuda" and not cuda_available:
            logger.warning(
                "[Commio ASR] CUDA is unavailable; falling back COMMIO_CT2_DEVICE "
                "to 'cpu'"
            )
            device = "cpu"
            compute_type = "int8" if compute_type == "int8" else "float32"
        elif device == "auto":
            device = "cuda" if cuda_available else "cpu"
            if device == "cpu" and compute_type not in {"int8"}:
                compute_type = "float32"
        elif device == "cpu" and compute_type not in {"int8"}:
            compute_type = "float32"

        return cls(
            model_path=model_path,
            device=device,
            compute_type=compute_type,
            batch_size=batch_size,
            beam_size=beam_size,
            word_timestamps=word_timestamps,
            language=language,
        )


_commio_ct2_cache: Dict[Tuple[str, str, str], Tuple[Any, Any]] = {}
_commio_ct2_lock = threading.Lock()
_commio_ct2_inference_lock = threading.Lock()


def reset_commio_ct2_engine() -> None:
    """Clear the converted CTranslate2 cache and release accelerator memory."""
    global _commio_ct2_cache

    with _commio_ct2_lock:
        _commio_ct2_cache = {}
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def _get_commio_ct2_pipeline(config: CommioCT2Config) -> Any:
    model_path = Path(config.model_path)
    if not model_path.is_absolute():
        model_path = Path(__file__).resolve().parents[1] / model_path

    if not model_path.exists():
        raise SpeechError(
            "ASR_CT2_MODEL_NOT_FOUND",
            "The converted CTranslate2 model was not found.",
            details=(
                "Run scripts/convert_commio_ct2.py first. "
                f"Expected: {model_path}"
            ),
        )

    key = (str(model_path), config.device, config.compute_type)
    with _commio_ct2_lock:
        cached = _commio_ct2_cache.get(key)
        if cached is not None:
            return cached[1]

        try:
            from faster_whisper import BatchedInferencePipeline, WhisperModel

            model = WhisperModel(
                str(model_path),
                device=config.device,
                compute_type=config.compute_type,
            )
            pipeline = BatchedInferencePipeline(model)
        except Exception as exc:
            raise SpeechError(
                "ASR_MODEL_LOAD_FAILED",
                "Could not load the converted CTranslate2 model.",
                details=str(exc),
            ) from exc

        _commio_ct2_cache[key] = (model, pipeline)
        return pipeline


def _transcribe_faster_whisper_commio(
    session_id: str, source: Path
) -> TranscriptionResult:
    """Transcribe with the converted Arabic-English fine-tune via batched CTranslate2."""
    del session_id
    config = CommioCT2Config.from_env()
    pipeline = _get_commio_ct2_pipeline(config)

    logger.info(
        "[Commio ASR] model: %s, device: %s, compute: %s, batch: %d, beam: %d",
        config.model_path,
        config.device,
        config.compute_type,
        config.batch_size,
        config.beam_size,
    )

    started = time.perf_counter()
    segments: List[Dict[str, Any]] = []
    text_parts: List[str] = []
    try:
        with _commio_ct2_inference_lock:
            segments_iter, info = pipeline.transcribe(
                str(source),
                batch_size=config.batch_size,
                beam_size=config.beam_size,
                language=config.language,
                task="transcribe",
                word_timestamps=config.word_timestamps,
                vad_filter=True,
                condition_on_previous_text=False,
                # TODO: tune min_silence_duration_ms for Arabic code-switching.
            )
            for seg in segments_iter:
                if isinstance(seg, dict):
                    start_value = seg.get("start", seg.get("start_sec"))
                    end_value = seg.get("end", seg.get("end_sec"))
                    segment_text = seg.get("text")
                else:
                    start_value = getattr(seg, "start", None)
                    end_value = getattr(seg, "end", None)
                    segment_text = getattr(seg, "text", None)

                try:
                    start = float(start_value)
                    end = float(end_value)
                except (TypeError, ValueError, OverflowError) as exc:
                    raise SpeechError(
                        "ASR_INVALID_SEGMENT",
                        "Commio CT2 returned a segment with invalid timestamps.",
                        details=f"Segment type: {type(seg).__name__}",
                    ) from exc
                if not isinstance(segment_text, str):
                    raise SpeechError(
                        "ASR_INVALID_SEGMENT",
                        "Commio CT2 returned a segment with invalid text.",
                        details=f"Segment type: {type(seg).__name__}",
                    )

                text = segment_text.strip()
                segments.append(
                    {
                        "start": round(start, 3),
                        "end": round(end, 3),
                        "text": text,
                        "timestamp_source": "faster_whisper_commio",
                    }
                )
                if text:
                    text_parts.append(text)
    except SpeechError:
        raise
    except Exception as exc:
        message = str(exc).lower()
        if "out of memory" in message or "oom" in message:
            raise SpeechError(
                "ASR_OUT_OF_MEMORY",
                "The converted CTranslate2 model ran out of memory.",
                details="Retry with a lower COMMIO_CT2_BATCH_SIZE.",
            ) from exc
        raise SpeechError(
            "ASR_GENERATION_FAILED",
            "The converted CTranslate2 engine could not generate a transcript.",
            details=str(exc),
        ) from exc

    if isinstance(info, dict):
        duration_value = info.get("duration")
        language = info.get("language")
    else:
        duration_value = getattr(info, "duration", None)
        language = getattr(info, "language", None)
    duration = float(duration_value) if duration_value else 0.0

    segments = [segment for segment in segments if segment["text"].strip()]
    segments = _drop_degenerate_repeats(segments)
    segments.sort(key=lambda segment: (segment["start"], segment["end"]))
    if duration <= 0 and segments:
        duration = float(segments[-1]["end"])
    if duration <= 0:
        prepared = None
        try:
            prepared = prepare_audio(source)
            samples = load_audio_array(prepared)
            duration = float(len(samples) / DEFAULT_SAMPLE_RATE)
        except AudioError as exc:
            raise SpeechError(exc.code, exc.message, exc.details) from exc
        finally:
            if prepared is not None:
                cleanup_prepared_audio(prepared)
    segments = _clamp_to_duration(segments, duration)
    for index, segment in enumerate(segments):
        segment["id"] = index

    text = " ".join(segment["text"] for segment in segments).strip()
    normalized_tokens = _normalize_for_match(text)

    numeric_text = text.strip()
    distinct_tokens = set(normalized_tokens)
    if (
        (len(numeric_text) >= 5 and not normalized_tokens)
        or (len(numeric_text) >= 20 and len(distinct_tokens) <= 2)
    ):
        raise SpeechError(
            "ASR_NUMERIC_COLLAPSE",
            "The transcript appears to be a numeric or repeated-character collapse.",
            details=(
                "Retry with COMMIO_CT2_COMPUTE_TYPE=int8_float16 or "
                "COMMIO_CT2_COMPUTE_TYPE=float32."
            ),
        )

    if not normalized_tokens:
        raise SpeechError(
            "ASR_EMPTY_TRANSCRIPT",
            "No speech was recognised in the candidate audio track.",
        )

    word_count = len(normalized_tokens)
    elapsed = time.perf_counter() - started
    logger.info(
        "[Commio ASR] %d words, %.1f seconds",
        word_count,
        elapsed,
    )

    return TranscriptionResult(
        model=config.model_path,
        device=config.device,
        dtype=config.compute_type,
        text=text,
        segments=segments,
        duration_seconds=duration,
        language=language or "ar-en",
        chunk_count=len(segments),
        word_count=word_count,
        timestamp_source="faster_whisper_commio",
    )


def _transcribe_faster_whisper(session_id: str, source: Path) -> TranscriptionResult:
    """Transcribe using faster-whisper (CTranslate2) instead of Whisper transformers."""
    from faster_whisper import WhisperModel

    model_id = os.getenv("COMMIO_FASTER_WHISPER_MODEL", "Systran/faster-distil-whisper-large-v3")
    device = os.getenv("COMMIO_FASTER_WHISPER_DEVICE", "cuda")
    compute_type = os.getenv("COMMIO_FASTER_WHISPER_COMPUTE_TYPE", "float16")

    logger.info("[Commio ASR] faster-whisper model: %s on %s (%s)", model_id, device, compute_type)

    model = WhisperModel(model_id, device=device, compute_type=compute_type)
    segments_iter, info = model.transcribe(
        str(source),
        beam_size=5,
        word_timestamps=True,
        vad_filter=True,
        language=None,
    )

    segments: List[Dict[str, Any]] = []
    text_parts: List[str] = []
    for seg in segments_iter:
        if isinstance(seg, dict):
            start_value = seg.get("start", seg.get("start_sec"))
            end_value = seg.get("end", seg.get("end_sec"))
            segment_text = seg.get("text")
        else:
            start_value = getattr(seg, "start", None)
            end_value = getattr(seg, "end", None)
            segment_text = getattr(seg, "text", None)

        try:
            start = float(start_value)
            end = float(end_value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise SpeechError(
                "ASR_INVALID_SEGMENT",
                "Faster Whisper returned a segment with invalid timestamps.",
                details=f"Segment type: {type(seg).__name__}",
            ) from exc
        if not isinstance(segment_text, str):
            raise SpeechError(
                "ASR_INVALID_SEGMENT",
                "Faster Whisper returned a segment with invalid text.",
                details=f"Segment type: {type(seg).__name__}",
            )

        text = segment_text.strip()
        segments.append(
            {
                "start": round(start, 3),
                "end": round(end, 3),
                "text": text,
                "timestamp_source": "faster_whisper",
            }
        )
        if text:
            text_parts.append(text)

    if isinstance(info, dict):
        duration_value = info.get("duration")
        language = info.get("language")
    else:
        duration_value = getattr(info, "duration", None)
        language = getattr(info, "language", None)
    duration = float(duration_value) if duration_value else 0.0
    text = " ".join(text_parts).strip()
    word_count = len(text.split()) if text else 0

    logger.info("[Commio ASR] faster-whisper complete: %d words, %.1fs", word_count, duration)

    return TranscriptionResult(
        model=model_id,
        device=device,
        dtype=compute_type,
        text=text,
        segments=segments,
        duration_seconds=duration,
        language=language or "ar-en",
        chunk_count=len(segments),
        word_count=word_count,
        timestamp_source="faster_whisper",
    )


def _normalized_copy(source: Path) -> PreparedAudio:
    """Return a Whisper-ready handle for the metric pass.

    ``prepare_audio`` is a no-op when the recording is already 16 kHz mono PCM,
    so this does not duplicate the recording on disk in the normal case.
    """
    try:
        return prepare_audio(source)
    except AudioError as exc:
        raise SpeechError(exc.code, exc.message, exc.details) from exc
