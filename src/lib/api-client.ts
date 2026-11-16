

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

export interface LiveTranscriptPayload {
  interviewer: Array<{ start_sec: number; end_sec: number; text: string }>;
  candidate: Array<{ start_sec: number; end_sec: number; text: string }>;
}

export interface UploadRecordingContext {
  transcript?: LiveTranscriptPayload;
  cvText?: string;
}

export interface AnalysisResponse {
  sessionId: string;
  status: 'pending' | 'processing' | 'completed' | 'failed';
  sessionMissing?: boolean;
  analysis?: unknown;
  error?: { code: string; message: string };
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
      return { sessionId, status: 'pending', sessionMissing: true };
    }
    const msg = data?.error?.message || 'Failed to retrieve analysis';
    throw new Error(msg);
  }

  return (await res.json()) as AnalysisResponse;
}