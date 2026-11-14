/**
 * File-based session state store for TIPS analysis.
 *
 * Persists session states as JSON files in the .tips-cache/sessions/ directory.
 * Prevents duplicate TIPS execution by tracking whether a session has
 * already been analyzed.
 */

import { readFile, writeFile, mkdir, stat, readdir, rm } from 'fs/promises';
import { join } from 'path';
import type { SessionState } from './types';
import { getSessionStatePath, getSessionResultPath, SESSION_STORE_DIR, RESULTS_DIR } from './paths';

/**
 * In-memory Set to prevent concurrent execution within the same process.
 * This is a first line of defence; the file-based state is the source of truth.
 */
const inProgressSessions = new Set<string>();

/**
 * Check if a session is currently being processed (in-memory).
 */
export function isSessionInProgress(sessionId: string): boolean {
  return inProgressSessions.has(sessionId);
}

/**
 * Mark a session as being processed (in-memory only).
 */
export function markSessionInProgress(sessionId: string): void {
  inProgressSessions.add(sessionId);
}

/**
 * Mark a session as no longer being processed (in-memory only).
 */
export function clearSessionInProgress(sessionId: string): void {
  inProgressSessions.delete(sessionId);
}

/**
 * Load a session state from disk.
 * Returns null if the session does not exist.
 */
export async function getSessionState(sessionId: string): Promise<SessionState | null> {
  const path = getSessionStatePath(sessionId);
  try {
    await stat(path);
    const content = await readFile(path, 'utf-8');
    return JSON.parse(content) as SessionState;
  } catch {
    return null;
  }
}

/**
 * Write a session state to disk.
 */
export async function saveSessionState(state: SessionState): Promise<void> {
  const dir = join(SESSION_STORE_DIR, state.sessionId);
  await mkdir(dir, { recursive: true });
  await writeFile(getSessionStatePath(state.sessionId), JSON.stringify(state, null, 2), 'utf-8');
}

/**
 * Create a new session in "pending" state.
 */
export async function createSession(
  sessionId: string,
  recordingPath?: string
): Promise<SessionState> {
  const state: SessionState = {
    sessionId,
    status: 'pending',
    recordingPath,
    createdAt: Date.now(),
  };
  await saveSessionState(state);
  return state;
}

/**
 * Transition a session to "processing" state.
 */
export async function markProcessing(sessionId: string): Promise<void> {
  const existing = await getSessionState(sessionId);
  if (!existing) return;

  await saveSessionState({
    ...existing,
    status: 'processing',
    startedAt: Date.now(),
    error: undefined,
    errorDetails: undefined,
  });
}

/**
 * Transition a session to "completed" state and optionally cache the result.
 */
export async function markCompleted(
  sessionId: string,
  outputDir?: string,
  result?: unknown
): Promise<void> {
  const existing = await getSessionState(sessionId);
  if (!existing) return;

  // Cache the Commio result JSON
  let resultPath: string | undefined;
  if (result) {
    resultPath = getSessionResultPath(sessionId);
    await mkdir(join(RESULTS_DIR, sessionId), { recursive: true });
    await writeFile(resultPath, JSON.stringify(result, null, 2), 'utf-8');
  }

  await saveSessionState({
    ...existing,
    status: 'completed',
    outputDir,
    resultPath,
    completedAt: Date.now(),
    error: undefined,
    errorDetails: undefined,
  });
}

/**
 * Transition a session to "failed" state.
 * `error` is the client-facing message; `errorDetails` is server-side only.
 */
export async function markFailed(
  sessionId: string,
  error: string,
  errorDetails?: string
): Promise<void> {
  const existing = await getSessionState(sessionId);
  if (!existing) return;

  await saveSessionState({
    ...existing,
    status: 'failed',
    completedAt: Date.now(),
    error,
    errorDetails,
  });
}

/**
 * Get all session IDs that have a persisted state (for debugging/cleanup).
 */
export async function listSessions(): Promise<string[]> {
  try {
    const entries = await readdir(SESSION_STORE_DIR, { withFileTypes: true });
    return entries.filter((e) => e.isDirectory()).map((e) => e.name);
  } catch {
    return [];
  }
}

/**
 * Delete a session and all its persisted data.
 */
export async function deleteSession(sessionId: string): Promise<boolean> {
  try {
    await rm(join(SESSION_STORE_DIR, sessionId), { recursive: true, force: true });
    await rm(join(RESULTS_DIR, sessionId), { recursive: true, force: true });
    return true;
  } catch {
    return false;
  }
}
