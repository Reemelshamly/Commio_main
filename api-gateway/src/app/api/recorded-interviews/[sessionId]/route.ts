import { NextResponse } from 'next/server';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const BACKEND_BASE_URL = process.env.NEXT_PUBLIC_BACKEND_URL || 'http://localhost:8000';

interface RouteContext {
  params: Promise<{ sessionId: string }>;
}

export async function GET(_request: Request, context: RouteContext): Promise<NextResponse> {
  const { sessionId } = await context.params;
  try {
    const response = await fetch(
      `${BACKEND_BASE_URL}/api/recorded-interviews/${encodeURIComponent(sessionId)}`,
      { cache: 'no-store' }
    );
    const body = await response.json().catch(() => ({
      error: 'The analysis service returned an invalid response.',
    }));
    return NextResponse.json(body, { status: response.status });
  } catch (error) {
    console.error('[recorded-interviews] Status lookup failed:', error);
    const message =
      error instanceof Error ? error.message : 'The analysis service could not retrieve status.';
    return NextResponse.json({ error: message }, { status: 503 });
  }
}
