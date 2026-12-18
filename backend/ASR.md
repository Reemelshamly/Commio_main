# Commio — Speech Recognition Layer

Real Arabic-English interview ASR for the Commio personal interview pipeline.

Whisper is the **speech recognition layer only**. The same timestamped
Arabic-English Whisper model is used for both live interview speech and the
post-interview candidate transcript. The interview intelligence stays
multimodal:

```
              COMMIO
                 │
      ┌──────────┼──────────┐
     ASR       Vision      LLM
      │          │          │
   Speech      Visual     Content
 Analysis     Analysis   Analysis
      │          │          │
      └──────────┼──────────┘
                 │
          Evidence Layer
                 │
                 ▼
          Commio Report
```

## Model

## ASR engine choices

Commio supports three ASR engines:

- `whisper`: the existing PyTorch/Transformers Arabic-English fine-tune, with chunking and overlap merge.
- `faster-whisper`: the existing independent faster-whisper model configured by `COMMIO_FASTER_WHISPER_*`.
- `faster-whisper-commio`: the Arabic-English fine-tune converted to CTranslate2 and run through batched faster-whisper.

Use `whisper` for the established baseline, `faster-whisper` for the existing faster-whisper baseline, and `faster-whisper-commio` to benchmark the fine-tune through CTranslate2 batched inference.

Convert the fine-tune once and keep separate output directories for each quantization:

```bash
cd commio/backend
python scripts/convert_commio_ct2.py --output-dir models/commio-whisper-medium-ct2-fp16 --quantization float16
python scripts/convert_commio_ct2.py --output-dir models/commio-whisper-medium-ct2-int8fp16 --quantization int8_float16
```

Configure the converted engine with optional `COMMIO_CT2_*` variables:

```env
COMMIO_CT2_MODEL=models/commio-whisper-medium-ct2
COMMIO_CT2_DEVICE=cuda
COMMIO_CT2_COMPUTE_TYPE=float16
COMMIO_CT2_BATCH_SIZE=8
COMMIO_CT2_BEAM_SIZE=2
COMMIO_CT2_WORD_TIMESTAMPS=false
COMMIO_CT2_LANGUAGE=auto
```

Select it per transcription/analyze request with `"asr_engine": "faster-whisper-commio"`; uploaded recorded interviews may send `asr_engine` as a multipart field. The default remains `whisper`.

Run the benchmark from the backend directory:

```bash
python scripts/benchmark_asr_engines.py --audio-dir test-recordings --references-dir references --repeat 2 --output benchmark_results.json
```

`Seif-Eldeen-Sameh/whisper-medium-arabic-codeswitched`

A Whisper Medium fine-tune for Arabic-English code-switching, used for uploaded
media and post-interview transcription.

* CUDA → `torch.float16`
* CPU → `torch.float32`
* Loaded **once per process** (lazy singleton), never per request
* `max_new_tokens=440`, safely below the checkpoint's `max_target_positions` of
  448 (Whisper already consumes a decoder start token)
* The checkpoint's baked-in `forced_decoder_ids` (which pins `<|en|>`/`translate`)
  is cleared on load, since the language is requested explicitly at generate time

## Configuration

All variables are optional; the defaults reproduce the tuned setup.

```env
COMMIO_ASR_MODEL=Seif-Eldeen-Sameh/whisper-medium-arabic-codeswitched
COMMIO_ASR_DEVICE=auto            # auto | cuda | cpu
COMMIO_ASR_MAX_NEW_TOKENS=440
COMMIO_ASR_CHUNK_SECONDS=30
COMMIO_ASR_OVERLAP_SECONDS=2
COMMIO_ASR_LANGUAGE=arabic
COMMIO_ASR_PRELOAD=0              # 1 = load the checkpoint during startup
# COMMIO_FILLER_WORDS={"high_confidence":["um","يعني"],"ambiguous":["so","like"]}
```

## Live and post-interview use

The browser live transcript remains on ElevenLabs Scribe realtime through the
Next.js `/api/transcribe/live` token route. The post-interview transcript and
uploaded-media transcript use the configured Arabic-English Whisper model.
ElevenLabs remains the text-to-speech provider for the AI interviewer's voice.

After the interview, `/api/interview/{session_id}/transcribe` and
`/api/interview/{session_id}/analyze` use the same model on the separated
candidate track and write the timestamped transcript and speech metrics.

`COMMIO_PROJECT_ROOT` overrides the auto-detected repo root (used by tests).

## Recorded interview session intake

`POST /api/recorded-interviews` accepts multipart fields `role`, optional
`company`, `job_description`, `cv_file` (PDF, DOCX, or TXT), and `video_file`
(MP4, MOV, or WebM). It stores the upload under a UUID and returns
`session_id`, `mode: "recorded"`, and `status: "uploaded"`.
`GET /api/recorded-interviews/{session_id}` returns the persisted processing
status, completed stages, and `tips_ready`. The backend extracts and preserves
CV/JD text, stores a normalized candidate profile, JD requirements, and a shared
interview context, extracts audio with FFmpeg, and runs the configured speech
recognizer.

