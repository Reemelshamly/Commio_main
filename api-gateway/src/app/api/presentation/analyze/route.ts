import { NextResponse } from 'next/server';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';
export const maxDuration = 1800;

const BACKEND_BASE_URL =
  process.env.NEXT_PUBLIC_BACKEND_URL ||
  process.env.BACKEND_URL ||
  'http://127.0.0.1:8000';
const ANALYSIS_TIMEOUT_MS = 30 * 60 * 1000;

function errorMessage(body: unknown, fallback: string): string {
  if (body && typeof body === 'object') {
    const b = body as Record<string, unknown>;
    if (typeof b.detail === 'string' && b.detail) return b.detail;
    if (b.error && typeof b.error === 'object') {
      const e = b.error as Record<string, unknown>;
      if (typeof e.message === 'string' && e.message) return e.message;
    }
    if (typeof b.message === 'string' && b.message) return b.message;
  }
  return fallback;
}

export async function POST(request: Request): Promise<NextResponse> {
  let formData: FormData;
  try {
    formData = await request.formData();
  } catch {
    return NextResponse.json(
      { error: { message: 'Expected multipart form data.' } },
      { status: 400 }
    );
  }

  try {
    const response = await fetch(`${BACKEND_BASE_URL}/api/presentation/analyze`, {
      method: 'POST',
      body: formData,
      signal: AbortSignal.timeout(ANALYSIS_TIMEOUT_MS),
    });
    const body: unknown = await response.json().catch(() => null);

    if (!response.ok) {
      return NextResponse.json(
        { error: { message: errorMessage(body, 'Presentation analysis failed.') } },
        { status: response.status }
      );
    }

    if (!body || typeof body !== 'object' || Array.isArray(body)) {
      return NextResponse.json(
        { error: { message: 'The analysis service returned an invalid response.' } },
        { status: 502 }
      );
    }

    return NextResponse.json(body);
  } catch (error) {
    const timedOut = error instanceof Error && error.name === 'TimeoutError';
    return NextResponse.json(
      {
        error: {
          message: timedOut
            ? 'Presentation analysis timed out. Try again with a shorter video.'
            : 'Could not reach the analysis backend. Check that it is running and try again.',
        },
      },
      { status: timedOut ? 504 : 503 }
    );
  }
}
