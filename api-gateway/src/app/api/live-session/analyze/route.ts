import { NextResponse } from 'next/server';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';
export const maxDuration = 1800;

const BACKEND_BASE_URL =
  process.env.NEXT_PUBLIC_BACKEND_URL || 'http://127.0.0.1:8000';
const ANALYSIS_TIMEOUT_MS = 30 * 60 * 1000;

export async function POST(request: Request): Promise<NextResponse> {
  let formData: FormData;
  try {
    formData = await request.formData();
  } catch {
    return NextResponse.json(
      { success: false, error: 'Expected a multipart interview recording.' },
      { status: 400 }
    );
  }

  if (!(formData.get('file') instanceof File)) {
    return NextResponse.json(
      { success: false, error: 'A live interview recording is required.' },
      { status: 400 }
    );
  }
  if (typeof formData.get('sessionId') !== 'string') {
    return NextResponse.json(
      { success: false, error: 'A valid sessionId is required.' },
      { status: 400 }
    );
  }

  try {
    const response = await fetch(`${BACKEND_BASE_URL}/api/live-session/analyze`, {
      method: 'POST',
      body: formData,
      signal: AbortSignal.timeout(ANALYSIS_TIMEOUT_MS),
    });
    const body: unknown = await response.json().catch(() => null);

    if (!response.ok) {
      const detail =
        typeof body === 'object' && body !== null && 'detail' in body &&
        typeof body.detail === 'string'
          ? body.detail
          : 'Post-interview analysis failed.';
      return NextResponse.json(
        { success: false, error: detail },
        { status: response.status }
      );
    }

    if (typeof body !== 'object' || body === null || Array.isArray(body)) {
      return NextResponse.json(
        { success: false, error: 'The analysis service returned an invalid report.' },
        { status: 502 }
      );
    }

    if (!('report' in body) || typeof body.report !== 'object' || body.report === null) {
      return NextResponse.json(
        { success: false, error: 'The analysis service returned an incomplete report.' },
        { status: 502 }
      );
    }

    const report = body.report as {
      questions_analysis?: {
        id?: string;
        question?: string;
        candidate_answer?: string;
      }[];
    };
    if (
      !Array.isArray(report.questions_analysis) ||
      !report.questions_analysis.every(
        (question) =>
          typeof question === 'object' &&
          question !== null &&
          typeof question.question === 'string' &&
          typeof question.candidate_answer === 'string',
      )
    ) {
      return NextResponse.json(
        { success: false, error: 'The analysis service returned invalid question results.' },
        { status: 502 }
      );
    }

    return NextResponse.json(body);
  } catch (error) {
    console.error('[live-session/analyze] Could not reach analysis backend:', error);
    const timedOut = error instanceof Error && error.name === 'TimeoutError';
    return NextResponse.json(
      {
        success: false,
        error: timedOut
          ? 'Post-interview analysis timed out. Try again.'
          : 'Could not reach the analysis backend. Check that it is running and try again.',
      },
      { status: timedOut ? 504 : 503 }
    );
  }
}