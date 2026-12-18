# Commio — SRS / SDD Sections 3.6, 3.9, 4.5 and 4.7

> **How the four sections stay consistent without repeating each other**
>
> | Section | Question it answers |
> | --- | --- |
> | 3.6 External Interface Requirements | *What* interfaces does the system need to interact with users, software and communication channels? |
> | 3.9 Intended Technologies and Tools | *Which* technologies, frameworks and tools implement those interfaces and the system itself? |
> | 4.5 AI Model Selection and Justification | *Which actual AI models* are used for each AI task, how do they work, and why were they chosen over alternatives? |
> | 4.7 Proposed System Prototype | *What does the proposed application look like* and how does a user move through it? |
>
> The technology stack and model choices below are the ones implemented in the Commio
> prototype repository (`package.json`, `backend/pyproject.toml`,
> `backend-tips/requirements.txt`, `.env.example`). Where a capability is a
> requirement that the prototype only partially implements (for example, full
> right-to-left mirroring of the interface chrome), this is stated explicitly
> instead of claiming a finished feature.

---

## 3.6 External Interface Requirements

### 3.6.1 User Interfaces

Commio is delivered as a responsive web application. Users interact with it
exclusively through graphical screens in the browser; there is no command-line
or desktop interface for end users. This section describes what each screen
must display and which actions it must support. Screenshots of these screens
are presented in Section 4.7, and the technologies used to build them are
identified in Section 3.9.1.

| Interface (route) | Information displayed | Actions available to the user | Navigation |
| --- | --- | --- | --- |
| Landing Page (`/`) | Introduction to Commio, its AI interview/role-play/presentation capabilities, and calls to action | Explore features, view pricing, sign in, register | Links to Pricing, Sign In, Personal Register, Organization Register |
| Pricing (`/pricing`) | Subscription plans and included features | Compare plans, proceed to registration | Back to Landing Page, Register |
| Login / Sign Up (`/signin`, `/personal-register`, `/register-org`) | Account type selection (personal candidate or organization), credential fields | Sign in, create a personal account, create an organization account | On success, to the personal Dashboard or the Organization Portal (`/org/*`) |
| Dashboard (`/dashboard`) | Overview of previous sessions, recent scores, progress indicators, quick entry points to practice modes | Start a new interview, open a previous report, open deep-dive analyses, open presentation practice | Sidebar navigation to all personal workspace pages |
| Session Setup — Personal Interview (`/personal-interview`) | Target role, company, interview type and difficulty, CV and job-description upload | Configure the session, upload CV (PDF/DOCX/TXT) and job description, choose recorded or live mode, start the session | Constructs the session context carried into the live room or recorded pipeline |
| Recording / Live Interview Room (`/live-session`) | Camera preview, AI interviewer presence, live transcript, live posture/eye-contact indicators and coaching nudges | Allow camera/microphone, speak answers, end the session | On completion, to the post-session report for that session |
| Free Role Play (`/free-role-play`) | Role-play scenario definition, conversation transcript, spoken replies from the AI counterpart | Configure scenario (including language), speak or type, listen to spoken replies | Standalone practice loop; results feed the personal workspace |
| Analysis Progress (`/personal-interview`, report pages) | Stage-by-stage processing status for recorded sessions (uploading, transcription, question detection, video behaviour analysis, CV/JD matching, report generation) | Start analysis, retry a failed stage, leave and return (status is polled from persisted artifacts) | Advances automatically to the Results Dashboard when the report exists |
| Results Dashboard / Post-Interview Report | Overall score, KPI scores (communication, body language, content, structure, presence, technical relevance), strengths, improvements, coaching recommendations, per-question analysis | Review scores, open a question entry, seek the recording to a transcript moment, open deep-dives | To Detailed Reports, Transcript and Speech Delivery views, Coaching |
| Detailed Reports & Deep-Dive Analyses (`/voice-analysis`, `/body-language-analysis`, `/face-analysis`, `/speech-analysis`, `/content-analysis`) | Category-specific evidence: speech metrics and timeline, facial/gaze/expression events, body-language metrics, content relevance — each event linked to its recording timestamp | Filter by event category, click an event or transcript line to seek the video | Back to the session report; events are seekable in the video player |
| Presentation Practice (`/presentation`) | Uploaded presentation video/slides, analysis type selection (body language, content & slides, or both), presentation report with overview, key moments, body-language and coaching tabs | Upload video and slides PDF, select analysis type and context, review coaching | Report follows the same evidence-and-coaching pattern as interview reports |
| Learning Workspace (`/plan`, `/exercises`, `/progress`, `/coaching`, `/profile`) | Learning plan, exercises, progress over time, coaching recommendations, personal profile | Track progress, follow recommendations, edit profile | Sidebar navigation within the personal workspace |
| Organization Portal (`/org/*`, public apply at `/join/<job-id>`) | Job pipelines, candidate stages and reports, applications with AI CV scoring, interviews, calibration, hiring analytics, settings | Create/publish jobs, review and screen applications, schedule/start candidate interviews, view candidate reports | Organization sub-navigation; candidates enter through tokenised/public links |
| Settings (`/settings`) | Account details, application preferences, interface language | Update preferences, change language | Returns to the previous workspace page |

**General user-interface requirements**

- **Bilingual content support (English and Arabic).** Commio's target users
  conduct interviews in English, in Arabic (including Egyptian Arabic), or
  code-switching between the two. The interface supports Arabic-language
  sessions end-to-end: the AI interviewer replies in the candidate's language,
  role-play scenarios can be configured as English, Egyptian Arabic, Modern
  Standard Arabic or Arabic–English mixed, transcripts and reports preserve
  Arabic text as readable UTF-8, and Settings provides a language preference
  including Arabic.
- **Right-to-left (RTL) layout for Arabic.** Arabic text blocks (transcripts,
  answers, report excerpts) must render right-to-left with correct punctuation
  and numeral handling. Full mirroring of the application chrome (navigation,
  cards, controls) for an Arabic UI locale is a stated requirement; in the
  current prototype the interface language preference exists and Arabic
  *content* renders RTL-correctly, while complete chrome mirroring remains
  proposed work (see Section 4.7.2).
- **Responsive design.** The interface must remain usable on desktop and
  mobile viewports. The primary use case (webcam-based interview practice) is
  optimised for desktop, but dashboards, reports and settings must reflow
  without loss of information or controls on smaller screens.
- **Clear visualisation of performance metrics.** Scores must be presented as
  labelled numeric values with consistent scales (0–100 for live indicators,
  1.0–10.0 for report KPIs, 0–1 for content relevance), supported by bars,
  progress indicators and category breakdowns rather than isolated numbers.
- **Consistent navigation and visual design.** All personal-workspace pages
  share one sidebar navigation, one design system (colour tokens, typography,
  cards, tables) and one feedback convention (loading states, error notices)
  so that a user who learns one screen can operate every screen.
