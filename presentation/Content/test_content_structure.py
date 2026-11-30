"""Offline unit tests for deterministic extraction, validation, and score calculation.

Run: py -3.10 -m unittest -v test_content_structure.py
These tests do not call Gemini.
"""

import os
import sys
import tempfile
import types
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from groq import APIStatusError
from pypdf import PdfReader
from content_structure_analyzer import normalize_transcript, build_evidence
from content_pdf_report import build_pdf_report
from content_cache import cache_fingerprint, store_recent
from content_validator import validate_evaluation
from content_report import build_report
from content_rubric import CRITERIA
from content_evaluator import (
    DEFAULT_GROQ_MODEL,
    GROQ_FALLBACK_MODELS,
    MAX_COMPLETION_TOKENS,
    build_prompt,
    evaluate_content,
)
import media_ingestion
from media_ingestion import (
    DEFAULT_GEMINI_TRANSCRIPTION_MODEL,
    extract_pdf_slides,
    transcribe_video,
    _extract_audio_chunks,
)


class ContentStructureTests(unittest.TestCase):
    def setUp(self):
        self.segments = normalize_transcript({
            "segments": [
                {"start": 0, "end": 3, "text": "Today I will explain air pollution."},
                {"start": 3, "end": 7, "text": "The first cause is vehicle emissions."},
                {"start": 7, "end": 10, "text": "To conclude, we can reduce emissions."},
            ]
        })
        self.context = {
            "topic": "Air pollution",
            "objectives": ["Explain one cause", "Suggest one solution"],
            "slides": ["Introduction", "Causes", "Solutions"],
        }

    def _valid_evaluation(self):
        criteria = []
        for c in CRITERIA:
            evidence = [{"segment_id": "seg_0001", "quote": "Today I will explain air pollution.",
                         "interpretation": "Opening statement"}]
            criteria.append({
                "criterion_id": c["id"],
                "assessable": True,
                "score_1_to_5": 4,
                "rationale": "Illustrative test rationale",
                "evidence": evidence,
                "improvement": "",
            })
        return {
            "criteria": criteria,
            "expected_topics": [{
                "topic_id": "topic_001",
                "name": "Air pollution causes",
                "importance": "high",
                "subtopics": ["Vehicle emissions"],
                "key_concepts": ["Causes"],
                "important_points": ["Transportation is a source"],
                "pdf_evidence": [{
                    "page": 2,
                    "quote": "Causes",
                }],
            }],
            "topic_coverage": [{
                "topic_id": "topic_001",
                "status": "partially_covered",
                "rationale": "One cause is explained, but the topic is not developed.",
                "evidence": [{
                    "segment_id": "seg_0002",
                    "quote": "The first cause is vehicle emissions.",
                    "interpretation": "Names one expected cause.",
                }],
            }],
            "strengths": [{
                "title": "Clear opening",
                "description": "The topic is stated at the beginning.",
                "evidence_segment_ids": ["seg_0001"],
            }],
            "areas_to_improve": [],
            "overall_summary": "Test summary",
            "limitations": [],
        }

    def test_normalize_transcript_assigns_ids(self):
        self.assertEqual(self.segments[0]["id"], "seg_0001")
        self.assertEqual(self.segments[2]["end"], 10.0)

    def test_normalize_transcript_parses_clock_timestamps(self):
        segments = normalize_transcript({
            "segments": [
                {"start": "01:23.5", "end": "01:28.5", "text": "Clock time."},
                {"start": "00:01:02.5", "end": "00:01:04", "text": "Long clock time."},
                {"start": "01:78", "end": "01:79", "text": "Invalid clock time."},
            ]
        })

        self.assertEqual(segments[0]["start"], 83.5)
        self.assertEqual(segments[0]["end"], 88.5)
        self.assertEqual(segments[1]["start"], 62.5)
        self.assertEqual(segments[1]["end"], 64.0)
        self.assertIsNone(segments[2]["start"])
        self.assertIsNone(segments[2]["end"])

    def test_evidence_metrics(self):
        evidence = build_evidence(self.segments, self.context)
        self.assertEqual(evidence["deterministic_metrics"]["segment_count"], 3)
        self.assertGreater(evidence["deterministic_metrics"]["word_count"], 0)

    def test_score_normalization(self):
        evidence = build_evidence(self.segments, self.context)
        validated = validate_evaluation(self._valid_evaluation(), self.segments, evidence["context"])
        report = build_report(evidence, validated)
        self.assertEqual(report["score"], 75)
        self.assertEqual(report["criteria_coverage_percent"], 100)

    def test_omitted_criteria_are_unassessable_not_a_fatal_error(self):
        omitted_ids = {
            "conclusion_and_takeaways",
            "examples",
        }
        raw = self._valid_evaluation()
        raw["criteria"] = [
            item for item in raw["criteria"]
            if item["criterion_id"] not in omitted_ids
        ]
        evidence = build_evidence(self.segments, self.context)

        validated = validate_evaluation(raw, self.segments, evidence["context"])
        report = build_report(evidence, validated)

        self.assertEqual(len(validated["criteria"]), len(CRITERIA))
        for criterion_id in omitted_ids:
            criterion = next(
                item for item in validated["criteria"]
                if item["criterion_id"] == criterion_id
            )
            self.assertFalse(criterion["assessable"])
            self.assertIsNone(criterion["score_1_to_5"])
        self.assertEqual(report["criteria_coverage_percent"], 75)
        self.assertTrue(any(
            "evaluator omitted these criteria" in limitation
            for limitation in report["limitations"]
        ))

    def test_missing_objectives_makes_alignment_unassessable(self):
        context = {"topic": "Air pollution"}
        evidence = build_evidence(self.segments, context)
        validated = validate_evaluation(self._valid_evaluation(), self.segments, evidence["context"])
        item = next(c for c in validated["criteria"] if c["criterion_id"] == "objective_alignment")
        self.assertFalse(item["assessable"])
        self.assertIsNone(item["score_1_to_5"])

    def test_invented_evidence_is_discarded(self):
        raw = self._valid_evaluation()
        organization = next(
            item for item in raw["criteria"]
            if item["criterion_id"] == "organization"
        )
        organization["evidence"] = [{
            "segment_id": "seg_9999",
            "quote": "This quote does not exist",
            "interpretation": "Invented",
        }]
        evidence = build_evidence(self.segments, self.context)
        validated = validate_evaluation(raw, self.segments, evidence["context"])
        item = next(c for c in validated["criteria"] if c["criterion_id"] == "organization")
        self.assertFalse(item["assessable"])
        self.assertIsNone(item["score_1_to_5"])

    def test_findings_accept_normalized_string_and_numeric_segment_ids(self):
        raw = self._valid_evaluation()
        raw["strengths"][0]["evidence_segment_ids"] = "seg_1"
        raw["areas_to_improve"] = [{
            "title": "Explain more",
            "description": "More explanation would help.",
            "recommendation": "Add details.",
            "evidence_segment_ids": 1,
        }]

        validated = validate_evaluation(raw, self.segments, self.context)

        self.assertEqual(len(validated["strengths"]), 1)
        self.assertEqual(len(validated["areas_to_improve"]), 1)
        self.assertEqual(
            validated["strengths"][0]["evidence"][0]["segment_id"],
            "seg_0001",
        )
        self.assertEqual(
            validated["strengths"][0]["evidence"][0]["quote"],
            "Today I will explain air pollution.",
        )
        self.assertEqual(
            validated["strengths"][0]["evidence"][0]["start"],
            0.0,
        )
        self.assertFalse(any(
            "finding(s) were omitted" in limitation
            for limitation in validated["limitations"]
        ))

    def test_empty_findings_report_why_items_were_not_shown(self):
        raw = self._valid_evaluation()
        raw["strengths"][0]["evidence_segment_ids"] = ["seg_9999"]
        raw["areas_to_improve"] = []

        validated = validate_evaluation(raw, self.segments, self.context)
        report = build_report(
            build_evidence(self.segments, self.context),
            validated,
        )

        self.assertEqual(
            report["finding_diagnostics"]["strengths"]["omitted_no_evidence"],
            1,
        )
        self.assertEqual(
            report["finding_diagnostics"]["areas_to_improve"]["returned"],
            0,
        )
        self.assertTrue(any(
            "no evidence segment ID matched the transcript" in limitation
            for limitation in report["limitations"]
        ))
        self.assertTrue(any(
            "returned no area to improve findings" in limitation
            for limitation in report["limitations"]
        ))

    def test_pdf_topics_are_validated_and_weighted_separately(self):
        raw = self._valid_evaluation()
        evidence = build_evidence(self.segments, self.context)

        validated = validate_evaluation(raw, self.segments, evidence["context"])
        report = build_report(evidence, validated)

        self.assertEqual(len(report["expected_topics"]), 1)
        self.assertEqual(
            report["topic_coverage"][0]["status"],
            "partially_covered",
        )
        self.assertEqual(
            report["topic_coverage"][0]["evidence"][0]["quote"],
            "The first cause is vehicle emissions.",
        )
        self.assertEqual(
            report["topic_coverage"][0]["evidence"][0]["start"],
            3.0,
        )
        self.assertEqual(report["topic_coverage_score"], 50)
        self.assertEqual(report["score"], 75)

    def test_unverified_pdf_topic_and_transcript_quotes_are_unassessed(self):
        raw = self._valid_evaluation()
        raw["expected_topics"][0]["pdf_evidence"][0]["quote"] = "Not in the PDF"
        evidence = build_evidence(self.segments, self.context)

        validated = validate_evaluation(raw, self.segments, evidence["context"])

        self.assertEqual(validated["expected_topics"], [])
        self.assertEqual(validated["topic_coverage"], [])
        self.assertTrue(any(
            "did not match the uploaded slides" in limitation
            for limitation in validated["limitations"]
        ))

        raw = self._valid_evaluation()
        raw["topic_coverage"][0]["evidence"][0]["quote"] = "Not spoken"
        validated = validate_evaluation(raw, self.segments, evidence["context"])
        self.assertEqual(
            validated["topic_coverage"][0]["status"],
            "unassessed",
        )

        raw = self._valid_evaluation()
        raw["strengths"][0]["evidence"] = [{
            "segment_id": "seg_0001",
            "quote": "Not spoken",
        }]
        validated = validate_evaluation(raw, self.segments, evidence["context"])
        self.assertEqual(validated["strengths"], [])
        self.assertEqual(
            validated["finding_diagnostics"]["strengths"][
                "omitted_quote_mismatch"
            ],
            1,
        )

    def test_evidence_matching_tolerates_id_and_punctuation_variants(self):
        raw = self._valid_evaluation()
        organization = next(
            item for item in raw["criteria"]
            if item["criterion_id"] == "organization"
        )
        organization["evidence"][0].update({
            "segment_id": "seg_1",
            "quote": "TODAY, I will explain air pollution!",
        })
        raw["strengths"][0]["evidence_segment_ids"] = "SEG1"
        raw["areas_to_improve"] = [{
            "title": "More detail",
            "description": "Explain the solution more fully.",
            "recommendation": "Add one supporting detail.",
            "evidence_segment_ids": 1,
        }]

        validated = validate_evaluation(raw, self.segments, self.context)
        criterion = next(
            item for item in validated["criteria"]
            if item["criterion_id"] == "organization"
        )

        self.assertTrue(criterion["assessable"])
        self.assertEqual(
            criterion["evidence"][0]["segment_id"],
            "seg_0001",
        )
        self.assertEqual(len(validated["strengths"]), 1)
        self.assertEqual(
            validated["strengths"][0]["evidence"][0]["segment_id"],
            "seg_0001",
        )
        self.assertEqual(len(validated["areas_to_improve"]), 1)

    def test_unassessable_criteria_are_not_given_zero(self):
        context = {}
        evidence = build_evidence(self.segments, context)
        validated = validate_evaluation(self._valid_evaluation(), self.segments, evidence["context"])
        report = build_report(evidence, validated)
        self.assertIsNotNone(report["score"])
        self.assertLess(report["criteria_coverage_percent"], 100)

    def test_evaluator_uses_groq_model_and_backend_api_key(self):
        client = MagicMock()
        client.chat.completions.create.return_value = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=(
                        '{"criteria":[],"strengths":[{"title":"Clear opening",'
                        '"description":"The topic is introduced directly.",'
                        '"evidence_segment_ids":["seg_0001"]}],'
                        '"areas_to_improve":[]}'
                    ))
                )
            ]
        )

        evidence = {
            "transcript_segments": [],
            "context": {},
            "deterministic_metrics": {},
        }
        with patch("content_evaluator.Groq", return_value=client) as groq_client:
            with patch.dict(os.environ, {
                "GROQ_API_KEY": "backend-key",
                "GROQ_MODEL": "",
            }):
                result = evaluate_content(evidence)

        self.assertEqual(result["criteria"], [])
        self.assertEqual(len(result["strengths"]), 1)
        self.assertEqual(result["_commio_metadata"], {
            "provider": "Groq",
            "model": DEFAULT_GROQ_MODEL,
            "temperature": 0.0,
            "seed": 42,
        })
        groq_client.assert_called_once_with(
            api_key="backend-key",
            max_retries=2,
            timeout=120.0,
        )
        client.chat.completions.create.assert_called_once()
        call_kwargs = client.chat.completions.create.call_args.kwargs
        self.assertEqual(call_kwargs["model"], DEFAULT_GROQ_MODEL)
        self.assertEqual(call_kwargs["temperature"], 0.0)
        self.assertEqual(call_kwargs["seed"], 42)
        self.assertEqual(
            call_kwargs["max_completion_tokens"],
            MAX_COMPLETION_TOKENS,
        )
        self.assertEqual(call_kwargs["reasoning_effort"], "low")
        self.assertNotIn("response_format", call_kwargs)

    def test_evaluator_normalizes_optional_finding_shapes(self):
        client = MagicMock()
        client.chat.completions.create.return_value = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=(
                        '{"criteria":[{"criterion_id":"organization"}],'
                        '"strengths":{"title":"Clear focus",'
                        '"description":"The topic is stated.",'
                        '"evidence_segment_ids":["seg_0001"]},'
                        '"areas_to_improve":null}'
                    ))
                )
            ]
        )
        evidence = {
            "transcript_segments": [],
            "context": {},
            "deterministic_metrics": {},
        }

        with patch("content_evaluator.Groq", return_value=client), patch.dict(
            os.environ,
            {"GROQ_API_KEY": "backend-key", "GROQ_MODEL": ""},
        ):
            result = evaluate_content(evidence)

        validated = validate_evaluation(result, [], {})
        self.assertEqual(len(result["strengths"]), 1)
        self.assertTrue(any(
            "areas_to_improve" in limitation
            and "omitted" in limitation
            for limitation in validated["limitations"]
        ))
        self.assertTrue(any(
            "one object" in limitation
            for limitation in validated["limitations"]
        ))

    def test_evaluator_retries_a_response_with_no_findings(self):
        def response(text):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content=text)
                    )
                ]
            )

        client = MagicMock()
        client.chat.completions.create.side_effect = [
            response('{"criteria":[],"strengths":[],"areas_to_improve":[]}'),
            response(
                '{"criteria":[],"strengths":[{"title":"Clear topic",'
                '"description":"The topic is stated.",'
                '"evidence_segment_ids":["seg_0001"]}],'
                '"areas_to_improve":[]}'
            ),
        ]
        evidence = {
            "transcript_segments": [],
            "context": {},
            "deterministic_metrics": {},
        }

        with patch("content_evaluator.Groq", return_value=client), patch.dict(
            os.environ,
            {"GROQ_API_KEY": "backend-key", "GROQ_MODEL": ""},
        ):
            result = evaluate_content(evidence)

        self.assertEqual(
            result["_commio_metadata"]["model"],
            GROQ_FALLBACK_MODELS[0],
        )
        self.assertEqual(client.chat.completions.create.call_count, 2)

    def test_evaluator_fails_over_on_groq_json_validation_error(self):
        error_response = MagicMock()
        error_response.status_code = 400
        json_error = APIStatusError(
            "Failed to validate JSON.",
            response=error_response,
            body={"error": {"code": "json_validate_failed"}},
        )
        valid_response = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=(
                        '{"criteria":[],"strengths":[{"title":"Clear focus",'
                        '"description":"The topic is stated.",'
                        '"evidence_segment_ids":["seg_0001"]}],'
                        '"areas_to_improve":[]}'
                    ))
                )
            ]
        )
        client = MagicMock()
        client.chat.completions.create.side_effect = [
            json_error,
            valid_response,
        ]
        evidence = {
            "transcript_segments": [],
            "context": {},
            "deterministic_metrics": {},
        }

        with patch("content_evaluator.Groq", return_value=client), patch.dict(
            os.environ,
            {"GROQ_API_KEY": "backend-key", "GROQ_MODEL": ""},
        ):
            result = evaluate_content(evidence)

        self.assertEqual(
            result["_commio_metadata"]["model"],
            GROQ_FALLBACK_MODELS[0],
        )
        self.assertEqual(client.chat.completions.create.call_count, 2)

    def test_evaluator_fails_over_on_truncated_generation(self):
        incomplete_response = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content='{"criteria":['),
                    finish_reason="length",
                )
            ]
        )
        valid_response = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=(
                        '{"criteria":[],"strengths":[{"title":"Clear focus",'
                        '"description":"The topic is stated.",'
                        '"evidence_segment_ids":["seg_0001"]}],'
                        '"areas_to_improve":[]}'
                    )),
                    finish_reason="stop",
                )
            ]
        )
        client = MagicMock()
        client.chat.completions.create.side_effect = [
            incomplete_response,
            valid_response,
        ]
        evidence = {
            "transcript_segments": [],
            "context": {},
            "deterministic_metrics": {},
        }

        with patch("content_evaluator.Groq", return_value=client), patch.dict(
            os.environ,
            {"GROQ_API_KEY": "backend-key", "GROQ_MODEL": ""},
        ):
            result = evaluate_content(evidence)

        self.assertEqual(
            result["_commio_metadata"]["model"],
            GROQ_FALLBACK_MODELS[0],
        )
        self.assertEqual(client.chat.completions.create.call_count, 2)

    def test_session_cache_keys_and_capacity(self):
        self.assertEqual(
            cache_fingerprint({"a": 1, "b": 2}),
            cache_fingerprint({"b": 2, "a": 1}),
        )
        self.assertNotEqual(
            cache_fingerprint({"a": 1}),
            cache_fingerprint({"a": 2}),
        )

        cache = {}
        store_recent(cache, "first", 1, max_entries=3)
        store_recent(cache, "second", 2, max_entries=3)
        store_recent(cache, "third", 3, max_entries=3)
        store_recent(cache, "first", 10, max_entries=3)
        store_recent(cache, "fourth", 4, max_entries=3)
        self.assertEqual(cache, {"third": 3, "first": 10, "fourth": 4})

    def test_pdf_pages_are_separate_supporting_slide_evidence(self):
        page_with_text = MagicMock()
        page_with_text.extract_text.return_value = "Slide 1 content"
        page_without_text = MagicMock()
        page_without_text.extract_text.return_value = ""
        reader = MagicMock()
        reader.is_encrypted = False
        reader.pages = [page_with_text, page_without_text]

        with patch.object(media_ingestion, "PdfReader", return_value=reader):
            slides = extract_pdf_slides(b"test pdf bytes")

        self.assertEqual(slides, ["PDF page 1:\nSlide 1 content"])

    def test_video_audio_is_extracted_as_bounded_mp3_chunks(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            video_path = temp_path / "presentation.mp4"
            video_path.write_bytes(b"video")

            def create_audio_chunk(command, **kwargs):
                self.assertTrue(kwargs["capture_output"])
                self.assertEqual(
                    kwargs["timeout"],
                    media_ingestion.VIDEO_PROCESSING_TIMEOUT_SECONDS,
                )
                output_path = Path(str(command[-1]).replace("%04d", "0000"))
                output_path.write_bytes(b"mp3 audio")
                return SimpleNamespace(returncode=0, stderr="")

            with patch(
                "imageio_ffmpeg.get_ffmpeg_exe",
                return_value="ffmpeg",
            ), patch(
                "media_ingestion.subprocess.run",
                side_effect=create_audio_chunk,
            ) as run_ffmpeg:
                chunks = _extract_audio_chunks(video_path, temp_path)

        self.assertEqual([chunk.name for chunk in chunks], ["audio_0000.mp3"])
        command = run_ffmpeg.call_args.args[0]
        self.assertIn("-vn", command)
        self.assertIn("-segment_time", command)
        self.assertEqual(command[command.index("-segment_time") + 1], "600")

    def test_download_report_is_a_readable_pdf_summary(self):
        report = {
            "generated_at": "2026-11-14T10:00:00+00:00",
            "score": 78,
            "criteria_coverage_percent": 75,
            "assessable_criteria": 6,
            "total_criteria": 8,
            "topic_coverage_score": 72,
            "topics_assessed": 2,
            "total_topics": 2,
            "summary": "The presentation has a clear opening and logical flow.",
            "quality_summary": "The presentation has a clear opening and logical flow.",
            "topic_coverage_summary": "Most high-priority topics were covered.",
            "strengths": [{
                "title": "Clear opening",
                "description": "The topic is introduced directly.",
            }],
            "areas_to_improve": [{
                "title": "Explain the solution",
                "description": "The conclusion names a solution but does not explain it.",
                "recommendation": "Add one sentence describing how the solution works.",
            }],
            "criteria": [{
                "criterion_id": "organization",
                "name": "Organization",
                "assessable": True,
                "score_1_to_5": 4,
                "rationale": "Ideas follow a clear sequence.",
                "evidence": [{
                    "quote": "The ideas follow a clear sequence.",
                }],
                "improvement": "",
            }],
            "topic_coverage": [{
                "name": "Air pollution causes",
                "importance": "high",
                "status": "fully_covered",
                "rationale": "The main cause is explained.",
                "subtopics": ["Vehicle emissions"],
                "key_concepts": ["Causes"],
                "important_points": ["Transportation is a source"],
                "pdf_evidence": [{
                    "page": 2,
                    "quote": "Causes of air pollution",
                }],
                "evidence": [{
                    "segment_id": "seg_0002",
                    "quote": "Vehicle emissions are one cause.",
                    "start": 3.2,
                    "end": 7.0,
                }],
            }],
            "context_used": {
                "presentation_type": "Academic presentation",
            },
            "limitations": ["The report does not verify factual accuracy."],
            "transcription_metadata": {
                "provider": "Groq Whisper",
                "model": "whisper-large-v3",
                "temperature": 0.0,
            },
            "evaluation_metadata": {
                "provider": "Groq",
                "model": DEFAULT_GROQ_MODEL,
                "temperature": 0.0,
                "seed": 42,
            },
        }

        pdf = build_pdf_report(
            report,
            video_name="presentation.mp4",
            slides_name="slides.pdf",
        )

        self.assertTrue(pdf.startswith(b"%PDF-"))
        extracted_text = "\n".join(
            page.extract_text() or ""
            for page in PdfReader(BytesIO(pdf)).pages
        )
        for expected in (
            "78/100",
            "72/100",
            "75%",
            "The presentation has a clear opening",
            "Clear opening",
            "Explain the solution",
            "Add one sentence",
            "Organization",
            "The report does not verify factual accuracy.",
            "presentation.mp4",
            "slides.pdf",
            "Groq Whisper",
            "whisper-large-v3",
            "seed 42",
            "The ideas follow a clear sequence.",
            "PDF topic coverage",
            "Fully covered",
            "Vehicle emissions are one cause.",
            "00:03.20–00:07.00",
            "Academic presentation",
            "AI-generated judgments can vary",
        ):
            self.assertIn(expected, extracted_text)

    def test_groq_whisper_transcription_preserves_and_offsets_timestamps(self):
        client = MagicMock()
        client.audio.transcriptions.create.side_effect = [
            SimpleNamespace(
                text="First segment.",
                segments=[SimpleNamespace(start=1.0, end=2.0, text="First segment.")],
            ),
            SimpleNamespace(
                text="Second segment.",
                segments=[SimpleNamespace(start=3.0, end=4.0, text="Second segment.")],
            ),
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            audio_chunks = [
                Path(temp_dir) / "audio_0000.mp3",
                Path(temp_dir) / "audio_0001.mp3",
            ]
            for chunk in audio_chunks:
                chunk.write_bytes(b"mp3 audio")

            with patch(
                "media_ingestion._extract_audio_chunks",
                return_value=audio_chunks,
            ), patch("media_ingestion.Groq", return_value=client):
                segments = transcribe_video(
                    b"video bytes",
                    "presentation.mp4",
                    groq_api_key="groq-session-key",
                )

        self.assertEqual([item["text"] for item in segments], [
            "First segment.",
            "Second segment.",
        ])
        self.assertEqual(
            [(item["start"], item["end"]) for item in segments],
            [(1.0, 2.0), (603.0, 604.0)],
        )
        self.assertTrue(all(
            item["source"] == "video_speech_transcription"
            for item in segments
        ))
        self.assertTrue(all(
            item["transcription_provider"] == "Groq Whisper"
            and item["transcription_model"] == "whisper-large-v3"
            and item["transcription_temperature"] == 0.0
            for item in segments
        ))
        self.assertEqual(
            client.audio.transcriptions.create.call_args.kwargs["model"],
            "whisper-large-v3",
        )
        self.assertEqual(
            client.audio.transcriptions.create.call_args.kwargs[
                "timestamp_granularities"
            ],
            ["segment"],
        )
        self.assertEqual(
            client.audio.transcriptions.create.call_args.kwargs["temperature"],
            0.0,
        )
        client.close.assert_called_once()

    def test_gemini_is_used_after_recoverable_groq_error(self):
        google_module = types.ModuleType("google")
        genai_module = types.ModuleType("google.genai")
        types_module = types.ModuleType("google.genai.types")
        types_module.UploadFileConfig = lambda **kwargs: kwargs
        types_module.GenerateContentConfig = lambda **kwargs: kwargs
        uploaded = SimpleNamespace(
            name="files/video",
            state=SimpleNamespace(name="ACTIVE"),
            error=None,
        )
        client = MagicMock()
        client.files.upload.return_value = uploaded
        client.models.generate_content.return_value = SimpleNamespace(
            text=(
                '{"segments":[{"start":1.5,"end":3.0,'
                '"text":"Welcome to the presentation."}]}'
            )
        )
        genai_module.Client = MagicMock(return_value=client)
        google_module.genai = genai_module
        groq_response = MagicMock()
        groq_response.status_code = 503
        groq_error = APIStatusError(
            "temporary service error",
            response=groq_response,
            body=None,
        )
        groq_client = MagicMock()
        groq_client.audio.transcriptions.create.side_effect = groq_error

        with tempfile.TemporaryDirectory() as temp_dir:
            audio_chunk = Path(temp_dir) / "audio_0000.mp3"
            audio_chunk.write_bytes(b"mp3 audio")
            with patch(
                "media_ingestion._extract_audio_chunks",
                return_value=[audio_chunk],
            ), patch("media_ingestion.Groq", return_value=groq_client), patch.dict(
                sys.modules,
                {
                    "google": google_module,
                    "google.genai": genai_module,
                    "google.genai.types": types_module,
                },
            ):
                segments = transcribe_video(
                    b"video bytes",
                    "presentation.mp4",
                    groq_api_key="groq-session-key",
                    gemini_api_key="gemini-session-key",
                )

        self.assertEqual(segments[0]["text"], "Welcome to the presentation.")
        self.assertEqual(segments[0]["start"], 1.5)
        self.assertEqual(segments[0]["end"], 3.0)
        self.assertEqual(
            segments[0]["transcription_provider"],
            "Gemini fallback",
        )
        self.assertEqual(
            segments[0]["transcription_model"],
            DEFAULT_GEMINI_TRANSCRIPTION_MODEL,
        )
        self.assertEqual(
            segments[0]["source"],
            "video_speech_transcription",
        )
        client.files.delete.assert_called_once_with(name="files/video")
        self.assertEqual(
            client.models.generate_content.call_args.kwargs["model"],
            DEFAULT_GEMINI_TRANSCRIPTION_MODEL,
        )
        groq_client.close.assert_called_once()

    def test_nonrecoverable_groq_error_does_not_use_gemini(self):
        error_response = MagicMock()
        error_response.status_code = 401
        groq_error = APIStatusError(
            "unauthorized",
            response=error_response,
            body=None,
        )
        groq_client = MagicMock()
        groq_client.audio.transcriptions.create.side_effect = groq_error

        with tempfile.TemporaryDirectory() as temp_dir:
            audio_chunk = Path(temp_dir) / "audio_0000.mp3"
            audio_chunk.write_bytes(b"mp3 audio")
            with patch(
                "media_ingestion._extract_audio_chunks",
                return_value=[audio_chunk],
            ), patch("media_ingestion.Groq", return_value=groq_client):
                with self.assertRaises(APIStatusError):
                    transcribe_video(
                        b"video bytes",
                        "presentation.mp4",
                        groq_api_key="groq-session-key",
                        gemini_api_key="gemini-session-key",
                        gemini_model_name="gemini-test-model",
                    )

        groq_client.close.assert_called_once()

    def test_evaluator_prompt_separates_pdf_coverage_from_quality(self):
        context = {
            **self.context,
            "presentation_type": "Educational lesson",
        }
        evidence = build_evidence(self.segments, context)
        prompt = " ".join(build_prompt(evidence).split())

        self.assertIn("PDF SLIDE TEXT (the source of expected topics", prompt)
        self.assertIn("Extract the PDF's major expected topics", prompt)
        self.assertIn("Score presentation quality separately from PDF topic coverage", prompt)
        self.assertIn("Treat repetition as a weakness only", prompt)
        self.assertIn("Educational lesson", prompt)
        self.assertIn("modeled examples", prompt)


if __name__ == "__main__":
    unittest.main()
