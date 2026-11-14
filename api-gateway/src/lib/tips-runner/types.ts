/**
 * Type definitions for the TIPS runner integration layer.
 * Bridges the gap between TIPS execution and Commio domain models.
 */

import type { BackendSessionSummaryResponse } from '@/lib/api-client';
import type { QuestionResult, TimelineEvent } from '@/app/interview-session/types';
import type { CvCoverage } from '@/lib/cv-coverage/types';

export type SessionStatus = 'pending' | 'processing' | 'completed' | 'failed';

export interface SessionState {
  sessionId: string;
  status: SessionStatus;
  recordingPath?: string;
  candidateAudioPath?: string;
  interviewerAudioPath?: string;
  jdPath?: string;
  /** Extracted CV text; read by the adapter for CV ↔ answer matching. */
  cvPath?: string;
  /** Live conversation transcript; the source of interviewer questions. */
  transcriptPath?: string;
  outputDir?: string;
  resultPath?: string;
  createdAt: number;
  startedAt?: number;
  completedAt?: number;
  error?: string;
  errorDetails?: string;
}

export interface TipsVerdictInfo {
  verdict: string;
  confidence: string;
  reason: string;
}

export interface AnalysisResult {
  tips_verdict: TipsVerdictInfo;
  kpi_scores: BackendSessionSummaryResponse['kpi_scores'];
  question_results: QuestionResult[];
  timeline_events: TimelineEvent[];
  summary: string;
  strengths: string[];
  improvements: string[];
  coaching_recommendations: string[];
  /**
   * Which CV items the candidate actually discussed. Computed by the adapter —
   * TIPS never receives the CV — and omitted for sessions analysed before CV
   * matching existed.
   */
  cv_coverage?: CvCoverage;
}

export interface AnalysisResponse {
  sessionId: string;
  status: SessionStatus;
  analysis?: AnalysisResult;
  /**
   * True when the server has no session at all. A session that was never
   * created is indistinguishable from one that is still being uploaded, so
   * callers use this to time out instead of waiting forever.
   */
  sessionMissing?: boolean;
  error?: {
    code: string;
    message: string;
  };
}

export interface StartAnalysisOptions {
  sessionId: string;
  recordingPath?: string;
  candidateAudioPath?: string;
  interviewerAudioPath?: string;
  jdPath?: string;
  cvPath?: string;
  /** Live transcript JSON; when set, TIPS reads the questions from it. */
  transcriptPath?: string;
  outputDir?: string;
}

export interface UploadResult {
  sessionId: string;
  recordingPath: string;
  candidateAudioPath: string;
  interviewerAudioPath: string;
  jdPath?: string;
  cvPath?: string;
  transcriptPath?: string;
}

export const ERROR_CODES = {
  SESSION_NOT_FOUND: 'SESSION_NOT_FOUND',
  RECORDING_NOT_FOUND: 'RECORDING_NOT_FOUND',
  TIPS_NOT_AVAILABLE: 'TIPS_NOT_AVAILABLE',
  TIPS_PROCESS_FAILED: 'TIPS_PROCESS_FAILED',
  TIPS_OUTPUT_MISSING: 'TIPS_OUTPUT_MISSING',
  TIPS_PARSE_ERROR: 'TIPS_PARSE_ERROR',
  ADAPTER_ERROR: 'ADAPTER_ERROR',
  INVALID_REQUEST: 'INVALID_REQUEST',
} as const;

export type ErrorCode = (typeof ERROR_CODES)[keyof typeof ERROR_CODES];
