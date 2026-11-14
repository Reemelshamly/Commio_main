import { NextResponse } from 'next/server';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const BACKEND_BASE_URL =
  process.env.NEXT_PUBLIC_BACKEND_URL || 'http://127.0.0.1:8000';

export async function POST(request: Request): Promise<NextResponse> {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json(
      { success: false, error: 'Invalid JSON body' },
      { status: 400 }
    );
  }

  let response: Response;
  try {
    response = await fetch(`${BACKEND_BASE_URL}/api/interview`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(120_000),
    });
  } catch (error) {
    console.error('[interview] Backend request failed:', error);
    const timedOut =
      error instanceof Error &&
      (error.name === 'TimeoutError' || error.name === 'AbortError');
    return NextResponse.json(
      {
        success: false,
        error: timedOut
          ? 'The interview response timed out. Please try again.'
          : 'Could not reach the interview backend.',
      },
      { status: 503 }
    );
  }

  const responseBody: unknown = await response.json().catch(() => null);
  if (!responseBody || typeof responseBody !== 'object' || Array.isArray(responseBody)) {
    console.error('[interview] Backend returned an invalid response.');
    return NextResponse.json(
      { success: false, error: 'The interview backend returned an invalid response.' },
      { status: 502 }
    );
  }

  if (!response.ok) {
    const errorBody = responseBody as Record<string, unknown>;
    const message =
      (typeof errorBody.error === 'string' && errorBody.error) ||
      (typeof errorBody.detail === 'string' && errorBody.detail) ||
      'The interview backend could not process this request.';
    return NextResponse.json(
      { success: false, error: message },
      { status: response.status }
    );
  }

  return NextResponse.json(responseBody, { status: response.status });
}
