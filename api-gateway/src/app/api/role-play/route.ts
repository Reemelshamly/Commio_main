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
      { success: false, error: 'Invalid JSON body.' },
      { status: 400 },
    );
  }

  try {
    const response = await fetch(`${BACKEND_BASE_URL}/api/role-play`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(90_000),
    });
    const responseBody: unknown = await response.json().catch(() => null);
    if (!response.ok) {
      const error =
        typeof responseBody === 'object' &&
        responseBody !== null &&
        'detail' in responseBody &&
        typeof responseBody.detail === 'string'
          ? responseBody.detail
          : 'The role-play service could not process the request.';
      return NextResponse.json({ success: false, error }, { status: response.status });
    }
    if (
      typeof responseBody !== 'object' ||
      responseBody === null ||
      Array.isArray(responseBody)
    ) {
      return NextResponse.json(
        { success: false, error: 'The role-play service returned an invalid response.' },
        { status: 502 },
      );
    }
    return NextResponse.json(responseBody);
  } catch (error) {
    console.error('[role-play] Backend request failed:', error);
    const timedOut =
      error instanceof Error &&
      (error.name === 'TimeoutError' || error.name === 'AbortError');
    const cause = error instanceof Error ? error.cause : undefined;
    const connectionRefused =
      typeof cause === 'object' &&
      cause !== null &&
      'code' in cause &&
      cause.code === 'ECONNREFUSED';
    return NextResponse.json(
      {
        success: false,
        error: timedOut
          ? 'The role-play request timed out. Please try again.'
          : connectionRefused
            ? 'The role-play backend is not running at its configured address. Start the interview backend and retry.'
            : 'Could not reach the role-play backend.',
      },
      { status: timedOut ? 504 : 503 },
    );
  }
}
