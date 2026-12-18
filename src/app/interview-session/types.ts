import type { SessionTelemetry } from '@/lib/video-analysis';

export interface LiveBodyLanguageMetrics {
  postureScore: number;
  eyeContactScore: number;
  confidenceScore: number;
  engagementScore: number;
  faceVisible: boolean;
  faceConfidence: number;
  /** Mean frame luma, 0..1. Used only for subtle guidance (dim lighting). */
  luma: number;
}

export type SessionState = 'setup' | 'processing' | 'live' | 'complete';

export type InputMode = 'live' | 'recorded';

export type InterviewType = 'behavioral' | 'technical' | 'mixed' | 'system-design';

export type Difficulty = 'beginner' | 'intermediate' | 'advanced';

export type InterviewFocus =
  'communication' | 'technical' | 'star' | 'leadership' | 'role-specific';

export type AIState = 'listening' | 'transcribing' | 'processing' | 'preparing_followup';

/**
 * Speech engine chosen for a session.
 *
 * - `whisper` — the backend's Arabic-English Whisper checkpoint (torch).
 * - `faster-whisper` — the CTranslate2 int8 build of the same fine-tune.
 * - `elevenlabs` — ElevenLabs Scribe v2 Realtime, live-only.
 */
export type AsrEngine = 'whisper' | 'faster-whisper' | 'faster-whisper-commio' | 'elevenlabs';

export const ASR_ENGINE_LABELS: Record<AsrEngine, string> = {
  whisper: 'Local Whisper',
  'faster-whisper': 'Faster Whisper (CTranslate2)',
  'faster-whisper-commio': 'Commio fine-tune (Batched CTranslate2)',
  elevenlabs: 'ElevenLabs Cloud',
};

export const ASR_ENGINE_DESCRIPTIONS: Record<AsrEngine, string> = {
  whisper: 'Runs locally with the Arabic-English code-switched Whisper model.',
  'faster-whisper': 'CTranslate2 int8 build of the same fine-tune. Faster on CPU and lower VRAM.',
  'faster-whisper-commio':
    'Arabic-English fine-tune converted to CTranslate2 and run with batched inference.',
  elevenlabs:
    'ElevenLabs Scribe v2 Realtime. Cloud-hosted, low-latency transcription with VAD. Requires an ElevenLabs API key.',
};

/** Engines available for uploaded recorded interviews. */
export const UPLOAD_ASR_ENGINES: AsrEngine[] = ['whisper', 'faster-whisper', 'faster-whisper-commio'];
/** Engines available for live sessions. */
export const LIVE_ASR_ENGINES: AsrEngine[] = ['elevenlabs'];

/** Engine ids the FastAPI backend understands. */
export type BackendAsrEngine = 'whisper' | 'faster-whisper' | 'faster-whisper-commio' | 'elevenlabs';

/**
 * Map a UI engine choice onto the backend's engine id.
 *
 * The backend registry uses `whisper` for the torch build, `faster-whisper`
 * for the CTranslate2 build, and `elevenlabs` for live sessions only.
 */
export function toBackendAsrEngine(engine: AsrEngine | undefined): BackendAsrEngine {
  return engine === 'elevenlabs'
    ? 'elevenlabs'
    : engine === 'faster-whisper'
      ? 'faster-whisper'
      : engine === 'faster-whisper-commio'
        ? 'faster-whisper-commio'
        : 'whisper';
}

export interface UploadedDocument {
  name: string;
  size: number;
  type: string;
  text?: string;
  file?: File;
}

export interface PracticeSession {
  id: string;
  targetRole: string;
  company: string;
  jobDescription: UploadedDocument | null;
  cv: UploadedDocument | null;
  interviewType: InterviewType;
  questionCount: number;
  difficulty: Difficulty;
  interviewFocus: InterviewFocus[];
  inputMode: InputMode;
  /** Speech engine for both the live caption and the stored transcript. */
  asrEngine: AsrEngine;
  videoFile?: File | null;
  videoFileName?: string;
  recordedVideoUrl?: string;
  telemetry?: SessionTelemetry;
  organizationToken?: string;
  organizationInterviewId?: string;
  /** Evaluation rubric configured by the organization for this interview. */
  evaluationCriteria?: { name: string; weight: number; description?: string }[];
}

export interface StarBreakdown {
  situation: boolean;
  task: boolean;
  action: boolean;
  result: boolean;
}

export interface GrammarCorrection {
  original: string;
  suggestion: string;
  explanation: string;
}

export interface GrammarFeedback {
  summary: string;
  corrections: GrammarCorrection[];
  polishedAnswer: string;
}

export interface QuestionResult {
  id: string;
  question: string;
  category: string;
  timestampSeconds: number;
  durationSeconds: number;
  candidateAnswer: string;
  communicationScore: number;
  contentScore: number;
  technicalRelevanceScore: number;
  bodyLanguageObservation: string;
  aiFeedback: string;
  starBreakdown?: StarBreakdown;
  grammarFeedback?: GrammarFeedback;
}

export interface TimelineEvent {
  id: string;
  timestampSeconds: number;
  timeLabel: string;
  type:
    | 'confidence_dip'
    | 'long_pause'
    | 'filler_spike'
    | 'pacing_increase'
    | 'eye_contact_drop'
    | 'strong_answer'
    | 'star_issue'
    // Measured by the speech recognition layer.
    | 'repetition'
    | 'code_switch';
  title: string;
  description: string;
  badgeType: 'positive' | 'warning' | 'negative' | 'info';
  questionId?: string;
}

export const INTERVIEW_TYPE_LABELS: Record<InterviewType, string> = {
  behavioral: 'Behavioral',
  technical: 'Technical',
  mixed: 'Mixed',
  'system-design': 'System design',
};

export const DIFFICULTY_LABELS: Record<Difficulty, string> = {
  beginner: 'Easy',
  intermediate: 'Medium',
  advanced: 'Hard',
};

export const FOCUS_LABELS: Record<InterviewFocus, string> = {
  communication: 'Communication',
  technical: 'Technical knowledge',
  star: 'STAR structure',
  leadership: 'Leadership',
  'role-specific': 'Role-specific skills',
};
