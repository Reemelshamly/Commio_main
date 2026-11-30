# Commio — Content & Structure analyzer

This is a standalone, modular first implementation for the Content & Structure report category. It does not replace or modify Commio's existing body-language pipeline.

## Files

- `content_rubric.py`: presentation types and presentation-quality score definitions.
- `content_structure_analyzer.py`: loads transcript input, normalizes segments, extracts deterministic metrics.
- `content_evaluator.py`: calls Groq with automatic model fallbacks for rubric-based semantic evaluation.
- `media_ingestion.py`: extracts video audio and transcribes it with Groq Whisper, falling back to Gemini on recoverable Groq errors.
- `content_pdf_report.py`: builds the user-facing PDF summary for Streamlit downloads.
- `content_cache.py`: fingerprints inputs and bounds the session-local transcript/evaluation caches.
- `content_validator.py`: validates score ranges and transcript evidence references.
- `content_report.py`: calculates the category score and assembles the report.
- `run_content_analysis.py`: command-line entry point.
- `test_content_structure.py`: offline unit tests for core logic.
- `requirements.txt`: dependency.

## Requirements

Use the Python environment used by your Commio backend (you previously used Python 3.10).

```powershell
py -3.10 -m pip install -r requirements.txt
```

Groq is used for both rubric-based content evaluation and primary video speech
transcription. Content evaluation uses the model configured in `GROQ_MODEL`
(default `openai/gpt-oss-120b`). Transcription uses `whisper-large-v3` by
default; `GROQ_API_KEY` is shared by both Groq features.

Audio is extracted from uploaded video and split into 10-minute MP3 chunks.
Groq Whisper timestamps are retained and adjusted to the original video
timeline. If Groq transcription has a recoverable connection or service error,
Commio can fall back to Gemini. Configure `GOOGLE_API_KEY` (or
`GEMINI_API_KEY`) to enable that fallback. It defaults to
`gemini-4-hydrogen`; set `GEMINI_MODEL` only if you want to override the
default.

Optional model overrides:

```powershell
$env:GROQ_MODEL="openai/gpt-oss-120b"
$env:GROQ_TRANSCRIPTION_MODEL="whisper-large-v3"
$env:GEMINI_MODEL="your-gemini-model"
```

Confirm that the configured Groq models are available to your Groq API account.

## Input 1: transcript

`transcript.json`:

```json
{
  "segments": [
    {"start": 0.0, "end": 3.2, "text": "Today I will explain air pollution."},
    {"start": 3.2, "end": 8.5, "text": "The first cause is vehicle emissions."},
    {"start": 8.5, "end": 13.0, "text": "To conclude, we can reduce emissions."}
  ]
}
```

Timestamps are seconds from the original video. If your transcription system returns a different schema, adapt it in `content_structure_analyzer.py`. Plain `.txt` transcripts are also accepted, but will have no timestamps.

## Input 2: optional context

`context.json`:

```json
{
  "topic": "Causes of air pollution",
  "objectives": [
    "Explain the major causes",
    "Discuss possible solutions"
  ],
  "audience": "University students",
  "presentation_type": "Educational lesson",
  "slides": [
    "Slide 1: Introduction",
    "Slide 2: Major causes",
    "Slide 3: Possible solutions"
  ],
  "speaker_notes": "",
  "script": "",
  "reference_material": "Required key points: causes, impacts, and possible solutions."
}
```

Omit fields you do not have. Do not make up objectives or reference material just to get a score.

## Run analysis

For the Streamlit app, users upload the presentation video and the slides PDF.
Commio transcribes speech from the video and extracts selectable text page by
page from the PDF. Groq then extracts important PDF topics and compares their
conceptual coverage with the transcript. Topic coverage (fully, partially, or
not covered) is reported separately from presentation quality. PDF text is
never treated as speech. Scanned/image-only PDFs are not OCR-processed and must
be uploaded with selectable text.

From the repository root:

```powershell
py -3.10 -m streamlit run home.py
```

Choose **Analyze Content**, select the presentation type, then upload both files.
The available types are Academic presentation, Business presentation,
Educational lesson, Tutorial / Demonstration, and General speech. Set
`GROQ_API_KEY` in the backend environment for transcription and content
evaluation. Gemini
credentials and model are optional and used only when Groq transcription has a
recoverable failure. Users do not enter API keys in the app. The app provides
one PDF download with separate presentation-quality and weighted PDF-topic
coverage scores, topic-by-topic classifications, exact transcript evidence and
timestamps, strengths, areas to improve, and limitations. Recent transcripts
and evaluations are cached per Streamlit session for identical inputs to
reduce repeat requests; rubric/cache versions invalidate reports from prior
evaluation behavior.

The CLI below remains available for users who already have a transcript:

```powershell
py -3.10 run_content_analysis.py --transcript transcript.json --context context.json --output content_structure_analysis.json
```

Without context:

```powershell
py -3.10 run_content_analysis.py --transcript transcript.txt --output content_structure_analysis.json
```

The result is saved as `content_structure_analysis.json`.

## Run offline tests

```powershell
py -3.10 -m unittest -v test_content_structure.py
```

These tests do not need an API key.

## Integration with Commio

The Streamlit app calls `transcribe_video()` to obtain normalized spoken
transcript segments, `extract_pdf_slides()` to extract PDF text as separate
slide evidence, then passes both into `build_evidence()`, `evaluate_content()`,
`validate_evaluation()`, and `build_report()`. The CLI remains available for
pre-existing transcript files.

Do not add this to `pipeline.py` until you know where your existing transcript and optional presentation materials are stored. Keep body-language processing independent.

## Accuracy and limitations

- This category evaluates content and structure, not body language, vocal delivery, or facial expressions.
- It does not verify factual accuracy.
- Criterion-evidence matching tolerates case, punctuation, whitespace, and common Unicode quote differences. User-facing findings and topic classifications require exact transcript excerpts. Neither check proves semantic entailment.
- If the evaluator omits a rubric criterion, it is marked not assessed and lowers criteria coverage instead of failing the report.
- PDF topics are accepted only when their quoted source text matches an extracted PDF page. Transcript classifications and findings require exact transcript quotes; timestamps are taken from the transcription output and are not invented.
- PDF topic coverage and presentation quality are separate scores. Topic coverage is weighted by importance inferred from PDF prominence; minor details are not treated as equally mandatory.
- Presentation type changes the quality-evaluation guidance. Educational repetition, modeled examples, learner questions, demonstrations, scaffolding, and recaps are not automatically treated as weaknesses.
- Optional strengths/improvement fields are normalized when omitted, null, or returned as a single object; any format normalization is disclosed in the report limitations.
- Evaluations use temperature 0 and a fixed seed where supported, but AI output is not guaranteed to be identical or correct on every run. The report identifies the models used and includes transcript evidence to review.
- Scores should be calibrated against human reviewers before being treated as objective measurements.
- The presentation-quality score maps assessable 1–5 rubric criteria to 0–100. The separate PDF topic-coverage score uses importance-weighted coverage classifications. Show both scores and their respective assessment coverage.
- Word-count and repeated-phrase metrics are diagnostic clues, not automatic quality penalties.