- **Immediate, honest feedback.** The interface must show processing progress
  per stage, must report errors (for example a service being unavailable or a
  document that cannot be read) instead of substituting placeholder data, and
  must never display a score whose underlying analysis has not run — missing
  analyses hide their panels rather than rendering empty or `N/A` cards.

### 3.6.2 Software Interfaces

This section defines the interactions between Commio and other software
components and external services: what each interaction is, why it is needed,
what is exchanged, and how the components communicate. *Which* products
implement each interface is specified in Section 3.9; the communication
mechanisms (protocols, formats, security) are specified in Section 3.6.3.

| Software interface | Why it is necessary | Information exchanged | How they communicate |
| --- | --- | --- | --- |
| Frontend – API Gateway | The browser must not call the AI services directly; the gateway is the single entry point that validates requests, extracts documents, runs the content pipeline and maps its output to the report model | Requests: session configuration, CV/JD text, uploaded recordings, analysis triggers. Responses: session status, transcripts, metrics, merged reports | HTTPS REST calls with JSON bodies and `multipart/form-data` uploads, through the gateway's route handlers (`/api/recorded-interviews`, `/api/session/analyze`, `/api/session/speech`, `/api/role-play`, `/api/documents/extract`, …) |
| API Gateway – Interview Backend (FastAPI service) | Live-interview dialogue, speech recognition, facial analysis and recorded-session intake are server-side Python services that the browser cannot host | Session context (role, company, JD/CV text), recorded files, transcript and analysis requests; returns tokens, transcripts, speech metrics, facial summaries | REST/JSON over the local/service network; the gateway proxies and adapts paths and payloads |
| API Gateway / Backend – TIPS Content Pipeline | Content and behaviour scoring (question detection, Q&A pairing, per-answer relevance against the JD, behaviour metrics, final verdict) run as a separate long-lived service so they can be executed, scaled and replaced independently | Candidate video path, separated candidate/interviewer audio paths, JD path, optional live transcript; returns per-stage JSON artifacts (`qa_pairs.json`, `relevance_scores.json`, `candidate_behavior_metrics.json`, `candidate_score_timeline.json`) | REST `POST /run-pipeline` with file paths on shared storage; progress is reconciled by polling which stage artifacts exist, never by timers |
| Frontend / Backend – Speech-to-Text models and service | Spoken answers must become timestamped text before any content or delivery analysis is possible | Audio (16 kHz mono PCM WAV candidate track, or live PCM frames) → timestamped transcript segments with word timings | In-process model inference in the backend for recorded/live-server transcription; a WebSocket PCM stream for live transcription; a single-use-token realtime transcription service as the browser live-transcript path |
| Backend – LLM service (Groq, OpenAI-compatible API) | Generating interviewer questions, role-play turns, per-answer relevance/competency scoring and the final coaching report are language tasks beyond deterministic code | Prompts containing the transcript, JD/CV context and *measured* speech/vision evidence; returns JSON-constrained completions (scores, feedback, report schema) | HTTPS JSON chat-completions requests; the LLM interprets measured evidence and is never asked to re-derive measured values (Section 4.5.4) |
| Backend – Live media provider (Stream) | Real-time audio/video calls between the candidate's browser and the AI interviewer require managed WebRTC infrastructure, call signalling and participant management | Call credentials (JWT token, API key, call ID) server→browser; media and custom data events (transcripts, vision metrics, nudges) during the call | WebRTC media via the provider SDKs in browser and backend; short-lived JWT minted by the backend |
| Backend – Text-to-Speech provider | The AI interviewer must speak its questions and feedback aloud in English or Arabic | Text turns → synthesised speech audio played into the live call | Provider plugin inside the live agent; configured by environment (`TTS_PROVIDER`) |
| Backend – Computer-vision and audio libraries | Pose, face, gaze, expression and prosodic measurements are computed from video frames and audio samples | Video frames / audio samples → keypoints, landmarks, blendshapes, pitch/energy/VAD measurements, per-frame CSV/JSON features | In-process libraries (no network): OpenCV, MediaPipe, Ultralytics YOLO, Librosa, WebRTC VAD, FFmpeg subprocess for audio normalisation |
| Backend – Document extraction | CVs and job descriptions arrive as PDF/DOCX/TXT files whose text must feed session context and JD/CV matching | Uploaded documents → extracted plain text, normalised candidate profile, JD requirements | In-process parsers in the gateway/backend; extracted text is stored as session artifacts |
| Backend – Persistence (file/JSON store) | Sessions, uploads, transcripts, metrics and reports must survive across requests and pipeline stages, and stage progress must be derivable from artifacts | Session records, media files, per-stage JSON/CSV artifacts under the session cache layout | Filesystem interface with a fixed per-session directory layout; no database server is used in the prototype (Section 3.9.3) |
| Backend – Authentication/token services | Live calls and live transcription need credentials without ever exposing long-lived provider secrets to the browser | Server-held API keys/secrets → short-lived JWTs and single-use tokens (1-hour Stream JWT; single-use transcription token) | HTTPS requests server→provider; tokens returned to the browser over the REST/WebSocket channel |

**Illustrative end-to-end interaction (recorded interview).** The frontend
sends the uploaded video, CV and job description to the gateway as a multipart
request. The backend persists them under a session UUID, extracts the
candidate audio track with FFmpeg, transcribes it, and lays out the artifacts
the TIPS service expects. The gateway then calls the TIPS pipeline, whose
stages write their artifacts as they finish; the gateway reconciles progress
from those artifacts, computes CV coverage, and finally merges speech,
vision and content outputs into the report returned to the session-analysis
endpoint, which the frontend polls and then renders. The live variant
replaces upload-and-poll with a Stream WebRTC call in which the backend agent
maintains the dialogue, the vision processor streams posture/eye-contact
metrics as custom events, and the same post-session pipeline analyses the
recording afterwards.

### 3.6.3 Communication Interfaces

| Mechanism | Where it is used in Commio | Purpose / notes |
| --- | --- | --- |
| HTTPS | Browser ↔ API gateway; gateway/backend ↔ external providers (LLM, Stream, transcription); deployed frontend ↔ deployed gateway (`VITE_COMMIO_API_BASE`) | Encrypts all traffic carrying credentials, recordings and transcripts. Local development runs the same components over `127.0.0.1` HTTP |
| REST APIs (JSON) | Frontend ↔ gateway route handlers; gateway ↔ FastAPI interview backend; gateway ↔ TIPS `POST /run-pipeline` | Stateless request/response exchange of session data, configuration, status and results; every stage of a long analysis is a separate, pollable request |
| Multipart form data | Recording and document uploads (video, CV, slides PDF) | Carries large binary media together with form fields (role, company, job description, analysis type) in one request |
| WebRTC (via Stream) | Live interview room: candidate browser ↔ AI interviewer agent | Real-time audio/video with low latency; signalling and NAT/media handling are provided by the media provider; the backend mints the JWT the browser uses to join |
| WebSockets | Live transcription stream (`/api/transcribe/live`): browser/agent PCM audio → backend ASR; provider custom events for vision metrics and transcripts inside the live call; development proxying of the presentation-analysis Streamlit apps | Full-duplex, low-latency streaming where request/response polling would be too slow; messages are JSON, audio frames are base64 PCM16 |
| JSON | All REST/WebSocket payloads, persisted artifacts (`transcript.json`, `speech_metrics.json`, `qa_pairs.json`, …) | Structured, language-neutral exchange format; Arabic is stored as readable UTF-8 text, not `\uXXXX` escapes |
| Polling (status reconciliation) | Recorded-session and TIPS progress | The client/backend polls session status; a stage is reported complete only when its output artifact exists on disk, so progress can never overtake reality |
| CORS | FastAPI and TIPS services | Browser cross-origin calls are restricted to the application's own origins (localhost development origins; the deployed gateway origin in production) |

