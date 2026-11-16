import { NextResponse } from 'next/server';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';
export const maxDuration = 1800;

const BACKEND_BASE_URL = process.env.NEXT_PUBLIC_BACKEND_URL || 'http://127.0.0.1:8000';

export async function POST(
  request: Request,
  { params }: { params: Promise<{ sessionId: string }> }
): Promise<NextResponse> {
  try {
    const { sessionId } = await params;
    const response = await fetch(`${BACKEND_BASE_URL}/api/recorded-interviews/${sessionId}/upload-video`, {
      method: 'POST',
      body: await request.formData(),
      signal: AbortSignal.timeout(30 * 60 * 1000),
    });
    const body = await response.json().catch(() => ({
      error: 'The analysis service returned an invalid response.',
    }));
    return NextResponse.json(body, { status: response.status });
  } catch (error) {
    console.error('[recorded-interviews/upload-video] Upload failed:', error);
    const message =
      error instanceof Error ? error.message : 'The analysis service could not upload the video.';
    return NextResponse.json({ error: message }, { status: 503 });
  }
}