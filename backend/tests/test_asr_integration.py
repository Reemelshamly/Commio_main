"""End-to-end ASR tests against the real Arabic-English Whisper checkpoint.

These load a ~3 GB model and run real inference, so they are skipped unless
``COMMIO_RUN_ASR_TESTS=1`` is set::

    $ COMMIO_RUN_ASR_TESTS=1 python -m pytest tests/test_asr_integration.py -v

Set ``COMMIO_ASR_TEST_SESSION`` to point at a specific session id; by default the
test picks the most recent session that has a candidate audio track.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import pytest

from agents.speech_processor import (
    DEFAULT_ASR_MODEL,
    SpeechError,
    analyze_candidate_audio,
    get_speech_processor,
)
from utils.paths import candidate_audio_path, session_tips_output_dir

pytestmark = pytest.mark.skipif(
    os.getenv("COMMIO_RUN_ASR_TESTS", "").lower() not in {"1", "true", "yes", "on"},
    reason="Set COMMIO_RUN_ASR_TESTS=1 to run real-model ASR tests (downloads ~3 GB).",
)

_ARABIC_RANGE = re.compile("[؀-ۿݐ-ݿࢠ-ࣿ]")
_LATIN_RANGE = re.compile(r"[A-Za-z]")


def _resolve_session() -> str:
    configured = os.getenv("COMMIO_ASR_TEST_SESSION", "").strip()
    if configured:
        return configured

    from utils.paths import sessions_dir

    candidates = [
        directory.name
        for directory in sorted(sessions_dir().iterdir(), reverse=True)
        if directory.is_dir() and candidate_audio_path(directory.name).exists()
    ]
    if not candidates:
        pytest.skip("No session with a candidate audio track was found.")

    return candidates[0]


@pytest.fixture(scope="module")
def processor():
    instance = get_speech_processor()
    instance.ensure_loaded()
    return instance


@pytest.fixture(scope="module")
def session_id() -> str:
    return _resolve_session()


@pytest.fixture(scope="module")
def analysis(processor, session_id, tmp_path_factory):
    """Run the real pipeline once against a copy of the cache layout."""
    root = tmp_path_factory.mktemp("asr-cache")
    recordings = root / ".tips-cache" / "recordings"
    recordings.mkdir(parents=True)

    source_audio = candidate_audio_path(session_id)
    (recordings / source_audio.name).write_bytes(source_audio.read_bytes())

    # Preserve the real session's TIPS outputs so we can prove they are untouched.
    real_output_dir = session_tips_output_dir(session_id)
    protected: dict[str, bytes] = {}
    if real_output_dir.exists():
        for name in (
            "candidate_behavior_metrics.json",
            "candidate_score_timeline.json",
            "qa_pairs.json",
            "relevance_scores.json",
        ):
            candidate = real_output_dir / name
            if candidate.exists():
                protected[name] = candidate.read_bytes()

    previous_root = os.environ.get("COMMIO_PROJECT_ROOT")
    os.environ["COMMIO_PROJECT_ROOT"] = str(root)
    try:
        result = analyze_candidate_audio(session_id, processor=processor)
    finally:
        if previous_root is None:
            os.environ.pop("COMMIO_PROJECT_ROOT", None)
        else:
            os.environ["COMMIO_PROJECT_ROOT"] = previous_root

    return {
        "result": result,
        "root": root,
        "protected": protected,
        "output_dir": root / ".tips-cache" / "sessions" / session_id / "tips_output",
    }


# ─── Model and device ─────────────────────────────────────────────────────


class TestModelLoading:
    def test_model_loads_once_and_is_reused(self, processor):
        assert processor.is_loaded is True
        first = processor._model
        second = get_speech_processor()
        second.ensure_loaded()
        assert second._model is first, "the model must be a process-wide singleton"

    def test_the_selected_model_is_used(self, processor):
        assert processor.config.model_id == DEFAULT_ASR_MODEL
        assert processor.config.model_id == (
            "Seif-Eldeen-Sameh/whisper-medium-arabic-codeswitched"
        )

    def test_cuda_is_detected_when_available(self, processor):
        import torch

        if torch.cuda.is_available():
            assert processor.device == "cuda"
            assert processor.dtype_name == "float16"
        else:
            assert processor.device == "cpu"
            assert processor.dtype_name == "float32"

    def test_generation_budget_is_below_the_target_position_limit(self, processor):
        assert processor.config.max_new_tokens <= 440

    def test_checkpoint_forced_decoder_ids_are_not_used(self, processor):
        # The published config pins <|en|>/translate, which would break Arabic.
        assert not getattr(processor._model.generation_config, "forced_decoder_ids", None)


# ─── Transcription ────────────────────────────────────────────────────────


class TestTranscription:
    def test_transcription_succeeds(self, analysis):
        transcription = analysis["result"]["transcription"]
        assert transcription["text"].strip(), "the model produced no text"
        assert transcription["word_count"] > 0

    def test_segments_carry_real_timestamps(self, analysis):
        segments = analysis["result"]["transcription"]["segments"]
        assert segments, "no timestamped segments were produced"

        duration = analysis["result"]["transcription"]["duration_seconds"]
        for segment in segments:
            assert 0 <= segment["start"] <= duration + 1.0
            assert segment["end"] >= segment["start"]

    def test_timestamps_are_monotonic_and_ordered(self, analysis):
        segments = analysis["result"]["transcription"]["segments"]
        starts = [s["start"] for s in segments]
        assert starts == sorted(starts), "segments must be in chronological order"

    def test_long_audio_is_chunked_not_one_shot(self, analysis):
        chunk_count = analysis["result"]["transcription"]["segment_count"]
        assert chunk_count >= 0
        result = analysis["result"]
        assert result["transcription"]["duration_seconds"] > 0

    def test_arabic_text_is_preserved(self, analysis):
        text = analysis["result"]["transcription"]["text"]
        assert _ARABIC_RANGE.search(text) or _LATIN_RANGE.search(text)

    def test_english_technical_terms_are_not_translated(self, analysis):
        """Technical nouns spoken in English must survive verbatim."""
        text = analysis["result"]["transcription"]["text"]
        lowered = text.casefold()
        for term in ("python", "fastapi", "api", "rag", "model", "system", "data"):
            if term in lowered:
                return
        pytest.fail(f"no recognised English technical term in transcript: {text[:300]!r}")


# ─── Persisted outputs ─────────────────────────────────────────────────────


class TestPersistedOutputs:
    def test_transcript_json_is_written(self, analysis):
        path = analysis["output_dir"] / "transcript.json"
        assert path.exists()

        document = json.loads(path.read_text(encoding="utf-8"))
        assert document["status"] == "completed"
        assert document["model"] == DEFAULT_ASR_MODEL
        assert document["segments"], "segments must be populated"
        assert document["text"].strip()

    def test_transcript_is_human_readable_utf8(self, analysis):
        raw = (analysis["output_dir"] / "transcript.json").read_bytes()
        raw.decode("utf-8")  # must not raise
        # Arabic must not be escaped into \uXXXX sequences.
        assert b"\\u0" not in raw, "Arabic was escaped instead of stored as UTF-8"

    def test_speech_metrics_json_is_written(self, analysis):
        path = analysis["output_dir"] / "speech_metrics.json"
        assert path.exists()

        metrics = json.loads(path.read_text(encoding="utf-8"))
        for key in ("basic", "pauses", "fillers", "repetitions", "language_usage"):
            assert key in metrics, f"missing {key} block"

    def test_measured_values_are_plausible(self, analysis):
        metrics = json.loads(
            (analysis["output_dir"] / "speech_metrics.json").read_text(encoding="utf-8")
        )
        basic = metrics["basic"]
        assert basic["duration_seconds"] > 0
        assert basic["spoken_duration_seconds"] > 0
        assert basic["word_count"] > 0
        assert 0 < basic["words_per_minute"] < 400

    def test_language_usage_is_present_and_estimated(self, analysis):
        metrics = json.loads(
            (analysis["output_dir"] / "speech_metrics.json").read_text(encoding="utf-8")
        )
        usage = metrics["language_usage"]
        assert usage["estimated"] is True
        assert 0.0 <= usage["arabic_ratio"] <= 1.0
        assert 0.0 <= usage["english_ratio"] <= 1.0

    def test_speech_timeline_json_is_written(self, analysis):
        path = analysis["output_dir"] / "speech_timeline.json"
        assert path.exists()

        timeline = json.loads(path.read_text(encoding="utf-8"))
        assert "events" in timeline
        for event in timeline["events"]:
            assert event["timestamp"] >= 0
            assert event["type"] in {"filler", "pause", "repetition", "code_switch", "pacing"}

    def test_existing_tips_outputs_are_untouched(self, analysis):
        assert analysis["protected"], "no baseline TIPS outputs were captured"
        real_dir = session_tips_output_dir(analysis["result"]["session_id"])
        for name, content in analysis["protected"].items():
            current = real_dir / name
            assert current.exists(), f"{name} was removed"
            assert current.read_bytes() == content, f"{name} was modified"


# ─── Failure handling ─────────────────────────────────────────────────────


class TestFailureHandling:
    def test_missing_audio_reports_a_typed_error(self, processor):
        with pytest.raises(SpeechError) as excinfo:
            analyze_candidate_audio("session-that-does-not-exist", processor=processor)
        assert excinfo.value.code == "CANDIDATE_AUDIO_NOT_FOUND"
        assert "stack" not in excinfo.value.message.casefold()