**Security of communication.** Provider API keys and secrets exist only in
server-side environment configuration. The browser receives only short-lived
credentials: a one-hour JWT for joining a live call and single-use tokens for
realtime transcription. Uploaded media is validated by type and size before
processing (for example, presentation videos are capped at 500 MB and slides
PDFs at 200 MB; oversized uploads are rejected with HTTP 413 and the partial
file removed). Session identifiers accepted by file-backed endpoints are
validated against path traversal.

**Handling large media uploads.** Uploads are streamed to disk in chunks
rather than buffered in memory, with per-file byte limits enforced during the
stream. Ten-minute-class interview recordings are processed by splitting the
normalised candidate audio into overlapping transcription windows, so neither
the upload nor the transcription step holds an unbounded buffer. Long-running
analyses (ASR on CPU can take minutes) use extended route timeouts and are
triggered explicitly by the user, never as a side effect of opening a page.

**Error handling.** Failures are returned as structured JSON —
`{ "success": false, "error": { "code": …, "message": … } }` — with stable,
client-safe codes (for example `CANDIDATE_AUDIO_NOT_FOUND`, `FFMPEG_FAILED`,
`ASR_OUT_OF_MEMORY`) mapped to appropriate HTTP statuses. Python tracebacks
are logged server-side and never sent to the client. A failed or unavailable
service (gateway down, TIPS not running, missing provider key, unreadable
document) is reported to the user as an explicit error state for that stage;
the interface does not fall back to placeholder data.

**Reliability during interactive sessions.** Live sessions tolerate transient
media interruptions through the provider's WebRTC stack; vision metrics are
sent as independent custom events (a lost metric event does not break the
call), and coaching nudges are rate-limited (one per condition per 10 s) so
connection or metric hiccups cannot spam the user. Post-session analysis is
fully asynchronous and resumable: each stage's artifact persists
independently, so a session whose content analysis fails still yields its
speech analysis, and vice versa.

---

## 3.9 Intended Technologies and Tools

This section identifies the technologies, frameworks, libraries and tools
intended for building Commio — the overall technical stack. It names *what*
will be used and *why it is suitable*; the detailed selection and
justification of individual AI models is deferred to Section 4.5, and the
interactions described in Section 3.6 are implemented with the stack below.

### 3.9.1 Frontend Technologies

| Technology | Role in Commio | Why it is suitable |
| --- | --- | --- |
| React 19 + TypeScript | Builds every user-facing screen (landing, dashboard, live room, reports, organization portal) as reusable components with typed props and API payloads | Component model fits a dashboard/report-heavy product; TypeScript catches payload-shape errors (transcripts, metrics, reports) at compile time across dozens of screens and API contracts |
| Vite | Development server and production bundler for the frontend (port 5173); proxies `/api` to the gateway and the presentation-analysis apps in development | Fast cold start and hot reload are essential while iterating on media-heavy screens; production build is a static bundle |
| React Router | Client-side routing for all routes listed in Section 3.6.1, with lazy loading of the heaviest screens (live session, role-play) | Single-page navigation between ten-plus workspace areas without full page reloads; code-splitting keeps the initial bundle light |
| Tailwind CSS 3 + custom design-system CSS (`src/styles/`) | Utility styling layered over a token-based design system (CSS variables for colours, radii, shadows; light and dark themes) | Consistent visual design across personal and organization workspaces; theme tokens let one component serve both themes |
| Stream Video React SDK (`@stream-io/video-react-sdk`) | Camera/microphone preview, call controls and participant rendering in the live interview room | The live room needs production WebRTC UI behaviour (device handling, track publishing) without hand-rolling media plumbing |
| Lucide React icons, Sonner toasts | Iconography and transient user notifications | Recognisable, consistent icon set; standardised feedback for upload/analysis events |
| Browser MediaDevices / Web Speech APIs | Camera/microphone capture for recordings and live sessions; speech recognition and synthesis for the browser-based role-play loop | No installs required of the user; native capture feeds both live and recorded flows |

The frontend is responsible for capturing or uploading audio/video, presenting
session configuration, visualising scores and evidence timelines, and
rendering bilingual (English/Arabic) content with RTL-correct text blocks.
Score visualisation is implemented with the design system's own chart/bar
components rather than a charting library, keeping report rendering and
event-to-video seeking under the application's control. Media-heavy routes
(live session, role-play) are lazy-loaded so dashboards and reports stay fast.

### 3.9.2 Backend Technologies

| Technology | Role in Commio | Why it is suitable |
| --- | --- | --- |
| Python 3.12/3.13 | Language of both backend services and of every AI pipeline | The AI ecosystem (PyTorch, Transformers, Librosa, OpenCV, MediaPipe) is Python-first; one language runs ASR, vision, metrics and LLM orchestration |
| FastAPI + Uvicorn | The interview backend service (port 8000): recorded-session intake, ASR endpoints, live-session/token endpoints, role-play and interview dialogue, facial-analysis endpoint, organization APIs, presentation analysis | Async support for concurrent uploads and WebSocket transcription; automatic request validation via Pydantic; OpenAPI surface for gateway/client contracts |
| Pydantic v2 | Request/response schemas for all FastAPI endpoints | Typed contracts between gateway, backend and TIPS payloads; invalid payloads are rejected before processing |
| Next.js API gateway (port 3000) | Server-side route handlers the browser actually calls: document extraction, recorded-session orchestration, TIPS running and output mapping, CV-coverage computation, session speech reads, live-transcription token minting | Keeps provider keys and pipeline internals server-side; TypeScript end-to-end with the frontend; route handlers double as the anti-corruption layer between the browser's report model and the Python services' artifact formats |
| TIPS pipeline service (FastAPI, port 8002) | Long-lived content/behaviour analysis service: stage 0 timebase, stage 1 extraction, stage 2 Q&A segmentation, stage 3 behavioural metrics, stage 4+5 LLM scoring | Isolating the heavy, single-threaded pipeline in its own process lets the interactive backend stay responsive and lets the pipeline be run, replaced or scaled independently |
| `vision-agents` framework + plugins | Live interview agent runtime: joins the Stream call, runs the LLM/TTS/STT/turn-detection plugin chain and the vision processor | Provides the real-time agent plumbing (media edge, events, custom events back to the browser) that would otherwise have to be built from scratch |
| PyJWT, `python-multipart`, `python-dotenv` | Stream JWT minting, multipart upload parsing, environment configuration | Small, standard utilities for token issuance, large-file intake and secret/configuration management |
| `uv` / `pip` environments | Reproducible Python environments for both services (`setup:backend` script; locked dependencies) | The two services share one locked environment so pipeline libraries cannot be silently reverted by a re-sync |