Once speech analysis is stored, the recorded pipeline lays the session out for
the TIPS content pipeline and stops at `detecting_questions` with
`tips_ready: true`:

| Artifact | Path |
| --- | --- |
| Recording | `.tips-cache/recordings/<id>.mp4` |
| Candidate audio | `.tips-cache/recordings/<id>_candidate_audio.wav` |
| Interviewer track | `.tips-cache/recordings/<id>_interviewer_audio.wav` |
| Job description | `.tips-cache/sessions/<id>/job_description.txt` |
| CV text | `.tips-cache/sessions/<id>/cv_raw.txt` |

The Next.js route `POST /api/recorded-interviews/{session_id}/analyze` reads
those paths and delegates to `/api/session/analyze`, which runs TIPS and maps
its output to the Commio report model. Question detection, behavior analysis,
and scoring are therefore never reimplemented in the FastAPI service.

TIPS never receives the CV. The CV text is handed over anyway, because the
adapter is what can say which CV items were discussed — see CV coverage below.

## TIPS stage progress

TIPS is a single process that writes each stage's artifact as it finishes, and
the adapter writes the two artifacts that come after it. The recorded status
follows those files rather than a timer, so a stage is only ever reported
complete once its output exists:

| Recorded stage | Artifact | Written by |
| --- | --- | --- |
| `detecting_questions` | `tips_output/qa_pairs.json` | TIPS |
| `analyzing_video` | `tips_output/candidate_behavior_metrics.json` | TIPS |
| `matching_cv` | `tips_output/cv_coverage.json` | Next.js adapter |
| `matching_jd` | `tips_output/relevance_scores.json` | TIPS |
| `fusing_analysis` | `tips_output/candidate_score_timeline.json` | TIPS |
| `generating_report` | `results/<id>/result.json` | Next.js adapter |

`GET /api/recorded-interviews/{session_id}` reconciles progress on every poll,
walking that chain to `completed` once the report is written. A stage whose
artifact is missing parks the session on the current stage. If the Next.js
session store records the pipeline as `failed`, the recorded session moves to
`error` with the pipeline's message rather than waiting indefinitely.

`GET /api/recorded-interviews/{session_id}/artifacts` returns a per-stage
presence check and a summary, which is how each stage is verified while the
pipeline is still running.

## CV coverage

`matching_cv` answers the question the JD-side pipeline cannot: of the
experience, projects, and skills on the CV, which ones did the candidate
actually raise?

`src/lib/cv-coverage` parses the stored CV text into section items — the same
section-based records `normalize_candidate_profile` produces — and matches each
item against the candidate's answers in `qa_pairs.json`. The result is written
to `tips_output/cv_coverage.json` and embedded in `results/<id>/result.json` as
`cv_coverage`, which the report renders as a **CV Coverage** tab.

The matching rules are deliberately conservative, because a false "covered"
hides the gap the report exists to surface:

- Only the candidate's answers are evidence. An item the interviewer named is
  not marked discussed.
- Stopwords are never counted, and neither is generic CV vocabulary
  ("project", "team", "worked") or the vocabulary every interview in a field
  shares with every CV in it ("model", "training", "deployment", "system").
  Real recorded data showed why: an unrelated interview reported "Machine
  Learning Fundamentals" as discussed because both texts say "learning".
- A multi-term item needs enough of its distinctive vocabulary present: half
  its weighted vocabulary plus a second match for a short entry, or a third of
  it plus two matches for a long one.
- A single-term item (a bare skill or tool) is covered when the candidate says
  it. Short technology names — Go, AI, ML — survive tokenisation for this.
- An entry written **only** in shared field vocabulary cannot be judged either
  way. Those items are counted as `not_judged`, reported separately, and never
  shown as discussed or as missed.
- No CV, no answers, or a matcher failure writes an explicit
  `available: false` result. The artifact is always written, because the
  recorded progress stage advances on the file existing and a missing CV must
  not stall the session.

Each covered item reports the matched terms, the question, and the answer
excerpt with its timestamps, so the report can seek to the moment the CV item
was discussed.

Run the matcher checks with:

```bash
cd Commio
npx tsx src/lib/cv-coverage/cv-coverage.test.ts
```

`src/lib/cv-coverage/cv-coverage.real-data.ts` re-runs the same matcher against
the last recorded session in `.tips-cache` — a real CV and a real transcript of
an interview about something else — and asserts that no experience, project, or
education entry is reported as discussed. It skips itself when the cache is
empty. It is where the false positives above were found.

## Audio input

