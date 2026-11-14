/**
 * Path constants and directory helpers for the TIPS runner.
 */

import { join } from 'path';
import { mkdirSync, existsSync } from 'fs';

// ─── TIPS backend ─────────────────────────────────────────────────────────

function resolveTipsBackendDir(): string {
  const candidates = [
    join(process.cwd(), 'backend-tips', 'backend'),
    join(process.cwd(), '..', 'backend-tips', 'backend'),
  ];
  return candidates.find((dir) => existsSync(join(dir, 'main_1.py'))) ?? candidates[0];
}

/**
 * Absolute path to the backend-tips/backend directory.
 * Supports the repository's nested backend-tips folder and a sibling checkout.
 */
export const TIPS_BACKEND_DIR = resolveTipsBackendDir();

/** Default TIPS output directory (where pipeline writes results). */
export const TIPS_DEFAULT_OUTPUT_DIR = join(TIPS_BACKEND_DIR, 'output');

/** TIPS pipeline entry script. Uses the direct-import version (no preexec_fn). */
export const TIPS_ENTRY_SCRIPT = join(TIPS_BACKEND_DIR, 'main_1.py');

/**
 * Python executable used to run TIPS.
 *
 * This must be resolved explicitly. A bare `python` resolves against whatever
 * PATH launched the Next server, so TIPS silently ran under a different
 * interpreter than the developer was working in — one without `cv2`, failing
 * deep inside stage 0 with a bare ModuleNotFoundError.
 *
 * `COMMIO_TIPS_PYTHON` overrides the resolution for a separate TIPS environment.
 */
function resolveTipsPython(): string {
  const override = process.env.COMMIO_TIPS_PYTHON?.trim();
  if (override) return override;

  const backendVenv = join(process.cwd(), 'backend', '.venv', 'Scripts', 'python.exe');
  if (existsSync(backendVenv)) return backendVenv;

  return 'python';
}

export const TIPS_PYTHON = resolveTipsPython();

// ─── Commio cache ─────────────────────────────────────────────────────────

/** Cache directory for session state and recordings. */
export const TIPS_CACHE_DIR = join(process.cwd(), '.tips-cache');

/** Base URL of the persistent TIPS FastAPI server. */
export const TIPS_SERVER_URL = process.env.NEXT_PUBLIC_TIPS_SERVER_URL || 'http://127.0.0.1:8002';

/** Per-session state files. */
export const SESSION_STORE_DIR = join(TIPS_CACHE_DIR, 'sessions');

/** Uploaded / extracted recordings. */
export const RECORDINGS_DIR = join(TIPS_CACHE_DIR, 'recordings');

/** Per-session result cache (Commio-native JSON). */
export const RESULTS_DIR = join(TIPS_CACHE_DIR, 'results');

// ─── Job description ──────────────────────────────────────────────────────

export const DEFAULT_JD_TEXT = `Machine Learning Engineer

We are hiring a Machine Learning Engineer to build and operate production ML systems.

Responsibilities:
- Design, train, and ship supervised learning models
- Own feature stores, training pipelines, and online inference
- Monitor drift, latency, and model quality in production
- Partner with product and data science teams

Requirements:
- Strong proficiency in Python and ML frameworks
- Experience with model deployment and inference pipelines
- Strong fundamentals in statistics and linear algebra
- Familiarity with Linux and Git`;

// ─── Helpers ─�────────────────────────────────────────────────────────────

export function ensureDir(dir: string): string {
  mkdirSync(dir, { recursive: true });
  return dir;
}

export function getSessionDir(sessionId: string): string {
  return join(SESSION_STORE_DIR, sessionId);
}

export function getSessionStatePath(sessionId: string): string {
  return join(SESSION_STORE_DIR, sessionId, 'state.json');
}

export function getSessionResultPath(sessionId: string): string {
  return join(RESULTS_DIR, sessionId, 'result.json');
}

export function getSessionOutputDir(sessionId: string): string {
  return join(SESSION_STORE_DIR, sessionId, 'tips_output');
}

export function getRecordingPaths(sessionId: string): {
  video: string;
  candidateAudio: string;
  interviewerAudio: string;
} {
  return {
    video: join(RECORDINGS_DIR, `${sessionId}.mp4`),
    candidateAudio: join(RECORDINGS_DIR, `${sessionId}_candidate_audio.wav`),
    interviewerAudio: join(RECORDINGS_DIR, `${sessionId}_interviewer_audio.wav`),
  };
}

export function getJdPath(sessionId: string): string {
  return join(SESSION_STORE_DIR, sessionId, 'job_description.txt');
}

/**
 * Extracted CV text for a session.
 *
 * The FastAPI backend writes it during recorded intake. TIPS itself never sees
 * the CV — this path exists so the adapter can match CV items against the
 * candidate's answers.
 */
export function getCvTextPath(sessionId: string): string {
  return join(SESSION_STORE_DIR, sessionId, 'cv_raw.txt');
}

/**
 * Live conversation captured by the browser during the interview.
 *
 * A live session has no interviewer audio track, so this file is the only place
 * the actual questions the candidate heard exist. TIPS reads it instead of
 * transcribing a silent interviewer track.
 */
export function getLiveTranscriptPath(sessionId: string): string {
  return join(SESSION_STORE_DIR, sessionId, 'live_transcript.json');
}