The backend handles user-request routing through the gateway, authentication
tokens for live media, session and media intake, orchestration of the ASR,
vision and content components, score computation (deterministic metrics in
code; LLM interpretation only where Section 4.5.4 allows it), report
assembly, and persistence of every artifact the frontend reads.

### 3.9.3 Data Storage and Persistence

Commio's prototype does not use a relational database. Session state,
uploaded media and all analysis artifacts (transcripts, speech metrics,
behaviour metrics, Q&A pairs, relevance scores, scores timeline, reports)
are persisted as files — JSON/CSV/JSONL — under a fixed per-session cache
layout (`.tips-cache/sessions/<id>/…`, `.tips-cache/recordings/<id>…`).
This is deliberate for the prototype phase: pipeline stages are long-running
and artifact-producing, stage progress is reconciled from artifact existence,
and the layout makes every intermediate result inspectable and resumable
without a database server. Organization hiring data in the current build is
held in a seeded in-browser store, and organization applications/jobs are
served by the backend's file-backed store modules. Environment variables for
a hosted backend (Supabase URL/anon key) are provisioned in configuration,
but no hosted-database client is integrated in the prototype yet; migrating
the session/artifact store behind a database interface is future work and
does not change any interface in Section 3.6, because all consumers already
go through the gateway/backend endpoints rather than touching storage
directly.

### 3.9.4 AI and Machine Learning Technologies

This section lists the AI *frameworks and libraries* — the technology stack
that supports Commio's intelligent features. Which concrete models are
selected, how they work and why they were chosen is the subject of
Section 4.5.

| Technology | Purpose in Commio |
| --- | --- |
| PyTorch (+ Accelerate) | Inference runtime for the fine-tuned Whisper speech-recognition checkpoint in the FastAPI backend (CUDA `float16` / CPU `float32`) |
| Hugging Face Transformers | Loading and running the Whisper checkpoint (`AutoModelForSpeechSeq2Seq`); the checkpoint is swappable via `COMMIO_ASR_MODEL` without code changes |
| faster-whisper (CTranslate2) | Efficient Whisper inference inside the TIPS pipeline for candidate and interviewer tracks (`small` checkpoint by default, `int8` on CPU / `float16` on CUDA); shared as a process-wide singleton |
| Librosa | Audio feature extraction for prosody analysis: RMS energy and pitch tracking (`piptrack`) feeding pitch/energy/pause-density metrics |
| WebRTC VAD (`webrtcvad-wheels`) | Voice-activity detection on 20–30 ms frames; distinguishes speech from silence independently of transcript quality, grounding pause and spoken-duration measurements |
| OpenCV | Video decoding and frame processing; Haar-cascade face detection in the TIPS video stage; frame sampling and coordinate mapping |
| MediaPipe (Tasks API) | Face Landmarker model (`face_landmarker.task`): facial landmarks, blendshape coefficients and eye-landmark extraction for gaze/expression analysis, in VIDEO running mode with an IMAGE-mode fallback |
| Ultralytics YOLO (via `vision-agents-plugins-ultralytics`) | Real-time pose estimation in the live room (`yolo26n-pose.pt`): COCO keypoints driving posture and head-orientation indicators at 5 fps |
| NumPy / SciPy / pandas | Numeric feature computation, aggregation and CSV feature tables produced/consumed by the vision stages |
| FFmpeg (`imageio-ffmpeg`) | Audio normalisation to 16 kHz mono PCM WAV and media probing — the single, explicit media-conversion step before ASR |
| Groq client (OpenAI-compatible API) | Access to the hosted LLM that conducts live/role-play dialogue, scores answer relevance and competencies, and generates report feedback (model choice justified in Section 4.5.3) |
| Document parsers (`pypdf`, `pdf-parse`, `mammoth`) | Extracting text from PDF/DOCX/TXT CVs, job descriptions and slides for session context and JD/CV matching |

Together these support Commio's AI capabilities: speech recognition and
delivery analysis (Whisper + Librosa + VAD), facial/gaze/expression analysis
(MediaPipe + OpenCV), live posture analysis (YOLO), natural-language
understanding and feedback generation (LLM), and the deterministic metric
layer that combines them (Section 4.5.4). Traditional signal-processing
components (VAD, pitch tracking, Haar detection) are used where they are the
right tool; not every measurement requires a deep-learning model.

### 3.9.5 Development and Deployment Tools

| Tool | Purpose |
| --- | --- |
| Visual Studio Code | Primary development environment for the TypeScript and Python codebase |
| Git / GitHub | Version control and team collaboration for the frontend, gateway, backends and AI pipelines |
| Node.js + npm | Frontend/gateway toolchain (`npm run dev:all` starts frontend, gateway and both Python services together; `npm run build` type-checks and bundles) |
| Vite, Next.js dev servers | Local development servers for the frontend (5173) and API gateway (3000) |
| `uv` + Python venvs | Reproducible backend environments (`npm run setup:backend`, locked `uv.lock`) |
| FFmpeg (system + `imageio-ffmpeg`) | Required local media-processing dependency for audio extraction/normalisation |
| Pytest | Backend test suites (API routes, ASR integration against the real checkpoint, speech/facial pipelines, TIPS adapter) — run without a model for unit tests, with `COMMIO_RUN_ASR_TESTS=1` for real-model tests |
| Oxlint (`npm run lint`) | Fast linting of the TypeScript codebase |
| Postman (intended) | Manual testing/debugging of gateway and FastAPI REST endpoints during integration |
| Figma (intended) | Interface design and prototyping referenced by Section 4.7.2's design decisions |
| Streamlit (analysis utilities) | Standalone facial/presentation analysis apps used during development of the vision stages; proxied in development, not part of the end-user product surface |
| Docker (future) | Containerisation for deployment is planned; the current prototype runs as the four cooperating local services above, configured entirely through environment variables (`.env`) |

Deployment of the prototype is configured by environment variables:
`VITE_COMMIO_API_BASE` points the built frontend at the public gateway
origin, the gateway forwards to the FastAPI interview backend (8000) and the
TIPS service (8002), and provider credentials (`GROQ_API_KEY`,
`STREAM_API_KEY/SECRET`, `ELEVENLABS_API_KEY`) plus model/device settings
(`COMMIO_ASR_*`, `TIPS_DEVICE`, `GROQ_MODEL`) are supplied per environment.
No secret is committed to the repository.

---

## 4.5 AI Model Selection and Justification