Only the **separated candidate track** is transcribed:

```
.tips-cache/recordings/session-<id>_candidate_audio.wav
```

The interviewer track and the combined video audio are deliberately ignored —
they contain AI speech, not the candidate's answers.

`prepare_audio()` probes the file first. Commio already records 16 kHz mono PCM
WAV, so the normal path is a metadata check with **no re-encoding**. Anything
else is converted to 16 kHz mono PCM with FFmpeg (never MoviePy) into a temp
file that is removed after processing.

## Long-audio chunking

Production interviews run for minutes, so a whole recording is never fed to one
generation call. The audio is split into overlapping windows:

```
00:00 – 00:30 → Whisper
00:28 – 00:58 → Whisper
00:56 – 01:26 → Whisper
...
```

The overlap prevents words being cut at a boundary. On merge, segments already
covered by the previous window (per their real timestamps) are dropped, and any
leading text repeated from the previous window is trimmed.

## Decoder guards

Three guards exist because the raw model output is not directly usable. Each was
added after observing real inference on the candidate recordings.

**Degenerate repeat runs.** Whisper reliably loops on a near-silent tail. A
100-second recording whose last 16 s are silence produced the same phrase 14
times in a row. A run of 3 or more consecutive identical segments is treated as
decoder degeneration and dropped, not emitted as a transcript.

**Timestamp clamping.** The final window is usually shorter than 30 s, but the
decoder still lays timestamps on a 30 s grid. A hallucinating tail therefore
reports speech past the end of the recording (114 s of "speech" in a 100.4 s
file). All segment times are clamped to the real duration and anything starting
beyond the end is discarded.

**Voice activity detection.** `detect_speech_regions` uses WebRTC VAD on
20 ms frames of the normalized candidate track, with a 320 ms silence boundary
and 60 ms edge padding. This distinguishes speech from silence using voice
features instead of a recording-wide amplitude threshold.

## Outputs

Written alongside the existing TIPS files (never overwriting them):

```
.tips-cache/sessions/session-<id>/tips_output/
├── candidate_behavior_metrics.json   (existing)
├── candidate_score_timeline.json     (existing)
├── qa_pairs.json                     (existing)
├── relevance_scores.json             (existing)
├── transcript.json                   (new)
├── speech_metrics.json               (new)
├── speech_timeline.json              (new)
└── unified_analysis.json             (new)
```

All files are UTF-8 with Arabic stored as readable text, not `\uXXXX` escapes.

### transcript.json

Timestamped segments taken from the model's own `<|x.xx|>` timestamp tokens —
never synthesised. If a build of Transformers ever fails to emit them, the
output is labelled `timestamp_source: "chunk_bounds"` rather than inventing word
timings.

### speech_metrics.json

| Group | Values |
| --- | --- |
| Basic | `duration_seconds`, `spoken_duration_seconds`, `word_count`, `words_per_minute` |
| Pauses | `pause_count`, `average_pause_seconds`, `longest_pause_seconds` |
| Fillers | per-word counts for English and Egyptian Arabic |
| Repetitions | back-to-back repeated words and short phrases |
| Language | Arabic/English ratio, code-switch transitions |
| Pacing | sustained slow/fast WPM windows |

Pauses and `spoken_duration_seconds` come from **WebRTC voice activity
detection on the candidate audio**, not from the transcript, so they stay valid
where ASR is uncertain. Overall and per-window `words_per_minute` divide the
number of timestamped words by detected speech duration; silence remains
available separately as pause events.

Filler detection uses two confidence tiers. Unambiguous markers (`um`, `uh`,
`يعني`, `اممم`, …) always count. Words that are also ordinary grammar (`so`,
`like`, `actually`, `اه`, `طيب`) count **only in a hesitation position** — at a
clause break or at an utterance boundary — so ordinary connective usage is not
counted blindly. The whole lexicon is overridable via `COMMIO_FILLER_WORDS`.

Language ratios are explicitly marked `estimated: true`: they are a Unicode
script heuristic, not a language classifier.

### speech_timeline.json

Measured events flattened into a seekable list: `pause`, `filler`, `repetition`,
`code_switch`, `pacing`. The report merges these with the visual/TIPS timeline
and seeking uses the existing video player.

## Architecture

```
backend/
├── main.py                          # existing FastAPI app, extended
├── agents/
│   ├── interview_agent.py           # live agent + unified analysis orchestrator
│   ├── vision_processor.py          # existing, untouched
│   └── speech_processor.py          # NEW — model, chunking, timestamps, session I/O
└── utils/
    ├── __init__.py                  # NEW
    ├── paths.py                     # NEW — .tips-cache layout, no hardcoded paths
    ├── audio_utils.py               # NEW — probe / FFmpeg normalize / chunk / load
    └── speech_metrics.py            # NEW — measured metrics, timeline, findings
```

