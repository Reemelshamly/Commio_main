/**
 * Client wrapper for the recorded-interview API.
 *
 * Mirrors the external project's `@/lib/recorded-interview-client` so the
 * frontend can create upload sessions, poll status, start analysis, and fetch
 * the final report through typed functions instead of inline fetch calls.
 */

export interface RecordedInterviewStatus {
  sessionId?: string;
  session_id?: string;
  status: 'pending' | 'processing' | 'completed' | 'failed' | 'error' | string;
  completedStages?: string[];
  completed_stages?: string[];
  tipsReady?: boolean;
  tips_ready?: boolean;
  error?: string;
}

export interface RecordedAnalysisStage {
  id: string;
  status: 'pending' | 'completed' | 'error';
}

export interface RecordingUploadResult {
  recordingPath: string;
  candidateAudioPath: string;
  interviewerAudioPath: string;
  jdPath?: string;
  cvPath?: string;
  transcriptPath?: string;
}

export interface StartAnalysisOptions {
  recordingPath?: string;
  candidateAudioPath?: string;
  interviewerAudioPath?: string;
  jdPath?: string;
  cvPath?: string;
  transcriptPath?: string;
}

export interface AnalysisResponse {
  sessionId: string;
  status: 'pending' | 'processing' | 'completed' | 'failed';
  sessionMissing?: boolean;
  analysis?: unknown;
  error?: { code: string; message: string };
}

export interface LiveTranscriptPayload {
  interviewer: Array<{ start_sec: number; end_sec: number; text: string }>;
  candidate: Array<{ start_sec: number; end_sec: number; text: string }>;
}

export interface UploadRecordingContext {
  transcript?: LiveTranscriptPayload;
  cvText?: string;
}

const API_BASE = (
  window as Window & { COMMIO_WEB_API_BASE?: string }
).COMMIO_WEB_API_BASE?.replace(/\/+$/, '') ||
  import.meta.env.VITE_COMMIO_API_BASE?.replace(/\/+$/, '') ||
  '';

function api(path: string): string {
  return `${API_BASE}${path}`;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(api(path), init);
  const payload = (await response.json().catch(() => null)) as
    | T
    | { error?: string | { message?: string }; detail?: string }
    | null;
  if (!response.ok) {
    const errPayload = payload as { error?: string | { message?: string }; detail?: string } | null;
    const error =
      typeof errPayload?.error === 'string'
        ? errPayload.error
        : errPayload?.error?.message ||
          errPayload?.detail ||
          `Request failed (${response.status}).`;
    throw new Error(error);
  }
  if (!payload) throw new Error('The service returned an empty response.');
  return payload as T;
}

/**
 * Create a recorded-interview session with role, company, job description,
 * CV file, and video file.
 */
export async function createRecordedInterview(input: {
  role: string;
  company: string;
  jobDescription: string;
  cvFile: File;
  videoFile?: File;
  asrEngine?: string;
}): Promise<{
  session_id: string;
  status: string;
  completed_stages?: string[];
  error?: string;
}> {
  const body = new FormData();
  body.append('role', input.role);
  body.append('company', input.company);
  body.append('job_description', input.jobDescription);
  body.append('cv_file', input.cvFile, input.cvFile.name);
  if (input.videoFile) {
    body.append('video_file', input.videoFile, input.videoFile.name);
  }
  if (input.asrEngine) {
    body.append('asr_engine', input.asrEngine);
  }

  return requestJson<{
    session_id: string;
    status: string;
    completed_stages?: string[];
    error?: string;
  }>('/api/recorded-interviews', { method: 'POST', body });
}

/**
 * Poll the status of a recorded-interview session.
 */
export async function getRecordedInterviewStatus(
  sessionId: string,
  signal?: AbortSignal
): Promise<RecordedInterviewStatus> {
  const payload = await requestJson<RecordedInterviewStatus>(
    `/api/recorded-interviews/${encodeURIComponent(sessionId)}`,
    { signal, cache: 'no-store' }
  );
  return {
    ...payload,
    sessionId: payload.sessionId ?? payload.session_id,
    completedStages: payload.completedStages ?? payload.completed_stages,
    tipsReady: payload.tipsReady ?? payload.tips_ready,
  };
}

/**
 * Upload a video file for an existing recorded interview session.
 */
export async function uploadRecordedInterviewVideo(
  sessionId: string,
  videoFile: File
): Promise<{
  session_id: string;
  status: string;
  completed_stages?: string[];
  error?: string;
}> {
  const body = new FormData();
  body.append('video_file', videoFile, videoFile.name);

  return requestJson<{
    session_id: string;
    status: string;
    completed_stages?: string[];
    error?: string;
  }>(`/api/recorded-interviews/${encodeURIComponent(sessionId)}/upload-video`, {
    method: 'POST',
    body,
  });
}

/**
 * Start the TIPS analysis pipeline for a session.
 */
export async function startRecordedQuestionDetection(
  sessionId: string
): Promise<{
  session_id: string;
  status: string;
  error?: string;
}> {
  return requestJson<{
    session_id: string;
    status: string;
    error?: string;
  }>(`/api/recorded-interviews/${encodeURIComponent(sessionId)}/analyze`, {
    method: 'POST',
  });
}

/**
 * Fetch the completed analysis for a session.
 */
export async function getSessionAnalysis(sessionId: string): Promise<{
  status: string;
  analysis?: unknown;
  error?: { message?: string };
}> {
  return requestJson<{
    status: string;
    analysis?: unknown;
    error?: { message?: string };
  }>(`/api/session/analyze?sessionId=${encodeURIComponent(sessionId)}`, {
    cache: 'no-store',
  });
}

/**
 * Fetch the speech transcript for a session.
 */
export async function getSessionSpeech(sessionId: string): Promise<{
  available: boolean;
  transcript?: { segments?: { start: number; end: number; text: string; speaker?: string }[] } | null;
  speech_metrics?: unknown;
  speech_timeline?: unknown;
}> {
  return requestJson(`/api/session/speech?sessionId=${encodeURIComponent(sessionId)}`, {
    cache: 'no-store',
  });
}

/**
 * Extract text from an uploaded document (CV or job description).
 */
export async function extractDocument(file: File): Promise<string> {
  const data = new FormData();
  data.append('file', file);
  const result = await requestJson<{
    success: boolean;
    text?: string;
    error?: string;
  }>('/api/documents/extract', { method: 'POST', body: data });
  if (result.success && result.text) {
    return result.text;
  }
  throw new Error(result.error || 'No readable text was found in this document.');
}

/**
 * Start analysis with resolved paths (used after recording upload completes).
 */
export async function startSessionAnalysis(
  sessionId: string,
  opts?: Omit<StartAnalysisOptions, 'sessionId'>
): Promise<{ sessionId: string; status: string }> {
  return requestJson<{ sessionId: string; status: string }>('/api/session/analyze', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ sessionId, ...(opts ?? {}) }),
  });
}

/**
 * Upload a recording file for analysis (used by live sessions).
 */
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

  return requestJson<RecordingUploadResult>('/api/session/upload-recording', {
    method: 'POST',
    body: formData,
  });
}

export { API_BASE };