Commio assesses communication multimodally: *what* the candidate says,
*how* they say it, and *how they present it visually* are measured by
different components and combined into one assessment. This section justifies
the selected model or technique for each task. The governing principle,
implemented throughout Commio, is that **every number that can be measured is
measured deterministically; models are only asked to interpret evidence,
never to invent it.** Speech metrics come from audio and transcript counts,
visual indicators from landmarks/keypoints, and only relevance, quality and
coaching narrative come from the language model.

### 4.5.1 Speech and Audio Processing Models

Commio has two distinct speech tasks: converting speech to text, and
analysing delivery. They use different components.

#### A. Speech recognition (speech-to-text)

Three ASR paths exist, each matched to its context; all are Whisper-family
models because of their multilingual coverage and timestamped output.

1. **Post-interview and recorded-session transcription (primary path):**
   `Seif-Eldeen-Sameh/whisper-medium-arabic-codeswitched`, a Whisper-medium
   fine-tune for Arabic–English code-switching, loaded once per backend
   process via Hugging Face Transformers/PyTorch. It transcribes only the
   *separated candidate track* (interviewer audio is deliberately ignored —
   it contains AI speech, not answers). Candidate audio is normalised to
   16 kHz mono PCM, then transcribed in overlapping 30-second windows (2 s
   overlap, merged by real timestamps). Segment timestamps come from the
   model's own timestamp tokens, never synthesised. Decoding guards handle
   observed failure modes: degenerate repeated phrases on silent tails are
   dropped, and timestamps are clamped to the true recording duration.
2. **TIPS content-pipeline transcription:** faster-whisper (CTranslate2)
   running the Whisper `small` checkpoint, `int8` on CPU (`float16` on CUDA),
   as a process-wide singleton shared by the candidate and interviewer
   passes. Live-interview transcripts, when available, are preferred over a
   second Whisper pass over the interviewer track.
3. **Live/in-room transcription:** a `LiveWhisperSTT` adapter feeds the same
   Arabic–English Whisper checkpoint inside the live agent, while the browser
   transcript path uses a realtime transcription service authorised by a
   single-use server-minted token, so no long-lived key reaches the browser.
   The selected ASR engine is switchable per session (`whisper` by default,
   with faster-whisper reported as an alternative engine at `/api/asr/status`).

**Why a code-switched Whisper fine-tune.** Commio's users answer in English,
in (Egyptian) Arabic, or mixed within one sentence — exactly the distribution
generic English-centric ASR handles worst. A medium-sized fine-tune on
Arabic–English code-switching targets that distribution directly while
remaining runnable on a single 3 GB-class checkpoint on CPU or GPU. Whisper's
segment timestamps are also load-bearing: every speech event, facial event
and report excerpt must seek to a precise moment in the recording.

**Alternatives considered.** Whisper large-v3 (higher accuracy headroom, but
multiple times the compute/memory and slower-than-real-time on CPU);
faster-whisper `small`/base multilingual checkpoints (fast and cheap — retained
for the TIPS pipeline — but weaker on Arabic code-switching);
wav2vec2/MMS-style CTC models (strong for single-language ASR, but no native
code-switch handling or segment timestamps); cloud speech-to-text APIs
(accurate, but per-minute cost, data-residency/privacy exposure for interview
recordings, and an external dependency for the core pipeline). Known
limitations of the selected model: hallucinated repetitions on near-silence
(mitigated by the decoder guards above), degraded accuracy on very noisy or
far-microphone audio (mitigated by VAD-based pause measurement, below), and
code-switch boundaries that occasionally need language context the transcript
alone does not carry.

#### B. Audio feature analysis (delivery measurement)

Delivery is analysed with signal processing and deterministic counting — not
a deep-learning model — because every quantity of interest is directly
measurable from the candidate audio and transcript:

| Measurement | Technique | Why it matters for communication assessment |
| --- | --- | --- |
| Speaking rate (WPM) | Timestamped word count ÷ VAD-detected spoken duration (overall and per-window pacing) | Too fast reads as rushed/unprepared; sustained slow/fast windows localise *where* pacing breaks down |
| Pauses & silence | WebRTC VAD on 20 ms frames (320 ms silence boundary) | Distinguishes productive pauses from hesitation; valid even where ASR is uncertain, unlike transcript-gap heuristics |
| Pitch & energy (prosody) | Librosa RMS energy + `piptrack` pitch; mean/variance and variability per segment | Monotone or strained delivery flattens emphasis; variability is a measurable proxy for expressive range |
| Filler words | Two-tier lexicon counted on the transcript: unambiguous fillers (`um`, `يعني`, …) always count; ambiguous words (`so`, `like`, `actually`, `طيب`) count **only** in hesitation position (clause/utterance boundary) | Counts hesitation without punishing ordinary grammar; the lexicon is configuration-overridable per deployment |
| Repetitions | Back-to-back repeated words/short phrases in the transcript | Self-repetition signals lost structure mid-answer |
| Language usage | Arabic-script vs Latin-script ratio (**labelled `estimated: true`** — a Unicode heuristic, not a language-ID model) plus code-switch transitions on the speech timeline | Makes code-switching itself visible in feedback instead of silently mishandling it |

