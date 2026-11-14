/**
 * /api/session/speech
 *
 * GET  — read the speech outputs the backend already wrote for a session.
 * POST — ask the FastAPI backend to run ASR for a session, then return the
 *        freshly written outputs.
 *
 * The FastAPI backend owns `.tips-cache`; this route is a thin proxy so the
 * browser never needs a direct cross-origin call, and so the report keeps
 * working (reading cached files) when the backend is offline.
 */

import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';
import { readFile } from 'fs/promises';
import { join } from 'path';

import { getSessionOutputDir } from '@/lib/tips-runner/paths';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const BACKEND_BASE_URL = process.env.NEXT_PUBLIC_BACKEND_URL || 'http://localhost:8000';

const TRANSCRIPT_TIMEOUT_MS = 30 * 60 * 1000;

function error(code: string, message: string, status: number): NextResponse {
  return NextResponse.json({ error: { code, message } }, { status });
}

async function readJson<T>(path: string): Promise<T | null> {
  try {
    return JSON.parse(await readFile(path, 'utf-8')) as T;
  } catch {
    return null;
  }
}

/**
 * Coerce a persisted transcript into the shape the report consumes.
 *
 * `segments` is the only field the report dereferences unconditionally, so a
 * payload without it is not a transcript document — the backend's
 * `/transcribe` response carries the plain transcription text under the same
 * key, and returning that made the report dereference `.segments` on a string.
 * Anything that is not an object with a segment array is rejected instead.
 */
function asTranscriptDocument(value: unknown): Record<string, unknown> | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;

  const document = value as Record<string, unknown>;
  if (!Array.isArray(document.segments)) return null;

  return document;
}

async function readSessionSpeech(sessionId: string) {
  const outputDir = getSessionOutputDir(sessionId);
  const [transcript, metrics, timeline] = await Promise.all([
    readJson<unknown>(join(outputDir, 'transcript.json')),
    readJson<Record<string, unknown>>(join(outputDir, 'speech_metrics.json')),
    readJson<Record<string, unknown>>(join(outputDir, 'speech_timeline.json')),
  ]);
  return {
    transcript: asTranscriptDocument(transcript),
    speech_metrics: metrics,
    speech_timeline: timeline,
  };
}

// ─── GET ──────────────────────────────────────────────────────────────────

export async function GET(request: NextRequest): Promise<NextResponse> {
  const sessionId = request.nextUrl.searchParams.get('sessionId');
  if (!sessionId) {
    return error('INVALID_REQUEST', 'sessionId is required', 400);
  }

  const payload = await readSessionSpeech(sessionId);
  if (!payload.transcript) {
    return NextResponse.json({
      sessionId,
      available: false,
      transcript: null,
      speech_metrics: null,
      speech_timeline: null,
    });
  }

  return NextResponse.json({ sessionId, available: true, ...payload });
}

// ─── POST ─────────────────────────────────────────────────────────────────

export async function POST(request: NextRequest): Promise<NextResponse> {
  let body: Record<string, unknown>;
  try {
    body = await request.json();
  } catch {
    return error('INVALID_REQUEST', 'Invalid JSON body', 400);
  }

  const sessionId = typeof body.sessionId === 'string' ? body.sessionId : undefined;
  if (!sessionId) {
    return error('INVALID_REQUEST', 'sessionId is required', 400);
  }

  const audioPath = typeof body.audioPath === 'string' ? body.audioPath : undefined;

  let backendResponse: Response;
  try {
    backendResponse = await fetch(
      `${BACKEND_BASE_URL}/api/interview/${encodeURIComponent(sessionId)}/transcribe`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...(audioPath ? { audio_path: audioPath } : {}),
          asr_engine: 'whisper',
        }),
        signal: AbortSignal.timeout(TRANSCRIPT_TIMEOUT_MS),
      }
    );
  } catch (backendError) {
    console.error('[speech] Backend transcription call failed:', backendError);
    return error('BACKEND_UNAVAILABLE', 'The speech recognition backend is unavailable.', 503);
  }

  const backendBody = await backendResponse.json().catch(() => ({}));

  if (!backendResponse.ok) {
    // Surface the backend's structured error rather than a generic failure.
    return NextResponse.json(
      {
        error: backendBody?.error ?? {
          code: 'ASR_FAILED',
          message: 'Speech analysis failed.',
        },
      },
      { status: backendResponse.status }
    );
  }

  // Read back from disk so the response matches exactly what was persisted.
  // The backend's own `transcription` field is plain transcript text, not a
  // transcript document, so it is never substituted here: an unreadable cache
  // is reported as unavailable rather than handed to the report as a string.
  const payload = await readSessionSpeech(sessionId);
  if (!payload.transcript) {
    console.error(
      `[speech] Session ${sessionId} transcribed but no transcript document was persisted.`
    );
    return NextResponse.json({
      sessionId,
      available: false,
      transcript: null,
      speech_metrics: payload.speech_metrics,
      speech_timeline: payload.speech_timeline,
    });
  }

  return NextResponse.json({ sessionId, available: true, ...payload });
}
