"""Unit tests for the Commio speech recognition layer.

These cover the deterministic parts: audio normalization, chunking, timestamp
parsing, overlap de-duplication, and the measured speech metrics.

The end-to-end transcription tests live in ``test_asr_integration.py`` and are
skipped unless ``COMMIO_RUN_ASR_TESTS=1``, because they load a ~3 GB checkpoint.
"""

from __future__ import annotations

import json
import math
import os
import struct
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

from agents.speech_processor import (
    DEFAULT_ASR_MODEL,
    SpeechConfig,
    SpeechError,
    SpeechProcessor,
    TranscriptionResult,
    _clamp_to_duration,
    _drop_degenerate_repeats,
    _drop_repeated_prefix,
    _normalize_for_match,
    _resolve_language,
    _transcribe_faster_whisper,
    CommioCT2Config,
    analyze_candidate_audio,
    _transcribe_faster_whisper_commio,
    reset_commio_ct2_engine,
)
from utils.audio_utils import (
    AudioError,
    TARGET_SAMPLE_RATE,
    cleanup_prepared_audio,
    convert_to_pcm16k_mono,
    iter_audio_chunks,
    load_audio_array,
    prepare_audio,
    probe_audio,
)
from utils.speech_metrics import (
    FillerDictionary,
    build_speech_findings,
    build_speech_metrics,
    build_speech_timeline,
    detect_speech_regions,
    estimate_language_usage,
    find_pacing_events,
    normalize_token,
    _segments_to_tokens,
)

# ─── Fixtures ─────────────────────────────────────────────────────────────


def _write_wav(path: Path, samples: np.ndarray, sample_rate: int) -> Path:
    """Write a PCM16 WAV from a float array in [-1, 1]."""
    clipped = np.clip(samples, -1.0, 1.0)
    pcm = (clipped * 32767.0).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm.tobytes())
    return path


def _speech_like_signal(duration: float, sample_rate: int = TARGET_SAMPLE_RATE) -> np.ndarray:
    """Alternating tone bursts and true silence, for energy-based detection.

    The silences are deliberately longer than the detector's ``min_silence_ms``
    so they must show up as separate regions.
    """
    samples = np.zeros(int(duration * sample_rate), dtype=np.float32)
    burst = 3.0
    gap = 1.5

    position = 0.0
    while position < duration:
        start = int(position * sample_rate)
        end = min(int((position + burst) * sample_rate), samples.shape[0])
        if end <= start:
            break
        t = np.arange(end - start, dtype=np.float32) / sample_rate
        samples[start:end] = (0.4 * np.sin(2 * math.pi * 220.0 * t)).astype(np.float32)
        position += burst + gap

    return samples


@pytest.fixture
def mono_16k_wav(tmp_path: Path) -> Path:
    return _write_wav(tmp_path / "candidate_16k.wav", _speech_like_signal(6.0), TARGET_SAMPLE_RATE)


@pytest.fixture
def stereo_44k_wav(tmp_path: Path) -> Path:
    """A file that must be converted before Whisper can consume it."""
    duration = 2.0
    sample_rate = 44_100
    t = np.arange(int(duration * sample_rate), dtype=np.float32) / sample_rate
    mono = (0.4 * np.sin(2 * math.pi * 180.0 * t)).astype(np.float32)
    stereo = np.stack([mono, mono * 0.8], axis=1)

    path = tmp_path / "candidate_stereo.wav"
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes((np.clip(stereo, -1, 1) * 32767).astype("<i2").tobytes())
    return path


# ─── Model configuration ──────────────────────────────────────────────────


class TestSpeechConfig:
    def test_defaults_use_the_selected_model(self, monkeypatch):
        for key in list(os.environ):
            if key.startswith("COMMIO_ASR_"):
                monkeypatch.delenv(key, raising=False)
        config = SpeechConfig.from_env()
        assert config.model_id == DEFAULT_ASR_MODEL
        assert config.model_id == "Seif-Eldeen-Sameh/whisper-medium-arabic-codeswitched"

    def test_missing_env_falls_back_to_the_selected_model(self, monkeypatch):
        monkeypatch.delenv("COMMIO_ASR_MODEL", raising=False)
        assert SpeechConfig.from_env().model_id == DEFAULT_ASR_MODEL

    def test_model_id_is_configurable(self, monkeypatch):
        monkeypatch.setenv("COMMIO_ASR_MODEL", "local/whisper-mirror")
        assert SpeechConfig.from_env().model_id == "local/whisper-mirror"

    def test_max_new_tokens_stays_below_target_position_limit(self, monkeypatch):
        # The checkpoint's max_target_positions is 448; 448 would overflow once
        # Whisper has already emitted its decoder start token.
        monkeypatch.setenv("COMMIO_ASR_MAX_NEW_TOKENS", "448")
        assert SpeechConfig.from_env().max_new_tokens < 448

    def test_max_new_tokens_default_is_440(self, monkeypatch):
        monkeypatch.delenv("COMMIO_ASR_MAX_NEW_TOKENS", raising=False)
        assert SpeechConfig.from_env().max_new_tokens == 440

    def test_invalid_numeric_env_uses_default(self, monkeypatch):
        monkeypatch.setenv("COMMIO_ASR_CHUNK_SECONDS", "not-a-number")
        assert SpeechConfig.from_env().chunk_seconds == 30.0

    def test_overlap_is_clamped_below_chunk(self, monkeypatch):
        monkeypatch.setenv("COMMIO_ASR_CHUNK_SECONDS", "10")
        monkeypatch.setenv("COMMIO_ASR_OVERLAP_SECONDS", "30")
        config = SpeechConfig.from_env()
        assert config.overlap_seconds < config.chunk_seconds

    def test_auto_device_prefers_cuda_when_available(self):
        processor = SpeechProcessor(SpeechConfig(device_preference="auto"))
        import torch

        expected = "cuda" if torch.cuda.is_available() else "cpu"
        assert processor.device == expected

    def test_dtype_follows_device(self):
        processor = SpeechProcessor(SpeechConfig(device_preference="cpu"))
        assert processor.dtype_name == "float32"
        assert processor.device == "cpu"

    def test_forced_cuda_falls_back_to_cpu_without_cuda(self):
        import torch

        if torch.cuda.is_available():
            pytest.skip("CUDA is available; the CPU fallback path cannot be asserted")
        processor = SpeechProcessor(SpeechConfig(device_preference="cuda"))
        assert processor.device == "cpu"

    def test_model_is_not_loaded_eagerly(self):
        processor = SpeechProcessor(SpeechConfig.from_env())
        assert processor.is_loaded is False


