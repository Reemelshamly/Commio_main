/**
 * POST /api/recorded-interviews/[sessionId]/analyze
 *
 * Hands a recorded session off to the existing TIPS content pipeline.
 *
 * The FastAPI backend owns the recorded intake: it already stored the CV and
 * job description, extracted the candidate audio, and laid the recording out at
 * the canonical cache paths. This route derives those paths from the session id
 * and delegates to /api/session/analyze, so question detection, behavior
 * analysis, and scoring are not reimplemented here.
 *
 * The CV text is passed along even though TIPS never reads it: the adapter is
 * what matches CV items against the candidate's answers, which is the only way
 * the report can say which CV experience was — or was not — discussed.
 */

import { NextRequest, NextResponse } from 'next/server';

import { POST as startTipsAnalysis } from '@/app/api/session/analyze/route';
import { getCvTextPath, getJdPath, getRecordingPaths } from '@/lib/tips-runner/paths';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

export async function POST(
  _request: NextRequest,
  { params }: { params: Promise<{ sessionId: string }> }
): Promise<NextResponse> {
  const { sessionId } = await params;
  if (!sessionId) {
    return NextResponse.json(
      { error: { code: 'INVALID_REQUEST', message: 'sessionId is required.' } },
      { status: 400 }
    );
  }

  const recordings = getRecordingPaths(sessionId);

  const body = {
    sessionId,
    recordingPath: recordings.video,
    candidateAudioPath: recordings.candidateAudio,
    interviewerAudioPath: recordings.interviewerAudio,
    jdPath: getJdPath(sessionId),
    cvPath: getCvTextPath(sessionId),
  };

  const delegate = new NextRequest(new URL('/api/session/analyze', _request.url), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });

  const response = await startTipsAnalysis(delegate);
  const payload = await response.json().catch(() => ({}));
  return NextResponse.json(payload, { status: response.status });
}
