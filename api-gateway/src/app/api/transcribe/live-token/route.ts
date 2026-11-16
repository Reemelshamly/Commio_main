import { NextResponse } from 'next/server';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const BACKEND_BASE_URL =
  process.env.NEXT_PUBLIC_BACKEND_URL || 'http://127.0.0.1:8000';

export async function GET(): Promise<NextResponse> {
  let response: Response;
  try {
    response = await fetch(`${BACKEND_BASE_URL.replace(/\/+$/, '')}/api/transcribe/live-token`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(10_000),
    });
  } catch (error) {
    console.error('[live-transcription] Could not reach the backend:', error);
    return NextResponse.json(
      { success: false, error: 'Could not reach the live transcription backend.' },
      { status: 503 },
    );
  }

  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail =
      typeof payload === 'object' &&
      payload !== null &&
      'detail' in payload &&
      typeof payload.detail === 'string'
        ? payload.detail
        : 'Could not authorize live transcription.';
    return NextResponse.json(
      { success: false, error: detail },
      { status: response.status },
    );
  }

  if (
    typeof payload !== 'object' ||
    payload === null ||
    !('token' in payload) ||
    typeof payload.token !== 'string' ||
    !payload.token
  ) {
    return NextResponse.json(
      { success: false, error: 'The transcription service returned an invalid token.' },
      { status: 502 },
    );
  }

  return NextResponse.json({ success: true, token: payload.token });
}