class TestFasterWhisperAdapter:
    def test_normalizes_mapping_segments_and_info(self, monkeypatch, tmp_path):
        from types import SimpleNamespace

        import faster_whisper

        class FakeWhisperModel:
            def __init__(self, *_args, **_kwargs):
                pass

            def transcribe(self, *_args, **_kwargs):
                return iter(
                    [
                        {"start": 0.0, "end": 1.0, "text": "First segment."},
                        SimpleNamespace(start=1.0, end=2.0, text=" Second segment. "),
                    ]
                ), {"duration": 2.0, "language": "en"}

        monkeypatch.setattr(faster_whisper, "WhisperModel", FakeWhisperModel)
        monkeypatch.setenv("COMMIO_FASTER_WHISPER_MODEL", "fake-model")
        monkeypatch.setenv("COMMIO_FASTER_WHISPER_DEVICE", "cpu")
        monkeypatch.setenv("COMMIO_FASTER_WHISPER_COMPUTE_TYPE", "int8")

        result = _transcribe_faster_whisper("session-id", tmp_path / "audio.wav")

        assert result.text == "First segment. Second segment."
        assert result.duration_seconds == 2.0
        assert result.language == "en"
        assert [segment["start"] for segment in result.segments] == [0.0, 1.0]


class TestCommioCT2Engine:
    def test_dispatch_for_all_three_engines(self, tmp_path, monkeypatch):
        import agents.speech_processor as speech_processor
        import utils.speech_metrics as speech_metrics

        source = tmp_path / "audio.wav"
        source.write_bytes(b"RIFF")
        calls = []

        def fake_result(engine):
            return TranscriptionResult(
                model=engine,
                device="cpu",
                dtype="float32",
                text="hello",
                segments=[{"start": 0.0, "end": 1.0, "text": "hello", "timestamp_source": engine}],
                duration_seconds=1.0,
                language="en",
                chunk_count=1,
                word_count=1,
                timestamp_source=engine,
            )

        monkeypatch.setattr(speech_processor, "_transcribe_faster_whisper_commio", lambda _sid, _src: calls.append("ct2") or fake_result("ct2"))
        monkeypatch.setattr(speech_processor, "_transcribe_faster_whisper", lambda _sid, _src: calls.append("fw") or fake_result("fw"))
        monkeypatch.setattr(speech_processor, "_normalized_copy", lambda _src: _src)
        monkeypatch.setattr(speech_processor, "load_audio_array", lambda _prepared: np.zeros(16000, dtype=np.float32))
        monkeypatch.setattr(speech_processor, "cleanup_prepared_audio", lambda _prepared: None)
        monkeypatch.setattr(speech_metrics, "build_speech_metrics", lambda **_kwargs: {
            "basic": {
                "words_per_minute": 60,
                "spoken_duration_seconds": 1,
                "duration_seconds": 1,
                "word_count": 1,
            },
            "pauses": {"pause_count": 0, "longest_pause_seconds": 0},
            "fillers": {"filler_count": 0},
            "repetitions": {"repetition_count": 0},
            "language_usage": {},
            "code_switch_events": [],
        })
        monkeypatch.setattr(speech_metrics, "build_speech_timeline", lambda _metrics: {})
        monkeypatch.setattr(speech_metrics, "build_speech_findings", lambda _metrics: [])

        processor = type("FakeProcessor", (), {"transcribe": lambda self, _src: calls.append("whisper") or fake_result("whisper")})()
        analyze_candidate_audio("session", audio_path=str(source), processor=processor, write_outputs=False, asr_engine="faster-whisper-commio")
        analyze_candidate_audio("session", audio_path=str(source), processor=processor, write_outputs=False, asr_engine="faster-whisper")
        analyze_candidate_audio("session", audio_path=str(source), processor=processor, write_outputs=False, asr_engine="whisper")
        assert calls == ["ct2", "fw", "whisper"]

    def test_missing_model_dir(self, tmp_path, monkeypatch):
        monkeypatch.setenv("COMMIO_CT2_MODEL", str(tmp_path / "missing"))
        monkeypatch.setenv("COMMIO_CT2_DEVICE", "cpu")
        reset_commio_ct2_engine()
        with pytest.raises(SpeechError) as exc:
            _transcribe_faster_whisper_commio("session-id", tmp_path / "audio.wav")
        assert exc.value.code == "ASR_CT2_MODEL_NOT_FOUND"

    def test_repeated_phrase_loop_is_dropped(self):
        segments = [
            {"start": float(i), "end": float(i + 1), "text": "loop phrase"}
            for i in range(4)
        ]
        assert _drop_degenerate_repeats(segments) == []

    def test_segments_past_duration_are_clamped(self):
        segments = [
            {"start": 9.0, "end": 12.0, "text": "late"},
            {"start": 12.0, "end": 13.0, "text": "past"},
        ]
        clamped = _clamp_to_duration(segments, 10.0)
        assert clamped == [{"start": 9.0, "end": 10.0, "text": "late"}]

    def test_empty_transcript(self, tmp_path, monkeypatch):
        model_dir = tmp_path / "ct2"
        model_dir.mkdir()

        class FakeWhisperModel:
            def __init__(self, *_args, **_kwargs):
                pass

        class FakePipeline:
            def __init__(self, *_args, **_kwargs):
                pass

            def transcribe(self, *_args, **_kwargs):
                return iter([{"start": 0.0, "end": 1.0, "text": "  "}]), {
                    "duration": 1.0,
                    "language": "ar",
                }

        import faster_whisper

        monkeypatch.setattr(faster_whisper, "WhisperModel", FakeWhisperModel)
        monkeypatch.setattr(faster_whisper, "BatchedInferencePipeline", FakePipeline)
        monkeypatch.setenv("COMMIO_CT2_MODEL", str(model_dir))
        monkeypatch.setenv("COMMIO_CT2_DEVICE", "cpu")
        reset_commio_ct2_engine()

        with pytest.raises(SpeechError) as exc:
            _transcribe_faster_whisper_commio("session-id", tmp_path / "audio.wav")
        assert exc.value.code == "ASR_EMPTY_TRANSCRIPT"

    def test_numeric_collapse(self, tmp_path, monkeypatch):
        model_dir = tmp_path / "ct2"
        model_dir.mkdir()

        class FakeWhisperModel:
            def __init__(self, *_args, **_kwargs):
                pass

        class FakePipeline:
            def __init__(self, *_args, **_kwargs):
                pass

            def transcribe(self, *_args, **_kwargs):
                return iter([{"start": 0.0, "end": 1.0, "text": "!!!!!!!!!!"}]), {
                    "duration": 1.0,
                    "language": "ar",
                }

        import faster_whisper

        monkeypatch.setattr(faster_whisper, "WhisperModel", FakeWhisperModel)
        monkeypatch.setattr(faster_whisper, "BatchedInferencePipeline", FakePipeline)
        monkeypatch.setenv("COMMIO_CT2_MODEL", str(model_dir))
        monkeypatch.setenv("COMMIO_CT2_DEVICE", "cpu")
        reset_commio_ct2_engine()

        with pytest.raises(SpeechError) as exc:
            _transcribe_faster_whisper_commio("session-id", tmp_path / "audio.wav")
        assert exc.value.code == "ASR_NUMERIC_COLLAPSE"

    def test_cache_reuses_model_for_same_config(self, tmp_path, monkeypatch):
        model_dir = tmp_path / "ct2"
        model_dir.mkdir()
        constructed = {"count": 0}

        class FakeWhisperModel:
            def __init__(self, *_args, **_kwargs):
                constructed["count"] += 1

        class FakePipeline:
            def __init__(self, *_args, **_kwargs):
                pass

            def transcribe(self, *_args, **_kwargs):
                return iter([{"start": 0.0, "end": 1.0, "text": "hello"}]), {
                    "duration": 1.0,
                    "language": "en",
                }

        import faster_whisper

        monkeypatch.setattr(faster_whisper, "WhisperModel", FakeWhisperModel)
        monkeypatch.setattr(faster_whisper, "BatchedInferencePipeline", FakePipeline)
        monkeypatch.setenv("COMMIO_CT2_MODEL", str(model_dir))
        monkeypatch.setenv("COMMIO_CT2_DEVICE", "cpu")
        reset_commio_ct2_engine()

        _transcribe_faster_whisper_commio("session-id", tmp_path / "audio.wav")
        _transcribe_faster_whisper_commio("session-id", tmp_path / "audio.wav")
        assert constructed["count"] == 1

    def test_invalid_batch_size_uses_default(self, monkeypatch):
        monkeypatch.setenv("COMMIO_CT2_BATCH_SIZE", "not-a-number")
        monkeypatch.setenv("COMMIO_CT2_DEVICE", "cpu")
        assert CommioCT2Config.from_env().batch_size == 8


