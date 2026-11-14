import { PracticeSession, QuestionResult } from '@/app/interview-session/types';
import type {
  AnalysisResponse,
  AnalysisResult,
  SessionStatus,
  TipsVerdictInfo,
} from '@/lib/tips-runner/types';

export type { AnalysisResponse, AnalysisResult, SessionStatus, TipsVerdictInfo };

const BACKEND_BASE_URL = process.env.NEXT_PUBLIC_BACKEND_URL || 'http://localhost:8000';

export interface SessionSummaryPayload {
  posture_score: number;
  eye_contact_score: number;
  speech_pace_score: number;
  filler_word_count: number;
  transcript: string[];
  telemetry_samples?: Array<{
    timestamp: number;
    eye_contact_score: number;
    posture_score: number;
    face_visible: boolean;
  }>;
  duration_minutes: number;
  target_role?: string;
  company?: string;
  interview_type?: string;
  difficulty?: string;
}

export interface BackendSessionSummaryResponse {
  overall_score: number;
  kpi_scores: {
    communication: number;
    body_language: number;
    content: number;
    structure: number;
    presence: number;
    technical_relevance: number;
    eye_contact?: number;
  };
  summary: string;
  strengths: string[];
  improvements: string[];
  coaching_recommendations: string[];
  questions_analysis?: QuestionResult[];
}

export async function fetchStreamToken(
  userId: string
): Promise<{ token: string; api_key: string }> {
  try {
    const res = await fetch(`${BACKEND_BASE_URL}/api/token`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ user_id: userId }),
    });

    if (!res.ok) {
      throw new Error(`Token API failed with status ${res.status}`);
    }

    return await res.json();
  } catch (error) {
    console.warn('Backend server unavailable, returning demo WebRTC token fallback:', error);
    return { token: 'demo_token', api_key: 'demo_key' };
  }
}

export async function startAISession(
  session: PracticeSession
): Promise<{ status: string; agent_id?: string }> {
  try {
    const res = await fetch(`${BACKEND_BASE_URL}/api/start-session`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        call_id: session.id,
        target_role: session.targetRole,
        company: session.company,
        interview_type: session.interviewType,
        difficulty: session.difficulty,
        question_count: session.questionCount,
        job_description_text: session.jobDescription?.name || '',
        cv_text: session.cv?.name || '',
        interview_focus: session.interviewFocus,
      }),
    });

    if (!res.ok) {
      throw new Error(`Start session failed with status ${res.status}`);
    }

    return await res.json();
  } catch (error) {
    console.warn('Backend server unavailable, running local AI agent simulation:', error);
    return { status: 'simulated', agent_id: 'simulated_commio_agent' };
  }
}

export async function fetchSessionSummary(
  payload: SessionSummaryPayload
): Promise<BackendSessionSummaryResponse> {
  try {
    const res = await fetch(`${BACKEND_BASE_URL}/api/session/summary`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      throw new Error(`Session summary API failed with status ${res.status}`);
    }

    const data = await res.json();
    return data.summary;
  } catch (error) {
    console.warn('Backend summary unavailable, returning dynamic fallback analysis:', error);
    const bodyLanguageScore =
      Math.round(((payload.posture_score + payload.eye_contact_score) / 2 / 10) * 10) / 10;
    const communicationScore = Math.max(
      1,
      Math.min(10, Math.round((payload.speech_pace_score / 100) * 10 * 10) / 10)
    );
    return {
      overall_score: Math.round(((bodyLanguageScore + communicationScore) / 2) * 10) / 10,
      kpi_scores: {
        communication: communicationScore,
        body_language: bodyLanguageScore,
        content: 0,
        structure: 0,
        presence: bodyLanguageScore,
        technical_relevance: 1,
      },
      summary: `Live analysis captured ${payload.transcript.length} transcript segments with an average eye-contact score of ${payload.eye_contact_score}% and posture score of ${payload.posture_score}%.`,
      strengths: [
        `Average eye contact: ${payload.eye_contact_score}%`,
        `Average posture: ${payload.posture_score}%`,
        `Speech pace: ${payload.speech_pace_score} words per minute`,
      ],
      improvements: [
        payload.eye_contact_score < 70
          ? 'Maintain camera gaze more consistently'
          : 'Continue maintaining direct camera gaze',
        payload.posture_score < 70
          ? 'Sit upright and keep shoulders squared'
          : 'Continue maintaining stable posture',
      ],
      coaching_recommendations: [
        `${payload.filler_word_count} filler words detected; pause briefly instead of filling silence`,
        'Review transcript segments alongside the recording to refine answer structure',
      ],
    };
  }
}

// ─── TIPS session analysis API ───────────────────────────────────────────

export interface RecordingUploadResult {
  sessionId: string;
  recordingPath: string;
  candidateAudioPath: string;
  interviewerAudioPath: string;
  jdPath?: string;
  cvPath?: string;
  transcriptPath?: string;
  fileSize: number;
  duration: string;
}

export interface StartAnalysisRequest {
  sessionId: string;
  recordingPath?: string;
  candidateAudioPath?: string;
  interviewerAudioPath?: string;
  jdPath?: string;
  cvPath?: string;
  transcriptPath?: string;
  outputDir?: string;
}

/**
 * Live conversation, in the shape the analysis pipeline expects: session-relative
 * seconds, split by speaker. There is no interviewer audio in a live session, so
 * this is the only source of the questions the candidate actually answered.
 */
export interface LiveTranscriptPayload {
  interviewer: Array<{ start_sec: number; end_sec: number; text: string }>;
  candidate: Array<{ start_sec: number; end_sec: number; text: string }>;
}

export interface UploadRecordingContext {
  transcript?: LiveTranscriptPayload;
  cvText?: string;
}

export async function uploadRecording(
  sessionId: string,
  file: File,
  jobDescription?: string,
  context?: UploadRecordingContext
): Promise<RecordingUploadResult> {
  const formData = new FormData();
  formData.append('file', file);
  formData.append('sessionId', sessionId);
  if (jobDescription) formData.append('jobDescription', jobDescription);
  if (context?.cvText) formData.append('cvText', context.cvText);
  if (context?.transcript) formData.append('transcript', JSON.stringify(context.transcript));

  const res = await fetch('/api/session/upload-recording', {
    method: 'POST',
    body: formData,
  });

  const data = await res.json();
  if (!res.ok) {
    const msg = data?.error?.message || 'Failed to upload recording';
    throw new Error(msg);
  }
  return data as RecordingUploadResult;
}

export async function startSessionAnalysis(
  sessionId: string,
  opts?: Omit<StartAnalysisRequest, 'sessionId'>
): Promise<AnalysisResponse> {
  const res = await fetch('/api/session/analyze', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ sessionId, ...(opts ?? {}) }),
  });

  const data = await res.json();
  if (!res.ok) {
    const msg = data?.error?.message || 'Failed to start analysis';
    throw new Error(msg);
  }
  return data as AnalysisResponse;
}

export async function getSessionAnalysis(sessionId: string): Promise<AnalysisResponse> {
  const res = await fetch(`/api/session/analyze?sessionId=${encodeURIComponent(sessionId)}`);

  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    if (res.status === 404) {
      // Not an error by itself: the recording can still be uploading, so the
      // session does not exist yet. `sessionMissing` lets the caller tell this
      // apart from a session that exists and is genuinely still processing.
      return { sessionId, status: 'pending', sessionMissing: true };
    }
    const msg = data?.error?.message || 'Failed to retrieve analysis';
    throw new Error(msg);
  }

  return (await res.json()) as AnalysisResponse;
}
