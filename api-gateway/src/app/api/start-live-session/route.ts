import { NextResponse } from 'next/server';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

type JsonObject = Record<string, unknown>;

async function readJsonResponse(response: Response): Promise<JsonObject | null> {
  try {
    const body: unknown = await response.json();

    return typeof body === 'object' && body !== null && !Array.isArray(body)
      ? (body as JsonObject)
      : null;
  } catch {
    return null;
  }
}

function getResponseError(body: JsonObject | null, fallback: string): string {
  if (typeof body?.detail === 'string') return body.detail;
  if (typeof body?.error === 'string') return body.error;

  return fallback;
}

async function fetchWithTimeout(
  url: string,
  options: RequestInit = {},
  timeout = 10_000
): Promise<Response> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeout);

  try {
    return await fetch(url, {
      ...options,
      signal: controller.signal,
    });
  } catch (error) {
    if (controller.signal.aborted) {
      throw new Error(`Request timed out after ${timeout}ms`);
    }

    throw error;
  } finally {
    clearTimeout(timeoutId);
  }
}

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

  if (typeof body !== 'object' || body === null || Array.isArray(body)) {
    return NextResponse.json(
      { success: false, error: 'Request body must be a JSON object' },
      { status: 400 }
    );
  }

  const req = body as JsonObject;
  const userId = req.userId;
  const callId = req.callId;
  const targetRole = req.targetRole;
  const company = req.company;
  const interviewType = req.interviewType;
  const difficulty = req.difficulty;
  const questionCount = req.questionCount;
  const jobDescriptionText = req.jobDescriptionText;
  const cvText = req.cvText;
  const asrEngine = req.asrEngine;

  if (
    typeof userId !== 'string' ||
    !userId.trim() ||
    typeof callId !== 'string' ||
    !callId.trim()
  ) {
    return NextResponse.json(
      { success: false, error: 'userId and callId are required' },
      { status: 400 }
    );
  }

  const apiUrl = (
    process.env.NEXT_PUBLIC_BACKEND_URL ||
    process.env.NEXT_PUBLIC_API_URL ||
    'http://127.0.0.1:8000'
  ).replace(/\/+$/, '');

  try {
    const tokenResponse = await fetchWithTimeout(`${apiUrl}/api/token`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ user_id: userId }),
    });

    const tokenData = await readJsonResponse(tokenResponse);

    if (!tokenResponse.ok) {
      return NextResponse.json(
        {
          success: false,
          error: getResponseError(tokenData, 'Failed to get Stream token'),
        },
        { status: tokenResponse.status }
      );
    }

    if (
      typeof tokenData?.token !== 'string' ||
      typeof tokenData?.api_key !== 'string'
    ) {
      return NextResponse.json(
        {
          success: false,
          error: 'The interview backend returned an invalid token response.',
        },
        { status: 502 }
      );
    }

    const sessionResponse = await fetchWithTimeout(`${apiUrl}/api/start-session`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        call_id: callId,
        target_role: targetRole,
        company,
        interview_type: interviewType,
        difficulty,
        question_count: questionCount,
        job_description_text: jobDescriptionText,
        cv_text: cvText,
        ...(typeof asrEngine === 'string' && asrEngine.trim()
          ? { asr_engine: asrEngine }
          : {}),
      }),
    });

    const sessionData = await readJsonResponse(sessionResponse);

    if (!sessionResponse.ok) {
      return NextResponse.json(
        {
          success: false,
          error: getResponseError(
            sessionData,
            'Failed to start backend session'
          ),
        },
        { status: sessionResponse.status }
      );
    }

    if (typeof sessionData?.agent_id !== 'string') {
      return NextResponse.json(
        {
          success: false,
          error: 'The interview backend returned an invalid session response.',
        },
        { status: 502 }
      );
    }

    return NextResponse.json({
      success: true,
      token: tokenData.token,
      apiKey: tokenData.api_key,
      callId,
      agentId: sessionData.agent_id,
    });
  } catch (error) {
    console.error('Could not connect to the interview backend:', error);

    const isTimeout =
      error instanceof Error &&
      (error.name === 'AbortError' || error.message.includes('timed out'));

    return NextResponse.json(
      {
        success: false,
        error: isTimeout
          ? 'The interview backend request timed out. Check that the backend is running and try again.'
          : 'Could not reach the interview backend. Check that it is running and that the backend URL is correct.',
      },
      { status: 503 }
    );
  }
}