# ─── Audio normalization ──────────────────────────────────────────────────


class TestAudioUtils:
    def test_probe_reports_stream_facts(self, mono_16k_wav):
        info = probe_audio(mono_16k_wav)
        assert info.sample_rate == TARGET_SAMPLE_RATE
        assert info.channels == 1
        assert info.is_whisper_ready is True

    def test_prepare_audio_skips_conversion_when_already_normalized(self, mono_16k_wav):
        prepared = prepare_audio(mono_16k_wav)
        assert prepared.converted is False
        assert prepared.path == mono_16k_wav
        assert prepared.is_temporary is False
        cleanup_prepared_audio(prepared)

    def test_prepare_audio_converts_unsupported_input(self, stereo_44k_wav, tmp_path):
        prepared = prepare_audio(stereo_44k_wav, work_dir=tmp_path / "work")
        try:
            assert prepared.converted is True
            info = probe_audio(prepared.path)
            assert info.sample_rate == TARGET_SAMPLE_RATE
            assert info.channels == 1
            assert info.is_whisper_ready is True
        finally:
            prepared.path.unlink(missing_ok=True)

    def test_conversion_requires_ffmpeg(self, stereo_44k_wav, monkeypatch):
        monkeypatch.delenv("COMMIO_FFMPEG_PATH", raising=False)
        monkeypatch.setattr("utils.audio_utils.shutil.which", lambda name: None)
        with pytest.raises(AudioError) as excinfo:
            convert_to_pcm16k_mono(stereo_44k_wav, stereo_44k_wav.parent / "out.wav")
        assert excinfo.value.code == "FFMPEG_UNAVAILABLE"

    def test_conversion_reports_a_broken_ffmpeg_binary(self, stereo_44k_wav, monkeypatch):
        monkeypatch.setenv("COMMIO_FFMPEG_PATH", "__definitely_not_ffmpeg__")
        with pytest.raises(AudioError) as excinfo:
            convert_to_pcm16k_mono(stereo_44k_wav, stereo_44k_wav.parent / "out.wav")
        assert excinfo.value.code == "FFMPEG_FAILED"

    def test_missing_file_reports_not_found(self, tmp_path):
        with pytest.raises(AudioError) as excinfo:
            probe_audio(tmp_path / "nope.wav")
        assert excinfo.value.code == "AUDIO_NOT_FOUND"

    def test_empty_file_reports_empty(self, tmp_path):
        empty = tmp_path / "empty.wav"
        empty.write_bytes(b"")
        with pytest.raises(AudioError) as excinfo:
            probe_audio(empty)
        assert excinfo.value.code == "AUDIO_EMPTY"

    def test_corrupt_file_reports_corrupt(self, tmp_path):
        corrupt = tmp_path / "corrupt.wav"
        corrupt.write_bytes(b"this is definitely not a wav file" * 64)
        with pytest.raises(AudioError) as excinfo:
            probe_audio(corrupt)
        assert excinfo.value.code == "AUDIO_CORRUPT"

    def test_stereo_is_downmixed_to_mono(self, stereo_44k_wav, tmp_path):
        prepared = prepare_audio(stereo_44k_wav, work_dir=tmp_path / "work")
        try:
            samples = load_audio_array(prepared.path)
            assert samples.ndim == 1
            assert samples.dtype == np.float32
            assert samples.shape[0] == pytest.approx(2.0 * TARGET_SAMPLE_RATE, rel=0.02)
        finally:
            prepared.path.unlink(missing_ok=True)

    def test_does_not_import_moviepy(self):
        import ast

        tree = ast.parse(Path(sys.modules["utils.audio_utils"].__file__).read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        assert "moviepy" not in imported


# ─── Chunking ─────────────────────────────────────────────────────────────


class TestChunking:
    def test_short_audio_is_a_single_chunk(self, mono_16k_wav):
        samples = load_audio_array(mono_16k_wav)
        chunks = list(iter_audio_chunks(samples, TARGET_SAMPLE_RATE, 30.0, 2.0))
        assert len(chunks) == 1
        assert chunks[0].start == 0.0
        assert chunks[0].end == pytest.approx(len(samples) / TARGET_SAMPLE_RATE, abs=0.05)

    def test_long_audio_is_split_with_overlap(self):
        samples = np.zeros(TARGET_SAMPLE_RATE * 100, dtype=np.float32)
        chunks = list(iter_audio_chunks(samples, TARGET_SAMPLE_RATE, 30.0, 2.0))
        assert len(chunks) > 1
        # stride = chunk - overlap = 28s
        assert chunks[0].start == 0.0
        assert chunks[1].start == pytest.approx(28.0)
        assert chunks[1].start < chunks[0].end, "consecutive windows must overlap"

    def test_chunks_cover_the_whole_recording(self):
        samples = np.zeros(TARGET_SAMPLE_RATE * 95, dtype=np.float32)
        chunks = list(iter_audio_chunks(samples, TARGET_SAMPLE_RATE, 30.0, 2.0))
        assert chunks[-1].end == pytest.approx(95.0, abs=0.05)
        for previous, current in zip(chunks, chunks[1:]):
            assert current.start <= previous.end, "no gap between consecutive chunks"

    def test_zero_overlap_is_supported(self):
        samples = np.zeros(TARGET_SAMPLE_RATE * 60, dtype=np.float32)
        chunks = list(iter_audio_chunks(samples, TARGET_SAMPLE_RATE, 30.0, 0.0))
        assert [round(c.start) for c in chunks] == [0, 30]


# ─── Timestamp handling ───────────────────────────────────────────────────


class TestTimestampParsing:
    """The parser consumes real Whisper timestamp-token output."""

    DECODED = (
        "<|0.00|> بسم الله "
        "<|2.40|> أنا استخدمت Python "
        "<|5.10|> في المشروع"
    )

    def test_segments_use_relative_timestamps_offset_by_chunk(self):
        processor = SpeechProcessor(SpeechConfig(device_preference="cpu"))
        chunk = np.zeros(TARGET_SAMPLE_RATE * 30, dtype=np.float32)
        segments = processor._parse_segments(self.DECODED, 28.0, chunk)

        assert len(segments) == 3
        assert segments[0]["start"] == pytest.approx(28.0)
        assert segments[1]["start"] == pytest.approx(30.4)
        assert segments[2]["start"] == pytest.approx(33.1)
        assert segments[0]["end"] == pytest.approx(30.4)
        assert segments[-1]["end"] == pytest.approx(58.0)  # chunk end

    def test_timestamps_are_monotonic(self):
        processor = SpeechProcessor(SpeechConfig(device_preference="cpu"))
        chunk = np.zeros(TARGET_SAMPLE_RATE * 30, dtype=np.float32)
        segments = processor._parse_segments(self.DECODED, 0.0, chunk)
        starts = [s["start"] for s in segments]
        assert starts == sorted(starts)

    def test_arabic_text_is_preserved(self):
        processor = SpeechProcessor(SpeechConfig(device_preference="cpu"))
        chunk = np.zeros(TARGET_SAMPLE_RATE * 30, dtype=np.float32)
        segments = processor._parse_segments(self.DECODED, 0.0, chunk)
        joined = " ".join(s["text"] for s in segments)
        assert "بسم" in joined
        assert "استخدمت" in joined

    def test_english_technical_terms_are_preserved(self):
        processor = SpeechProcessor(SpeechConfig(device_preference="cpu"))
        chunk = np.zeros(TARGET_SAMPLE_RATE * 30, dtype=np.float32)
        segments = processor._parse_segments(self.DECODED, 0.0, chunk)
        joined = " ".join(s["text"] for s in segments)
        assert "Python" in joined

    def test_missing_timestamp_tokens_is_labelled_not_invented(self):
        processor = SpeechProcessor(SpeechConfig(device_preference="cpu"))
        chunk = np.zeros(TARGET_SAMPLE_RATE * 30, dtype=np.float32)
        segments = processor._parse_segments("نص بدون توقيت", 10.0, chunk)
        assert len(segments) == 1
        assert segments[0]["timestamp_source"] == "chunk_bounds"
        assert segments[0]["start"] == 10.0

    def test_control_tokens_are_stripped(self):
        processor = SpeechProcessor(SpeechConfig(device_preference="cpu"))
        chunk = np.zeros(TARGET_SAMPLE_RATE * 30, dtype=np.float32)
        segments = processor._parse_segments(
            "<|ar|><|transcribe|><|0.00|> مرحبا", 0.0, chunk
        )
        assert "<|" not in segments[0]["text"]
        assert segments[0]["text"] == "مرحبا"

    def test_overlap_prefix_is_dropped(self):
        previous = _normalize_for_match("the answer was clear and the result")
        following = _normalize_for_match("and the result improved latency")
        assert _drop_repeated_prefix(previous, following) == ["improved", "latency"]

    def test_overlap_prefix_keeps_non_overlapping_text(self):
        previous = _normalize_for_match("completely different topic")
        following = _normalize_for_match("the model was deployed")
        assert _drop_repeated_prefix(previous, following) == [
            "the",
            "model",
            "was",
            "deployed",
        ]


# ─── Degenerate decoding guards ───────────────────────────────────────────


def _seg(start: float, end: float, text: str) -> dict:
    return {"start": start, "end": end, "text": text}


class TestDegenerateDecoding:
    """A silent tail makes the decoder loop one phrase until the budget ends.

    On a 100s recording the last window is 16s of real audio laid on a 30s
    timestamp grid, which produced 14 identical hallucinated segments running
    to 114s. Both failure modes are guarded here.
    """

    def test_repeated_phrase_loop_is_dropped(self):
        loop = [_seg(84.0 + 2 * i, 86.0 + 2 * i, "ترجمة من قبل الـ Google Play") for i in range(14)]
        segments = [_seg(0.0, 2.0, "الموضوع اللي استخدمته"), *loop]

        cleaned = _drop_degenerate_repeats(segments)

        assert [s["text"] for s in cleaned] == ["الموضوع اللي استخدمته"]

    def test_two_repeats_are_kept_as_real_speech(self):
        segments = [
            _seg(0.0, 2.0, "تمام"),
            _seg(2.0, 4.0, "تمام"),
            _seg(4.0, 6.0, "نكمل"),
        ]
        assert _drop_degenerate_repeats(segments) == segments

    def test_distinct_segments_are_untouched(self):
        segments = [
            _seg(0.0, 2.0, "استخدمت نموذج"),
            _seg(2.0, 4.0, "llm و APIs"),
            _seg(4.0, 6.0, "للترجمة"),
        ]
        assert _drop_degenerate_repeats(segments) == segments

    def test_loop_followed_by_speech_only_drops_the_loop(self):
        segments = [
            _seg(0.0, 2.0, "بداية"),
            *[_seg(2.0 + i, 3.0 + i, "نص متكرر") for i in range(5)],
            _seg(8.0, 10.0, "نهاية واضحة"),
        ]
        cleaned = _drop_degenerate_repeats(segments)
        assert [s["text"] for s in cleaned] == ["بداية", "نهاية واضحة"]

    def test_timestamps_are_clamped_to_the_recording(self):
        segments = [
            _seg(90.0, 96.0, "كلام حقيقي"),
            _seg(98.0, 108.0, "يتجاوز النهاية"),
            _seg(102.0, 114.0, "بعيدا عن التسجيل"),
        ]
        clamped = _clamp_to_duration(segments, 100.4)

        assert clamped == [
            {"start": 90.0, "end": 96.0, "text": "كلام حقيقي"},
            {"start": 98.0, "end": 100.4, "text": "يتجاوز النهاية"},
        ]

    def test_clamping_truncates_a_partially_valid_segment(self):
        clamped = _clamp_to_duration([_seg(96.0, 108.0, "كلام")], 100.4)
        assert clamped == [{"start": 96.0, "end": 100.4, "text": "كلام"}]

    def test_clamping_keeps_segments_within_bounds(self):
        segments = [_seg(0.0, 5.0, "أول"), _seg(5.0, 10.0, "ثاني")]
        assert _clamp_to_duration(segments, 10.0) == [
            {"start": 0.0, "end": 5.0, "text": "أول"},
            {"start": 5.0, "end": 10.0, "text": "ثاني"},
        ]


# ─── Speech metrics ───────────────────────────────────────────────────────


ARABIC_SWITCH_SEGMENTS = [
    {
        "id": 0,
        "start": 0.0,
        "end": 7.0,
        "text": "I mean, um, I think I think the main issue was latency, so, like, we rebuilt it.",
    },
    {
        "id": 1,
        "start": 7.0,
        "end": 16.0,
        "text": "انا استخدمت Python وFastAPI عشان اعمل backend للـ RAG system يعني ده كان مفيد.",
    },
]


class TestModelInputDtype:
    def test_features_are_cast_to_loaded_model_dtype(self):
        import torch

        class FakeProcessor:
            def __call__(self, *_args, **_kwargs):
                return {"input_features": torch.ones((1, 80, 3000), dtype=torch.float32)}

            def decode(self, *_args, **_kwargs):
                return "recognized words"

        class FakeModel:
            def parameters(self):
                yield torch.nn.Parameter(torch.zeros(1, dtype=torch.float16))

            def generate(self, input_features, **_kwargs):
                assert input_features.dtype == torch.float16
                return torch.ones((1, 1), dtype=torch.long)

        processor = SpeechProcessor(SpeechConfig(device_preference="cpu"))
        processor._processor = FakeProcessor()
        processor._model = FakeModel()

        segments = processor._generate(np.zeros(16_000, dtype=np.float32), 0.0)

        assert segments[0]["text"] == "recognized words"

    def test_timestamp_decoder_receives_flat_token_ids(self):
        import torch

        class FakeProcessor:
            def __call__(self, *_args, **_kwargs):
                return {"input_features": torch.ones((1, 80, 3000), dtype=torch.float32)}

            def decode(self, sequence, **_kwargs):
                assert sequence == [1, 2, 3]
                return "recognized words"

        class FakeModel:
            def parameters(self):
                yield torch.nn.Parameter(torch.zeros(1, dtype=torch.float32))

            def generate(self, _input_features, **_kwargs):
                return torch.tensor([[[1], [2], [3]]], dtype=torch.long)

        processor = SpeechProcessor(SpeechConfig(device_preference="cpu"))
        processor._processor = FakeProcessor()
        processor._model = FakeModel()

        segments = processor._generate(np.zeros(16_000, dtype=np.float32), 0.0)

        assert segments[0]["text"] == "recognized words"


class TestDecoderLanguage:
    """``COMMIO_ASR_LANGUAGE`` is a config sentinel as often as a language name.

    Forwarding ``auto`` verbatim reaches Whisper's ``language_to_id``, which
    only accepts real language names and raises ``Unsupported language: auto``,
    failing every transcription for the session.
    """

    @pytest.mark.parametrize("raw", ["", "auto", "AUTO", "automatic", "detect", "none"])
    def test_auto_sentinels_leave_the_language_unset(self, raw):
        assert SpeechConfig(language=_resolve_language(raw)).language is None

    @pytest.mark.parametrize(
        ("raw", "expected"), [("Arabic", "arabic"), ("ENGLISH", "english"), ("en", "en")]
    )
    def test_real_language_names_and_codes_are_normalized(self, raw, expected):
        assert _resolve_language(raw) == expected

    def test_unknown_language_falls_back_to_auto_detect(self):
        # A typo in the environment must degrade, not break every run.
        assert _resolve_language("arabicc") is None

    def test_auto_sentinel_never_reaches_generate(self):
        import torch
        from transformers import GenerationConfig

        seen = {}

        class FakeProcessor:
            def __call__(self, *_args, **_kwargs):
                return {"input_features": torch.ones((1, 80, 3000), dtype=torch.float32)}

            def decode(self, *_args, **_kwargs):
                return "recognized words"

        class FakeModel:
            generation_config = GenerationConfig()

            def parameters(self):
                yield torch.nn.Parameter(torch.zeros(1, dtype=torch.float32))

            def generate(self, _input_features, **kwargs):
                seen.update(kwargs)
                return torch.ones((1, 1), dtype=torch.long)

        processor = SpeechProcessor(SpeechConfig(language=_resolve_language("auto")))
        processor._processor = FakeProcessor()
        processor._model = FakeModel()
        processor._apply_generation_defaults()

        processor._generate(np.zeros(16_000, dtype=np.float32), 0.0)

        assert "language" not in seen
        assert processor._model.generation_config.language is None


class TestTranscriptionValidation:
    def test_punctuation_only_output_is_not_a_completed_transcript(self, mono_16k_wav, monkeypatch):
        processor = SpeechProcessor(SpeechConfig(device_preference="cpu"))
        monkeypatch.setattr(
            processor,
            "_transcribe_chunks",
            lambda _chunks: [{"start": 0.0, "end": 1.0, "text": "!!!"}],
        )

        with pytest.raises(SpeechError) as excinfo:
            processor.transcribe(mono_16k_wav)

        assert excinfo.value.code == "ASR_EMPTY_TRANSCRIPT"


class TestSpeechMetrics:
    def test_basic_metrics_are_measured(self):
        metrics = build_speech_metrics(
            text="", segments=ARABIC_SWITCH_SEGMENTS, duration_seconds=16.0
        )
        assert metrics["basic"]["duration_seconds"] == 16.0
        assert metrics["basic"]["word_count"] > 0
        assert metrics["estimated"] is False

    def test_pauses_come_from_the_audio_not_the_transcript(self):
        signal = _speech_like_signal(20.0)
        metrics = build_speech_metrics(
            text="",
            segments=[{"id": 0, "start": 0.0, "end": 20.0, "text": "hello world"}],
            duration_seconds=20.0,
            samples=signal,
            sample_rate=TARGET_SAMPLE_RATE,
        )
        assert metrics["basic"]["speech_detection_method"] == "webrtc_vad"
        assert metrics["basic"]["spoken_duration_seconds"] > 0
        assert metrics["pauses"]["pause_count"] > 0
        assert metrics["pauses"]["longest_pause_seconds"] > 0

    def test_speech_regions_detect_silence_gaps(self):
        signal = _speech_like_signal(20.0)
        regions = detect_speech_regions(signal, TARGET_SAMPLE_RATE)
        assert len(regions) >= 2
        gaps = [regions[i + 1][0] - regions[i][1] for i in range(len(regions) - 1)]
        assert max(gaps) > 1.0

    def test_silence_is_not_classified_as_speech(self):
        silence = np.zeros(TARGET_SAMPLE_RATE * 2, dtype=np.float32)
        assert detect_speech_regions(silence, TARGET_SAMPLE_RATE) == []

    def test_vad_rejects_unsupported_sample_rates_and_frames(self):
        signal = np.zeros(TARGET_SAMPLE_RATE, dtype=np.float32)
        with pytest.raises(ValueError, match="sample rate"):
            detect_speech_regions(signal, 44_100)
        with pytest.raises(ValueError, match="frame_ms"):
            detect_speech_regions(signal, TARGET_SAMPLE_RATE, frame_ms=25)

    def test_wpm_uses_spoken_duration(self):
        signal = _speech_like_signal(60.0)
        metrics = build_speech_metrics(
            text="",
            segments=[{"id": 0, "start": 0.0, "end": 60.0, "text": "one two three four five"}],
            duration_seconds=60.0,
            samples=signal,
            sample_rate=TARGET_SAMPLE_RATE,
        )
        assert metrics["basic"]["words_per_minute"] > 0
        assert metrics["basic"]["speech_detection_method"] == "webrtc_vad"

    def test_pacing_windows_use_detected_speech_time(self):
        tokens = _segments_to_tokens(
            [{"start": 0.0, "end": 3.0, "text": "one two three four five six"}]
        )
        events = find_pacing_events(
            tokens,
            duration_seconds=30.0,
            speech_regions=[(0.0, 3.0)],
        )
        assert events == []

        slower_tokens = _segments_to_tokens(
            [{"start": 0.0, "end": 6.0, "text": "one two three four five six"}]
        )
        slower_events = find_pacing_events(
            slower_tokens,
            duration_seconds=30.0,
            speech_regions=[(0.0, 6.0)],
        )
        assert len(slower_events) == 1
        assert slower_events[0]["words_per_minute"] == 60.0
        assert slower_events[0]["speech_duration_seconds"] == 6.0

    def test_english_fillers_detected(self):
        metrics = build_speech_metrics(
            text="", segments=[ARABIC_SWITCH_SEGMENTS[0]], duration_seconds=7.0
        )
        found = {e["text"] for e in metrics["fillers"]["events"]}
        assert "um" in found
        assert metrics["fillers"]["filler_count"] >= 3

    def test_ambiguous_fillers_need_a_hesitation_position(self):
        # Mid-sentence "so" with no clause break is ordinary connective grammar.
        running = build_speech_metrics(
            text="",
            segments=[
                {
                    "id": 0,
                    "start": 0.0,
                    "end": 5.0,
                    "text": "the rollout went live and so we moved on to pricing",
                }
            ],
            duration_seconds=5.0,
        )
        assert running["fillers"]["filler_count"] == 0

        # "so," at a clause break is a hesitation marker.
        hesitating = build_speech_metrics(
            text="",
            segments=[
                {"id": 0, "start": 0.0, "end": 5.0, "text": "we shipped it, so, it worked"}
            ],
            duration_seconds=5.0,
        )
        assert hesitating["fillers"]["filler_count"] >= 1

        # A discourse marker opening the utterance is also counted.
        opener = build_speech_metrics(
            text="",
            segments=[{"id": 0, "start": 0.0, "end": 5.0, "text": "so we shipped the model"}],
            duration_seconds=5.0,
        )
        assert opener["fillers"]["filler_count"] >= 1

    def test_arabic_fillers_detected(self):
        segments = [
            {"id": 0, "start": 0.0, "end": 6.0, "text": "يعني ده كان حل ممتاز فعلا"},
            {"id": 1, "start": 6.0, "end": 10.0, "text": "اه طيب يعني كملنا"},
        ]
        metrics = build_speech_metrics(text="", segments=segments, duration_seconds=10.0)
        found = {normalize_token(e["text"]) for e in metrics["fillers"]["events"]}
        assert "يعني" in found
        assert any(event["language"] == "ar" for event in metrics["fillers"]["events"])

    def test_filler_dictionary_is_configurable(self, monkeypatch):
        monkeypatch.setenv(
            "COMMIO_FILLER_WORDS",
            json.dumps({"high_confidence": ["uh"], "ambiguous": [], "stoplist": ["the"]}),
        )
        dictionary = FillerDictionary.load()
        assert dictionary.source == "environment"
        assert dictionary.high_confidence == ("uh",)

        metrics = build_speech_metrics(
            text="",
            segments=[{"id": 0, "start": 0.0, "end": 4.0, "text": "uh the the thing"}],
            duration_seconds=4.0,
            dictionary=dictionary,
        )
        assert metrics["fillers"]["breakdown"].get("uh") == 1

    def test_invalid_filler_config_falls_back(self, monkeypatch):
        monkeypatch.setenv("COMMIO_FILLER_WORDS", "{not json")
        assert FillerDictionary.load().source == "builtin"

    def test_repetition_detected(self):
        metrics = build_speech_metrics(
            text="", segments=[ARABIC_SWITCH_SEGMENTS[0]], duration_seconds=7.0
        )
        phrases = [e["value"] for e in metrics["repetitions"]["events"]]
        assert "I think" in phrases
        assert metrics["repetitions"]["repetition_count"] >= 1

    def test_stopword_stutter_is_not_a_repetition(self):
        metrics = build_speech_metrics(
            text="",
            segments=[{"id": 0, "start": 0.0, "end": 4.0, "text": "the the the report"}],
            duration_seconds=4.0,
        )
        assert metrics["repetitions"]["repetition_count"] == 0

    def test_language_usage_is_labelled_estimated(self):
        metrics = build_speech_metrics(
            text="", segments=ARABIC_SWITCH_SEGMENTS, duration_seconds=16.0
        )
        usage = metrics["language_usage"]
        assert usage["estimated"] is True
        assert usage["method"] == "unicode_script_heuristic"
        assert 0.0 < usage["arabic_ratio"] < 1.0
        assert 0.0 < usage["english_ratio"] < 1.0

    def test_code_switch_events_detected(self):
        metrics = build_speech_metrics(
            text="", segments=ARABIC_SWITCH_SEGMENTS, duration_seconds=16.0
        )
        switches = metrics["code_switch_events"]
        assert switches, "the Arabic/English boundary must produce a switch event"
        assert switches[0]["from"] in {"ar", "en"}
        assert switches[0]["to"] in {"ar", "en"}
        assert switches[0]["from"] != switches[0]["to"]

    def test_code_switch_ignores_isolated_tokens(self):
        usage = estimate_language_usage([])
        assert usage["arabic_ratio"] == 0.0

    def test_pacing_windows_detected(self):
        metrics = build_speech_metrics(
            text="", segments=ARABIC_SWITCH_SEGMENTS, duration_seconds=16.0
        )
        assert isinstance(metrics["pacing_windows"], list)

    def test_timeline_events_are_seekable(self):
        metrics = build_speech_metrics(
            text="", segments=ARABIC_SWITCH_SEGMENTS, duration_seconds=16.0
        )
        timeline = build_speech_timeline(metrics)
        assert timeline["event_count"] == len(timeline["events"])
        assert timeline["event_count"] > 0
        for event in timeline["events"]:
            assert event["timestamp"] >= 0
            assert event["type"] in {"filler", "pause", "repetition", "code_switch", "pacing"}
        timestamps = [e["timestamp"] for e in timeline["events"]]
        assert timestamps == sorted(timestamps)

    def test_findings_follow_observation_evidence_impact_recommendation(self):
        metrics = build_speech_metrics(
            text="", segments=ARABIC_SWITCH_SEGMENTS, duration_seconds=16.0
        )
        findings = build_speech_findings(metrics)
        assert findings
        for finding in findings:
            assert set(finding) == {"observation", "evidence", "impact", "recommendation"}
            assert isinstance(finding["evidence"], dict) and finding["evidence"]

    def test_findings_avoid_psychological_claims(self):
        metrics = build_speech_metrics(
            text="", segments=ARABIC_SWITCH_SEGMENTS, duration_seconds=16.0
        )
        banned = ("nervous", "confidence", "insecure", "anxious", "nervousness")
        blob = json.dumps(build_speech_findings(metrics)).casefold()
        for phrase in banned:
            assert phrase not in blob, f"unsupported psychological claim: {phrase}"

    def test_empty_transcript_does_not_crash_metrics(self):
        metrics = build_speech_metrics(text="", segments=[], duration_seconds=0.0)
        assert metrics["basic"]["word_count"] == 0
        assert metrics["fillers"]["filler_count"] == 0
        assert build_speech_timeline(metrics)["event_count"] == 0


# ─── Session orchestration ────────────────────────────────────────────────


class TestSessionOrchestration:
    def test_missing_candidate_audio_reports_a_typed_error(self, monkeypatch, tmp_path):
        monkeypatch.setenv("COMMIO_PROJECT_ROOT", str(tmp_path))
        from agents.speech_processor import analyze_candidate_audio

        with pytest.raises(SpeechError) as excinfo:
            analyze_candidate_audio("session-missing")
        assert excinfo.value.code == "CANDIDATE_AUDIO_NOT_FOUND"

    def test_invalid_session_id_is_rejected(self):
        from agents.interview_agent import run_unified_analysis

        with pytest.raises(ValueError):
            run_unified_analysis("../../etc/passwd")

    def test_visual_analysis_reports_absence_without_failing(self, monkeypatch, tmp_path):
        monkeypatch.setenv("COMMIO_PROJECT_ROOT", str(tmp_path))
        from agents.interview_agent import load_visual_analysis

        visual = load_visual_analysis("session-x")
        assert visual["available"] is False

    def test_visual_analysis_summarises_existing_tips_metrics(self, monkeypatch, tmp_path):
        monkeypatch.setenv("COMMIO_PROJECT_ROOT", str(tmp_path))
        from utils.paths import session_tips_output_dir

        output_dir = session_tips_output_dir("session-v")
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "candidate_behavior_metrics.json").write_text(
            json.dumps(
                {
                    "dataset_id": "1",
                    "segments": [
                        {
                            "segment_id": "SEG1",
                            "start_time": 0.0,
                            "end_time": 2.0,
                            "audio_metrics": {"pitch_mean": 200.0, "speech_rate": 4.2},
                            "video_metrics": {"face_presence_ratio": 1.0, "gaze_stability": 0.1},
                        },
                        {
                            "segment_id": "SEG2",
                            "start_time": 2.0,
                            "end_time": 4.0,
                            "audio_metrics": {"pitch_mean": 300.0, "speech_rate": 5.2},
                            "video_metrics": {"face_presence_ratio": 0.9, "gaze_stability": 0.3},
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )

        from agents.interview_agent import load_visual_analysis

        visual = load_visual_analysis("session-v")
        assert visual["available"] is True
        assert visual["segment_count"] == 2
        assert visual["audio_metrics"]["mean_pitch"] == 250.0
        assert visual["video_metrics"]["mean_face_presence_ratio"] == 0.95

    def test_content_analysis_reads_tips_outputs(self, monkeypatch, tmp_path):
        monkeypatch.setenv("COMMIO_PROJECT_ROOT", str(tmp_path))
        from utils.paths import session_tips_output_dir

        output_dir = session_tips_output_dir("session-c")
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "qa_pairs.json").write_text(
            json.dumps(
                {
                    "dataset_id": "1",
                    "qa_pairs": [
                        {
                            "question_id": "Q1",
                            "question_text": "Walk me through a system you built.",
                            "question_start_time": 0.0,
                            "question_end_time": 3.0,
                            "answer": {
                                "start_time": 4.0,
                                "end_time": 20.0,
                                "text": "I built a recommendation system end to end.",
                            },
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        (output_dir / "relevance_scores.json").write_text(
            json.dumps(
                {
                    "qa_id": "Q1",
                    "relevance_score": 0.82,
                    "matched_keywords": ["python"],
                    "justification": "Covers the required stack.",
                }
            )
            + "\n",
            encoding="utf-8",
        )

        from agents.interview_agent import load_content_analysis

        content = load_content_analysis("session-c")
        assert content["available"] is True
        assert content["question_count"] == 1
        assert content["mean_relevance_score"] == 0.82
        assert content["questions"][0]["matched_keywords"] == ["python"]

    def test_unified_analysis_preserves_existing_tips_outputs(self, monkeypatch, tmp_path):
        monkeypatch.setenv("COMMIO_PROJECT_ROOT", str(tmp_path))
        from utils.paths import session_tips_output_dir, unified_analysis_path

        output_dir = session_tips_output_dir("session-keep")
        output_dir.mkdir(parents=True, exist_ok=True)

        protected_names = (
            "candidate_behavior_metrics.json",
            "candidate_score_timeline.json",
            "qa_pairs.json",
            "relevance_scores.json",
        )
        protected: dict[str, str] = {}
        for name in protected_names:
            target = output_dir / name
            target.write_text(json.dumps({"seed": name}), encoding="utf-8")
            protected[name] = target.read_text(encoding="utf-8")

        from agents.interview_agent import run_unified_analysis

        analysis = run_unified_analysis("session-keep", include_speech=False)

        assert unified_analysis_path("session-keep").exists()
        for name, content in protected.items():
            assert (output_dir / name).read_text(encoding="utf-8") == content
        assert analysis["speech"]["available"] is False

    def test_list_sessions_reports_cache_contents(self, monkeypatch, tmp_path):
        monkeypatch.setenv("COMMIO_PROJECT_ROOT", str(tmp_path))
        from utils.paths import sessions_dir

        session = sessions_dir() / "session-listing"
        session.mkdir(parents=True, exist_ok=True)
        (session / "state.json").write_text(
            json.dumps({"sessionId": "session-listing", "status": "completed"}),
            encoding="utf-8",
        )

        from agents.interview_agent import list_sessions

        entries = list_sessions()
        assert entries[0]["session_id"] == "session-listing"
        assert entries[0]["status"] == "completed"