These measurements feed *explainable findings* — observation → evidence →
impact → recommendation (for example, "frequent filler usage: 6 fillers,
12.9/min → filled pauses lengthen answers → replace fillers with a short
silent pause"). The LLM may phrase and prioritise these findings; it is never
asked to re-derive WPM, pause durations, filler counts or angles.

### 4.5.2 Computer Vision Models

Commio operates three vision paths — live (real-time), TIPS offline, and
dedicated facial analysis — because their latency/accuracy trade-offs differ.
Conflating them would misstate what each number means, so they are justified
separately.

| Analysis task | Selected model/technique | How it works | What it extracts | Limitations |
| --- | --- | --- | --- | --- |
| Live posture & presence | Ultralytics YOLO pose (`yolo26n-pose.pt`) via the vision-agents Ultralytics processor, 5 fps, `imgsz=320`, confidence ≥ 0.15 | Single-shot detection of 17 COCO body keypoints per frame | Posture score from shoulder tilt, torso uprightness and head position relative to shoulders; face-presence flag | Webcam frames are low-resolution and motion-blurred; a low confidence threshold is used deliberately so weak-but-plausible keypoints produce metrics instead of none. Framing (person too far/off-camera) remains the dominant failure mode |
| Live eye-contact proxy | Derived from the same YOLO keypoints (ear-visibility asymmetry + nose offset between the eyes) | Head rotation makes one ear enter the view; the nose shifts off the eye-line centre. These two signals are combined into a 0–100 score | A head-orientation proxy for eye contact, streamed to the browser once per second with rate-limited nudges | YOLO cannot track eyeball direction; this measures *head* orientation, and is reported as such. It complements, and does not replace, landmark-based gaze (below) |
| Offline face detection (TIPS) | OpenCV Haar cascade (`haarcascade_frontalface_default`) on frames sampled every 10th frame at 0.5× scale | Viola–Jones cascade over grayscale frames; bounding boxes mapped back to full resolution | Face bounding box, face-presence ratio; crude head-pose (yaw/pitch from face-centre offset) and gaze offset | Haar cascades are fast and dependency-light but inaccurate for pose beyond frontal views — acceptable for presence/head-motion features, not for gaze. This is why the dedicated facial path (next rows) exists |
| Facial landmarks & blendshapes | MediaPipe Face Landmarker (`face_landmarker.task`, Tasks API, VIDEO mode with IMAGE-mode fallback per frame) | A learned face-mesh model returns dense landmarks plus 52 blendshape coefficients per detected face | Landmark geometry (eye contours, brows, mouth), blendshape activations, face-detection rate, brightness/quality signals | Requires a reasonably frontal, lit face; missed detections are surfaced as coverage percentages, never interpolated into invented values |
| Eye/gaze analysis | Deterministic derivation over Face Landmarker output: normalised eye-opening ratios from eyelid-contour landmarks, plus a yaw-compensation gaze classifier built for Commio | Eye opening = eyelid-contour distances normalised by eye width; gaze state (`CAMERA` / `LOOK_AWAY_<direction>`) compensates head yaw so looking-around is not confused with turning the head | Eye-contact percentage over *classifiable* frames, look-away events with direction and duration, blink events | Gaze from a single webcam is an estimate: extreme angles, glasses glare and occlusion degrade it (reported via classifiable-coverage %). No claim of true 3D gaze tracking is made |
| Facial expression activity | Rule-based summarisation of blendshape-derived signals (smile and brow-raise activity), explicitly **not** an emotion classifier | Continuous activity signals are thresholded into events (≥ 0.15 s, ≤ 0.12 s gaps merged) with peak values | Smile/brow-raise event counts and durations; an expressiveness mean | Blendshape activity is a *movement* signal, not emotion, intent or interview quality — the report layer states this verbatim. FER-style emotion models were rejected for this reason (see alternatives) |
| Gesture analysis | Not modelled beyond the pose keypoints above | — | — | Hand/gesture recognition is out of scope for the current prototype; the pose keypoints that would support it are captured in the live path, and gesture analysis is future work rather than a claimed feature |

**Alternatives considered.** MediaPipe Pose / MoveNet for body pose (accurate
landmarks but a second runtime beside YOLO, and weaker under the live
5 fps/320 px budget); dlib 68-point landmarks (mature, but CPU-heavy per
frame inside a live loop and no blendshapes); OpenCV DNN face-mesh models
(extra model-management burden over the packaged MediaPipe task file); and
dedicated facial-expression-recognition networks (rejected on validity
grounds: inferring emotions/intent from faces in an interview-assessment
context overclaims what the signal supports, whereas blendshape *activity*
stays descriptive and defensible). **General limitations** of all video-based
analysis are acknowledged in reporting: lighting (dark/backlit frames lower
detection rates), camera positioning (low/high/off-axis cameras bias pose and
gaze estimates), and occlusion (hands, hair, headsets) reduce coverage —
which is why every visual metric is accompanied by its coverage/detection
rate.

### 4.5.3 Natural Language Processing Models

NLP is responsible for the *content* side: not how the candidate sounds or
looks, but whether the answer addresses the question, is developed, is
coherent, and what to improve. Commio uses one hosted LLM —
**`openai/gpt-oss-120b` via Groq's OpenAI-compatible API** (configurable via
`GROQ_MODEL`) — in three strictly separated roles:

1. **Live interviewer and role-play counterpart.** The vision-agent's LLM
   plugin (temperature-governed, instructed to ask one question at a time,
   react to the last answer, evaluate behavioural answers against STAR, and
   reply in the candidate's language) conducts the dialogue. Role-play uses
   the same endpoint to create scenarios and run/confine turns to them.
2. **Per-answer content scoring (TIPS Stage 4+5).** For each detected Q&A
   pair, the model judges relevance of the answer to the question and to the
   job description, with matched keywords and a justification; it then
   scores five competencies (technical depth, system design, production
   experience, communication clarity, problem-solving) and aggregates an
   incremental and final verdict. Scoring runs at temperature 0 with
   JSON-constrained output; raw values are normalised (e.g. 0–10 scales
   coerced to 0–1, verdict labels canonicalised) before they can reach a
   report, and a run that scored nothing fails explicitly instead of
   producing a confident verdict.
3. **Post-session report generation.** The measured speech/vision evidence
   and the transcript are supplied to the model, which returns the strict
   report schema (overall score, six KPI scores, summary, strengths,
   improvements, coaching recommendations, per-question analysis with STAR
   breakdown). It is instructed to base every observation on the supplied
   evidence and to invent no questions, answers or body-language events. If
   the LLM call fails, a deterministic fallback derives the reportable KPIs
   from the measured scores alone and leaves content fields empty rather
   than fabricating them.

**What the NLP layer evaluates:** answer relevance (does it address the
question?), JD relevance (does it evidence the role's requirements?),
quality/development (is it substantiated?), coherence (do the ideas connect,
STAR completeness for behavioural answers?), and language clarity — followed
by concrete, per-answer feedback. **Multilinguality:** the model is prompted
with the session language and instructed to reply in the candidate's language
(Arabic input → Arabic reply); the ASR layer (4.5.1) supplies the mixed
Arabic–English transcript it reasons over, and no translation step is imposed
on the candidate's words. **CV coverage is deliberately not an LLM task:** a
conservative deterministic matcher in the gateway decides which CV items the
candidate actually raised (candidate answers only count as evidence; generic
field vocabulary cannot mark an item "discussed"; unjudgeable items are
reported separately as `not_judged`), because a false "covered" would hide
exactly the gap the report exists to surface.

**Alternatives considered.** Local open-weight models via Ollama (the
previous implementation — replaced because it required multi-GB local
downloads and a separate serving process for worse JSON reliability and
latency); smaller/faster Groq-hosted models (lower cost per call, but weaker
Arabic handling and scoring consistency); other hosted frontier APIs
(strong reasoning, but higher cost/latency-per-scored-answer and another
vendor dependency; the vision-agents plugin set keeps Gemini/Anthropic/OpenAI
adapters available should a future A/B evaluation justify switching);
embedding-only relevance scoring over the JD (cheap and deterministic, but
blind to nuance, STAR structure and follow-up appropriateness — retained only
as the keyword evidence inside the LLM's justification). The hosted GPU
endpoint was selected for scoring reliability (JSON mode, temperature-0
determinism), multilingual competence, and zero model-hosting burden on the
team's machines.

### 4.5.4 Model Integration and Multimodal Analysis

Commio's assessment is multimodal by design: speech-to-text alone cannot see
hesitation or posture, vision alone cannot judge relevance, and text alone
cannot hear pacing. The pipeline therefore processes each modality
independently and fuses only *measured evidence*:

```
Audio/Video input (live call recording or uploaded session)
        │
        ├── Audio analysis ── Whisper ASR → transcript
        │                     VAD + Librosa + transcript counts
        │                     → WPM, pauses, pitch/energy, fillers,
        │                       repetitions, pacing, language usage
        │
        ├── Visual analysis ─ YOLO pose (live) / Haar + MediaPipe
        │                     landmarks, blendshapes, gaze, expressions
        │                     → posture, eye-contact %, face presence,
        │                       look-away/blink/smile/brow events
        │
        └── Content analysis  Q&A segmentation → LLM relevance vs
                              question & JD, competency scores, verdict
                              + deterministic CV-coverage matcher
        │
        ▼
Evidence layer (measured values only; LLM may interpret, never re-derive)
        │
        ▼
Scoring & report — overall + KPI/category scores, per-question analysis,
timeline events merged onto the recording, strengths / improvements /
personalised coaching
```

**How integration works.** Each component writes its own artifact
(`transcript.json`, `speech_metrics.json`, `speech_timeline.json`,
`candidate_behavior_metrics.json`, `qa_pairs.json`, `relevance_scores.json`,
`candidate_score_timeline.json`, facial CSV summaries). The unified-analysis
step assembles one object per session — speech findings, visual summary,
content summary and an explicit *evidence layer* listing every measured
value the downstream interpretation rests on (with heuristic fields such as
the language ratio flagged as estimated). Speech, visual and content events
are flattened onto one seekable timeline, so a pause, a filler, a look-away
and a low-relevance answer can be inspected at the same recording moment.
Scoring is layered accordingly: deterministic sub-scores (delivery score from
pace/filler/pause components; relevance 0–1 normalised per answer) are
computed in code; the LLM then produces the holistic 1.0–10.0 KPIs and
narrative strictly over that evidence, under a fixed JSON schema, with a
deterministic fallback if the call fails.

**Handling missing or unreliable inputs.** Modalities are independent by
construction: speech analysis needs only the candidate audio track, so a
session whose content (TIPS) analysis fails still yields a transcript and
speech-delivery report, and vice versa. Unavailable layers are flagged
(`available: false` with a reason) in the unified object and their report
panels hide themselves instead of rendering empty cards or averages over no
data; visual percentages are computed only over classifiable/detected frames
and reported with coverage; a missing CV writes an explicit
`available: false` coverage result so progress accounting never stalls.
This fail-soft, flag-don't-fabricate behaviour is what makes the fused
assessment trustworthy enough to act on.

**Why multimodal.** Each modality answers a different coaching question —
content (was the answer relevant and developed?), delivery (was it spoken
clearly and at a sustainable pace?), presence (posture, gaze, expressiveness)
— and weaknesses in one are frequently invisible in another (a relevant
answer rushed at 190 WPM with constant fillers; a fluent answer that never
addresses the question). Fusing measured evidence across modalities, rather
than letting any single model grade the whole recording, keeps each score
explainable: every number in the report traces to a measurement, a transcript
line, or a named model judgement over supplied evidence.

**Model comparison summary.**

| Task | Selected | Principal alternatives | Accuracy on target data | Speed / cost | EN+AR support | Compute | Suitability for Commio |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ASR (recorded/post-session) | Whisper-medium Arabic-codeswitched fine-tune | Whisper large-v3; faster-whisper small; wav2vec2/MMS; cloud STT | High on AR–EN code-switching; medium tier overall | One 3 GB checkpoint; CPU minutes / GPU faster; no per-minute fee | Native, incl. code-switching | CPU or single GPU | **Selected:** matches the user population; timestamps; self-hostable |
| ASR (TIPS pipeline) | faster-whisper `small` (CTranslate2) | Same Whisper fine-tune; cloud STT | Adequate for EN-dominant pipeline passes; live transcript preferred when present | Fastest local option (`int8`) | Multilingual Whisper coverage | CPU-friendly | **Selected for pipeline role:** speed within the multi-stage batch job |
| Delivery features | Librosa + WebRTC VAD + transcript counting | End-to-end prosody/emotion nets | Exact for the measured quantities (no model error) | Cheap, streaming-friendly | Language-neutral; filler lexicon covers EN + Egyptian Arabic | CPU | **Selected:** measurements, not judgements; independently valid where ASR is weak |
| Live pose/presence | YOLO26n-pose (Ultralytics) | MediaPipe Pose; MoveNet | Good keypoints at 320 px/5 fps on webcam input | Real-time on CPU/GPU | Language-neutral | Low | **Selected:** single runtime inside the live agent; honest proxy limits documented |
| Face landmarks/blendshapes/gaze | MediaPipe Face Landmarker + deterministic gaze derivation | dlib 68-pt; OpenCV DNN mesh | Dense landmarks + blendshapes; gaze over classifiable frames with coverage reported | Fast per frame; packaged task model | Language-neutral | CPU | **Selected:** landmarks, blendshapes and eye geometry in one model; no emotion overclaim |
| Content scoring & report | `gpt-oss-120b` via Groq (JSON mode) | Local Ollama models; other hosted APIs; embedding-only relevance | Strong relevance/STAR judgement; normalised outputs | Hosted latency; per-call cost, no local hosting | Strong EN/AR; replies in candidate's language | Hosted | **Selected:** reliable structured scoring/feedback without self-hosting; deterministic fallbacks guard failures |

---

## 4.7 Proposed System Prototype

### 4.7.1 Prototype Overview

The Commio prototype is a **partially implemented, functional proof of
concept**: a working multi-service web application (not a static mock-up) in
which the core user journeys — authentication, session setup, live and
recorded interview practice, AI analysis and reporting — execute against the
real ASR, vision and LLM components described in Section 4.5. It is used by
two kinds of users: **personal candidates** practising interviews, role-play
and presentations, and **organizations** running a hiring workspace
(posting jobs, screening applications, interviewing candidates). Supporting
analysis utilities (Streamlit facial/presentation apps) exist for developing
the vision stages but are not end-user product surfaces.

The prototype demonstrates six main capabilities:

1. **User authentication** for personal and organization accounts, plus
   tokenised candidate entry links for organization interviews/applications.
2. **Interactive interview and role-play sessions** — a live AI interviewer
   in a WebRTC room, a browser-based role-play loop, and recorded-session
   intake with CV/job-description context.
3. **Audio/video recording and uploading**, including live capture, file
   upload, and presentation-video upload.
4. **AI-powered multimodal analysis** — speech recognition and delivery
   metrics, facial/gaze/expression and posture analysis, and LLM content
   scoring over the job description (Section 4.5.4).
5. **Performance scoring and visualisation** — live indicators during
   sessions; overall/KPI/per-question scores, evidence timelines and
   deep-dive analyses afterwards.
6. **Detailed reports and personalised coaching** — strengths, improvements,
   per-answer feedback, learning plan, exercises and progress tracking.

**Implementation status.** Implemented and exercisable end-to-end: personal
and organization sign-in/registration flows, dashboard and workspace
navigation, recorded-interview intake and staged analysis with progress
polling, live interview room (subject to provider credentials), role-play,
presentation analysis, speech/facial/content reports with seekable evidence
timelines, and the organization portal's jobs/applications/interviews flow.
Proposed or partial: full Arabic RTL mirroring of the interface chrome
(Arabic content already renders correctly), relational-database persistence
(file/JSON store today, Section 3.9.3), containerised deployment, gesture
analysis beyond pose keypoints, and hosted organization data (the current
organization workspace partly runs on a seeded in-browser store and resets
on reload, as documented in the project README).

### 4.7.2 Prototype Design

**Design philosophy.** Commio presents as a professional coaching product:
calm, evidence-first dashboards in which scores are always accompanied by
the recording moment and measurement behind them. The interface prioritises
one clear next action per screen (start practice, run analysis, open report)
and reserves visual emphasis for AI-generated insight (evidence events,
coaching nudges, KPI highlights).

**Colour palette and typography.** The design system is token-based (CSS
variables consumed by Tailwind theme extensions): a light theme on a pale
blue-grey background (`#f4f9fc`) with deep navy-teal ink (`#102d3d`), and a
dark theme (`#0d171d`) with teal radial accents, semantic positive/negative/
warning/info tokens, and consistent border radii and elevated/modal shadows.
Typography is Inter (system fallbacks) throughout, giving dense numeric
tables, transcripts and report prose a single, highly legible voice; visual
hierarchy is carried by card surfaces, KPI tiles and section headings rather
than decorative type.

**Layout and navigation.** The personal workspace uses a persistent sidebar
(Dashboard, Interview, Role-Play, Presentation, deep-dive analyses, Plan,
Exercises, Progress, Coaching, Profile, Settings); the organization portal
has its own sub-navigation (dashboard, jobs, applications, interviews,
calibration, analytics, settings). Dashboards organise content as KPI/stat
cards first, then recent sessions and quick actions; report pages lead with
the overall score and KPI row, followed by tabbed evidence views. Every
screen follows the same content rhythm so navigation is learned once.

**User experience.** Workflows are linearised around the session lifecycle
(Section 4.7.3): configure → capture → process (visible per-stage progress)
→ report → deep-dive/coaching. Analysis of recorded sessions is explicitly
user-triggered and progress is reconciled from real artifacts, so the UI
never claims a stage is finished before its output exists. Errors are shown
in place with a retry path; missing analyses result in hidden panels, not
empty placeholders. The layout is responsive (desktop-first for webcam
practice, reflowing for mobile dashboards/reports).

**Language support.** Session-level language support is complete in the
prototype: Arabic–English ASR, an interviewer/role-play counterpart that
replies in the candidate's language, Arabic filler/language metrics, and
UTF-8 Arabic transcripts/reports. The Settings language preference includes
Arabic; full RTL mirroring of the application chrome is the remaining
proposed piece (Section 3.6.1) and is called out here rather than implied
as done.

### 4.7.3 Main Interface Screens and Workflows

The prototype is organised around the candidate's journey. Each screen below
is shown with a screenshot placeholder (route included for recapture), its
purpose, the main user actions, and the next step in the workflow.

**1. Landing Page (`/`)**

*[Insert screenshot — Figure 4.1: Commio Landing Page]*

The landing page introduces Commio's capabilities (AI interviews, role-play,
presentation coaching, multimodal feedback) and routes visitors into the
product. Actions: explore features, view pricing, sign in, or register
(personal or organization). Next step: Authentication (step 2).

**2. Authentication (`/signin`, `/personal-register`, `/register-org`)**

*[Insert screenshot — Figure 4.2: Commio Sign-In]*

Sign-in and registration screens establish the account type. A candidate
registers a personal account and enters the personal workspace; an
organization registers an organization account and enters the Organization
Portal. Next step: Main Dashboard (step 3) or the organization dashboard.

**3. Main Dashboard (`/dashboard`)**

*[Insert screenshot — Figure 4.3: Commio Main Dashboard]*

The dashboard summarises previous sessions and scores, shows progress, and
offers one-click entry to each practice mode (live/recorded interview,
role-play, presentation) and to the deep-dive analyses. Actions: start a new
session, reopen a report, open Progress/Coaching. Next step: Session Setup
(step 4).

**4. Session Setup (`/personal-interview`)**

*[Insert screenshot — Figure 4.4: Interview Session Setup]*

The candidate defines the practice context: target role, company, interview
type and difficulty, plus CV and job-description uploads that ground both
the interviewer's questions and the content scoring. Actions: fill the
context, upload documents, choose recorded or live mode, start. Next step:
Recording Interface (step 5) or, for recorded mode, the analysis-progress
view.

**5. Recording Interface — Live Room (`/live-session`) and Recorded Intake**

*[Insert screenshot — Figure 4.5: Live Interview Room]*

In the live room the candidate sees their camera preview beside the AI
interviewer, with a live transcript and real-time posture/eye-contact
indicators and coaching nudges ("look at the camera", "sit up straight").
Answers are spoken; the agent transcribes, reacts and asks the next question
in the candidate's language. In recorded mode the candidate instead uploads
a session video, after which the interface shows per-stage analysis progress
(transcription → question detection → behaviour analysis → CV/JD matching →
report). Actions: allow camera/microphone, answer, end session / upload,
monitor or retry stages. Next step: Analysis Results (step 6).

**6. Analysis Results — Post-Interview Report**

*[Insert screenshot — Figure 4.6: Post-Interview Results Dashboard]*

The report leads with the overall score and the six KPI scores
(communication, body language, content, structure, presence, technical
relevance), followed by strengths, improvements, coaching recommendations
and per-question analysis (scores per answer, STAR breakdown, body-language
observation, AI feedback). The Transcript and Speech Delivery views show the
timestamped transcript and measured delivery metrics, and every evidence
event seeks the recording to that moment. Actions: review scores, open a
question, click an event/transcript line to replay it, run speech analysis
if not yet run. Next step: Detailed Report and Coaching (step 7) and the
deep-dive analyses (`/voice-analysis`, `/body-language-analysis`,
`/face-analysis`, `/speech-analysis`, `/content-analysis`).

**7. Detailed Report and Coaching (`/progress`, `/coaching`, `/plan`, `/exercises`)**

*[Insert screenshot — Figure 4.7: Coaching and Progress]*

Detailed views turn one session's evidence into a development path: category
deep-dives (voice, body language, face, speech, content) for specialists,
and the learning workspace — progress trends, a learning plan, exercises and
coaching recommendations derived from recurring findings across sessions.
Actions: inspect evidence by category, follow the plan, practise exercises,
retake a session. This closes the loop back to the Dashboard (step 3).

**Additional prototype surfaces.** Two further areas share the same design
system and reporting patterns: the **Presentation** practice flow
(`/presentation`, upload video/slides → body-language and content & slides
reports with overview/key-moments/coaching tabs), and the **Organization
Portal** (`/org/*`, jobs → applications with AI CV scoring → tokenised
candidate interviews/public applications at `/join/<job-id>` → candidate
reports, calibration and hiring analytics), which exercises the same live
room and analysis pipeline from the employer's side.