The ASR model is swappable through `COMMIO_ASR_MODEL` without touching anything
else.

## Endpoints

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/api/asr/status` | Model, device, dtype, chunking config |
| `POST` | `/api/interview/{session_id}/transcribe` | Run ASR, write outputs, return JSON |
| `POST` | `/api/interview/{session_id}/analyze` | Unified speech + vision + content |
| `GET` | `/api/interview/{session_id}/speech` | Read persisted speech outputs |
| `GET` | `/api/interview/sessions` | List cached sessions |

The Next.js app proxies through `/api/session/speech`, which reads the cache
directly when the backend is offline.

### Errors

Failures return a stable code and a clean message — never a Python traceback.

```json
{
  "success": false,
  "error": {
    "code": "CANDIDATE_AUDIO_NOT_FOUND",
    "message": "Candidate audio was not found for this session."
  }
}
```

Codes include `AUDIO_NOT_FOUND`, `CANDIDATE_AUDIO_NOT_FOUND`, `AUDIO_EMPTY`,
`AUDIO_CORRUPT`, `ASR_EMPTY_AUDIO`, `ASR_EMPTY_TRANSCRIPT`,
`FFMPEG_UNAVAILABLE`, `FFMPEG_FAILED`, `ASR_MODEL_LOAD_FAILED`,
`ASR_GENERATION_FAILED`, `ASR_OUT_OF_MEMORY`, and `ASR_UNEXPECTED_ERROR`.

## Explainable findings

`build_speech_findings()` reports measurement → evidence → impact →
recommendation. It never makes psychological claims:

```json
{
  "observation": "Frequent filler usage",
  "evidence": { "filler_count": 6, "fillers_per_minute": 12.9, "duration_seconds": 28.1 },
  "impact": "Filled pauses lengthen answers and make transitions sound unplanned.",
  "recommendation": "Replace filler phrases with a short silent pause, then continue the sentence."
}
```

The LLM interprets this evidence. It is never asked to re-derive WPM, pause
durations, filler counts, or posture angles.

## Frontend

`src/lib/speech/` holds the typed client and the timeline mapper.
`PostInterviewReport.tsx` gained a **Transcript** tab and a **Speech Delivery**
panel (speaking rate, pause control, longest pause, fillers, repetitions, Arabic
/English split, code switching). Measured speech events join the existing
timeline; clicking any event or transcript line seeks the existing video player.

`demo-data.ts` is kept as a UI fallback and is still used when a session has no
transcript yet. Once a real transcript exists it is never mixed with mock speech
data.

### Transcription is user-initiated

Nothing runs ASR on page load. The report issues a **GET** only, which re-reads
`transcript.json` if one exists. A missing transcript is not an error, it just
means ASR has not been run for that session.

To start a run, press **Run Speech Analysis** in the Transcript tab's empty state,
or the same button in the failure card. The request is deliberately synchronous
and user-triggered: the backend transcribes the whole candidate track in one
pass, which takes minutes on CPU. A 63-second recording measured at 184 s
end-to-end through the Next.js proxy. The route budgets 30 minutes
(`TRANSCRIPT_TIMEOUT_MS`).

### Speech does not depend on the content analysis

TIPS and ASR are independent: speech reads the candidate audio track and the
Whisper checkpoint and needs no TIPS output. When the content analysis fails, the
report still mounts its workspace and the Transcript tab stays reachable, with a
notice on the TIPS-derived tabs. The KPI row, header outcome, strengths,
improvements, coaching and Q&A panels hide themselves rather than rendering empty
cards or `N/A`.

The frontend reads the API route's response keys verbatim (`speech_metrics`,
`speech_timeline`). Reading `data.metrics` instead silently dropped the metrics
and timeline on every page reload while the transcript still rendered, which is
why the POST path appeared to work and the GET path did not.

## Tests

```bash
cd backend
python -m pytest tests -q                          # unit + API routes, no model
COMMIO_RUN_ASR_TESTS=1 python -m pytest tests -q   # adds real-model ASR tests
```

The real-model suite verifies the model loads once, the device is chosen
correctly, transcription succeeds, Arabic and embedded English technical terms
survive verbatim, timestamps are ordered, all three output files are written as
UTF-8, and the pre-existing TIPS outputs are byte-for-byte untouched.

`COMMIO_ASR_TEST_SESSION` pins the session under test. It matters: the assertion
that existing TIPS outputs are untouched needs a session that actually has
them, alongside a candidate audio track. The suite is run against
`session-1790374332042`, which has all four TIPS outputs.

The first run downloads the ~3.1 GB checkpoint into the Hugging Face cache. That
download is bandwidth-limited and stalls on long-lived range requests; fetching
it in parallel 32 MB ranges and verifying the SHA-256 against the repo's
`X-Linked-ETag` is far more reliable than a single stream.
