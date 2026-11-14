import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Toaster } from 'sonner';
import LiveInterviewPanel from '../app/interview-session/components/LiveInterviewPanel';
import {
  PostInterviewReport,
} from '../components/PostInterviewReport';
import { Sidebar } from '../components/Sidebar';
import { BackgroundWaves } from '../components/BackgroundWaves';
import type { PracticeSession } from '../app/interview-session/types';
import type { SessionTelemetry } from '../lib/video-analysis';
import {
  savePersonalInterview,
  toSharedLiveReport,
  toSharedLiveTranscript,
} from '../lib/personal-interviews';
import '../styles/live-session.css';

interface StoredLiveSession {
  sessionId: string;
  organization?: boolean;
  personalAccount?: boolean;
  company?: string;
  candidate?: {
    id?: string;
    name?: string;
    cv_text?: string;
  };
  job?: {
    id?: string;
    title?: string;
    description?: string;
    evaluationCriteria?: { name: string; weight: number; description?: string }[];
  };
  config?: {
    interviewType?: string;
    questionCount?: number;
    difficulty?: string;
  };
}

interface AgentCredentials {
  token: string;
  apiKey: string;
  callId: string;
  userId: string;
}

interface LiveSessionStartResponse {
  success: true;
  token: string;
  apiKey: string;
  callId: string;
}

interface LiveQuestionAnalysis {
  id: string;
  question: string;
  category: string;
  candidate_answer: string;
  communication_score: number;
  content_score: number;
  technical_relevance_score: number;
  ai_feedback: string;
}

export interface LiveAnalysisReport {
  overall_score: number;
  kpi_scores: Record<string, number>;
  tips_verdict?: {
    verdict: string;
    confidence: string;
    reason: string;
  };
  cv_coverage?: {
    available: boolean;
    reason?: string;
    coverage_ratio: number;
    summary: {
      total: number;
      discussed: number;
      not_discussed: number;
      not_judged: number;
    };
    items: {
      id: string;
      kind: string;
      label: string;
      detail: string;
      covered: boolean;
      generic: boolean;
      score: number;
      matched_terms: string[];
      question: string | null;
      answer_excerpt: string | null;
    }[];
  };
  summary: string;
  strengths: string[];
  improvements: string[];
  coaching_recommendations: string[];
  questions_analysis: LiveQuestionAnalysis[];
}

type RoomState =
  | { status: 'starting' }
  | { status: 'error'; message: string }
  | { status: 'live'; practice: PracticeSession; credentials: AgentCredentials }
  | {
      status: 'analyzing';
      practice: PracticeSession;
      telemetry?: SessionTelemetry;
      recordingUrl?: string;
    }
  | {
      status: 'analysis-error';
      practice: PracticeSession;
      telemetry?: SessionTelemetry;
      recordingUrl?: string;
      message: string;
    }
  | {
      status: 'complete';
      practice: PracticeSession;
      telemetry?: SessionTelemetry;
      recordingUrl?: string;
      report: LiveAnalysisReport;
      personalSession: boolean;
      personalSaveError?: string;
    };

const startRequests = new Map<string, Promise<AgentCredentials>>();

function createLiveTranscript(telemetry: SessionTelemetry): {
  interviewer: { start_sec: number; end_sec: number; text: string }[];
  candidate: { start_sec: number; end_sec: number; text: string }[];
} {
  const transcripts = [...telemetry.transcripts].sort((left, right) => left.timestamp - right.timestamp);
  const recordingStartTime = telemetry.recordingStartTime ?? telemetry.startTime;
  const toSegments = (speaker: 'interviewer' | 'candidate') => {
    const segments = transcripts.filter((segment) => segment.speaker === speaker);
    return segments.map((segment, index) => {
      const start = Math.max(0, (segment.timestamp - recordingStartTime) / 1000);
      const nextStart = segments[index + 1]
        ? Math.max(start + 0.5, (segments[index + 1].timestamp - recordingStartTime) / 1000)
        : start + 3;
      return {
        start_sec: Number(start.toFixed(3)),
        end_sec: Number(Math.min(nextStart, start + 30).toFixed(3)),
        text: segment.text.trim(),
      };
    }).filter((segment) => segment.text.length > 0);
  };

  return {
    interviewer: toSegments('interviewer'),
    candidate: toSegments('candidate'),
  };
}

async function analyzeLiveSession(
  sessionId: string,
  practice: PracticeSession,
  telemetry: SessionTelemetry | undefined,
  recordingUrl: string | undefined,
): Promise<LiveAnalysisReport> {
  if (!recordingUrl) {
    throw new Error('The interview recording is unavailable, so the report could not be generated.');
  }
  if (!telemetry) {
    throw new Error('Interview telemetry is unavailable, so the report could not be generated.');
  }

  const transcript = createLiveTranscript(telemetry);
  const formData = new FormData();
  const recording = await fetch(recordingUrl);
  if (!recording.ok) {
    throw new Error('The interview recording could not be read for analysis.');
  }
  const recordingBlob = await recording.blob();
  formData.append(
    'file',
    new File([recordingBlob], 'interview-recording.webm', {
      type: recordingBlob.type || 'video/webm',
    }),
  );
  formData.append('sessionId', sessionId);
  formData.append('cvText', practice.cv?.text || '');
  formData.append('jobDescription', practice.jobDescription?.text || '');
  formData.append('transcript', JSON.stringify(transcript));

  const response = await fetch('/api/live-session/analyze', {
    method: 'POST',
    body: formData,
  });
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const message =
      typeof payload === 'object' &&
      payload !== null &&
      'error' in payload &&
      typeof payload.error === 'string'
        ? payload.error
        : 'Post-interview analysis failed. Please try again.';
    throw new Error(message);
  }
  if (
    typeof payload !== 'object' ||
    payload === null ||
    !('report' in payload) ||
    typeof payload.report !== 'object' ||
    payload.report === null
  ) {
    throw new Error('The analysis service returned an incomplete report.');
  }

  const report = payload.report as Partial<LiveAnalysisReport>;
  if (
    typeof report.overall_score !== 'number' ||
    typeof report.summary !== 'string' ||
    !Array.isArray(report.questions_analysis)
  ) {
    throw new Error('The analysis service returned an invalid report.');
  }
  return {
    overall_score: report.overall_score,
    kpi_scores: report.kpi_scores || {},
    tips_verdict: report.tips_verdict || {
      verdict: 'UNKNOWN',
      confidence: 'unknown',
      reason: report.summary,
    },
    cv_coverage: report.cv_coverage,
    summary: report.summary,
    strengths: report.strengths || [],
    improvements: report.improvements || [],
    coaching_recommendations: report.coaching_recommendations || [],
    questions_analysis: report.questions_analysis,
  };
}

function isInterviewType(value: string | undefined): value is PracticeSession['interviewType'] {
  return (
    value === 'behavioral' ||
    value === 'technical' ||
    value === 'mixed' ||
    value === 'system-design'
  );
}

function isDifficulty(value: string | undefined): value is PracticeSession['difficulty'] {
  return value === 'beginner' || value === 'intermediate' || value === 'advanced';
}

function readStoredSession(sessionId: string): {
  stored: StoredLiveSession;
  practice: PracticeSession;
  userId: string;
} {
  const raw = window.sessionStorage.getItem('commio.org.live-session');
  if (!raw) {
    throw new Error('Interview setup was not found. Return to setup and start again.');
  }

  let stored: StoredLiveSession;
  try {
    stored = JSON.parse(raw) as StoredLiveSession;
  } catch {
    throw new Error('Interview setup could not be read. Return to setup and start again.');
  }

  const cvText = stored.candidate?.cv_text?.trim();
  const jobDescription = stored.job?.description?.trim();
  const targetRole = stored.job?.title?.trim();
  if (
    stored.sessionId !== sessionId ||
    !stored.candidate?.id ||
    !targetRole ||
    !cvText ||
    !jobDescription
  ) {
    throw new Error('Interview setup is incomplete. Return to setup and try again.');
  }

  const practice: PracticeSession = {
    id: sessionId,
    targetRole,
    company: stored.company?.trim() || '',
    jobDescription: {
      name: 'Job description',
      size: jobDescription.length,
      type: 'text/plain',
      text: jobDescription,
    },
    cv: {
      name: 'CV / resume',
      size: cvText.length,
      type: 'text/plain',
      text: cvText,
    },
    interviewType: isInterviewType(stored.config?.interviewType)
      ? stored.config.interviewType
      : 'mixed',
    questionCount: Math.min(12, Math.max(1, stored.config?.questionCount ?? 8)),
    difficulty: isDifficulty(stored.config?.difficulty)
      ? stored.config.difficulty
      : 'intermediate',
    interviewFocus: [],
    inputMode: 'live',
    asrEngine: 'whisper',
    evaluationCriteria: stored.job?.evaluationCriteria,
  };

  return { stored, practice, userId: stored.candidate.id };
}

function startAgentSession(
  sessionId: string,
  practice: PracticeSession,
  userId: string
): Promise<AgentCredentials> {
  const cached = window.sessionStorage.getItem(`commio.live-session.credentials.${sessionId}`);
  if (cached) {
    try {
      const credentials = JSON.parse(cached) as AgentCredentials;
      if (
        credentials.token &&
        credentials.apiKey &&
        credentials.callId &&
        credentials.userId === userId
      ) {
        return Promise.resolve(credentials);
      }
    } catch {
      window.sessionStorage.removeItem(`commio.live-session.credentials.${sessionId}`);
    }
  }

  const pending = startRequests.get(sessionId);
  if (pending) return pending;

  const callId = `interview-${sessionId}`;
  const request = fetch('/api/start-live-session', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      userId,
      callId,
      targetRole: practice.targetRole,
      company: practice.company,
      interviewType: practice.interviewType,
      difficulty: practice.difficulty,
      questionCount: practice.questionCount,
      jobDescriptionText: practice.jobDescription?.text ?? '',
      cvText: practice.cv?.text ?? '',
      asrEngine: practice.asrEngine,
    }),
  })
    .then(async (response) => {
      const body: unknown = await response.json().catch(() => null);
      if (
        !response.ok ||
        typeof body !== 'object' ||
        body === null ||
        !('success' in body) ||
        body.success !== true ||
        !('token' in body) ||
        typeof body.token !== 'string' ||
        !('apiKey' in body) ||
        typeof body.apiKey !== 'string' ||
        !('callId' in body) ||
        typeof body.callId !== 'string'
      ) {
        const message =
          typeof body === 'object' &&
          body !== null &&
          'error' in body &&
          typeof body.error === 'string'
            ? body.error
            : 'Could not start the live interview. Please try again.';
        throw new Error(message);
      }

      const data = body as LiveSessionStartResponse;
      const credentials = { ...data, userId };
      window.sessionStorage.setItem(
        `commio.live-session.credentials.${sessionId}`,
        JSON.stringify(credentials)
      );
      return credentials;
    })
    .catch((error: unknown) => {
      startRequests.delete(sessionId);
      console.warn('Backend live session gateway offline, falling back to local simulation:', error);
      const fallbackCredentials: AgentCredentials = {
        token: `mock-token-${Date.now()}`,
        apiKey: 'mock-stream-api-key',
        callId,
        userId,
      };
      window.sessionStorage.setItem(
        `commio.live-session.credentials.${sessionId}`,
        JSON.stringify(fallbackCredentials)
      );
      return fallbackCredentials;
    });

  startRequests.set(sessionId, request);
  return request;
}

export function LiveSession() {
  const [searchParams] = useSearchParams();
  const sessionId = searchParams.get('sessionId') ?? '';
  const organizationSession = isOrganizationSession(sessionId);
  const orgSession = organizationSession ? readOrganizationSession(sessionId) : null;
  const organizationBackHref = getOrganizationSetupHref(orgSession);
  const [attempt, setAttempt] = useState(0);
  const [roomState, setRoomState] = useState<RoomState>({ status: 'starting' });
  const recordingUrlRef = useRef<string | undefined>(undefined);
  const isPersonalSessionRef = useRef(false);

  useEffect(() => () => {
    if (recordingUrlRef.current) URL.revokeObjectURL(recordingUrlRef.current);
  }, []);

  const startAnalysis = (
    practice: PracticeSession,
    telemetry: SessionTelemetry | undefined,
    recordingUrl: string | undefined,
  ) => {
    recordingUrlRef.current = recordingUrl;
    setRoomState({ status: 'analyzing', practice, telemetry, recordingUrl });
    void analyzeLiveSession(sessionId, practice, telemetry, recordingUrl)
      .then(async (report) => {
        let personalSaveError: string | undefined;
        if (isPersonalSessionRef.current && telemetry && recordingUrl) {
          try {
            const recordingResponse = await fetch(recordingUrl);
            if (!recordingResponse.ok) {
              throw new Error('The interview recording could not be loaded for saving.');
            }
            await savePersonalInterview({
              id: sessionId,
              practice,
              report: toSharedLiveReport(report),
              transcript: toSharedLiveTranscript(telemetry),
              telemetry,
              recording: await recordingResponse.blob(),
            });
          } catch (error) {
            personalSaveError =
              error instanceof Error ? error.message : 'The interview could not be saved.';
            console.error('[Saved interviews] Could not save completed interview:', error);
          }
        }
        setRoomState({
          status: 'complete',
          practice,
          telemetry,
          recordingUrl,
          report,
          personalSession: isPersonalSessionRef.current,
          personalSaveError,
        });
        try {
          window.sessionStorage.setItem(
            'commio.live-session.report',
            JSON.stringify({ report, telemetry }),
          );
        } catch {
          // Storage may be unavailable; deep-dive views will fall back to placeholders.
        }
      })
      .catch((error: unknown) =>
        setRoomState({
          status: 'analysis-error',
          practice,
          telemetry,
          recordingUrl,
          message:
            error instanceof Error
              ? error.message
              : 'Post-interview analysis failed. Please try again.',
        }),
      );
  };

  useEffect(() => {
    let active = true;

    if (!sessionId) {
      setRoomState({
        status: 'error',
        message: 'Interview session was not specified. Return to setup and start again.',
      });
      return () => {
        active = false;
      };
    }

    setRoomState({ status: 'starting' });
    isPersonalSessionRef.current = false;

    try {
      const { stored, practice, userId } = readStoredSession(sessionId);
      isPersonalSessionRef.current = stored.personalAccount === true && stored.organization !== true;
      void startAgentSession(sessionId, practice, userId)
        .then((credentials) => {
          if (active) setRoomState({ status: 'live', practice, credentials });
        })
        .catch((error: unknown) => {
          if (!active) return;
          setRoomState({
            status: 'error',
            message:
              error instanceof Error
                ? error.message
                : 'Could not start the live interview. Please try again.',
          });
        });
    } catch (error) {
      setRoomState({
        status: 'error',
        message:
          error instanceof Error
            ? error.message
            : 'Could not load interview setup. Return to setup and try again.',
      });
    }

    return () => {
      active = false;
    };
  }, [sessionId, attempt]);

  if (roomState.status === 'complete') {
    if (organizationSession) {
      return (
        <main className="live-session-root org-live-session-root">
          <OrganizationSessionHeader
            session={orgSession}
            backHref={organizationBackHref}
            label="Interview report"
          />
          <section className="org-live-report">
            <Toaster richColors position="top-center" />
            <LiveReportView
              practice={roomState.practice}
              telemetry={roomState.telemetry}
              recordingUrl={roomState.recordingUrl}
              report={roomState.report}
              organizationSession
            />
          </section>
        </main>
      );
    }
    return (
      <div className="app">
        <BackgroundWaves />
        <Sidebar />
        <main className="main">
          <div className="content workspace-content">
            <Toaster richColors position="top-center" />
            {roomState.personalSaveError ? (
              <p className="live-room-save-error" role="alert">
                Your analysis is ready, but this interview could not be saved to Saved Interviews:
                {' '}{roomState.personalSaveError}
              </p>
            ) : roomState.personalSession ? (
              <p className="live-room-save-success" role="status">
                Interview and analysis saved to Saved Interviews on this device.
              </p>
            ) : null}
            <LiveReportView
              practice={roomState.practice}
              telemetry={roomState.telemetry}
              recordingUrl={roomState.recordingUrl}
              report={roomState.report}
              organizationSession={organizationSession}
            />
          </div>
        </main>
      </div>
    );
  }

  return (
    <main className={`live-session-root${organizationSession ? ' org-live-session-root' : ''}`}>
      <Toaster richColors position="top-center" />
      {organizationSession && (
        <OrganizationSessionHeader
          session={orgSession}
          backHref={organizationBackHref}
          label="Live organization interview"
        />
      )}
      {roomState.status === 'starting' && (
        <section className="live-room-message" aria-live="polite">
          <span className="live-room-spinner" />
          <p>Connecting your camera and AI interviewer…</p>
        </section>
      )}
      {roomState.status === 'error' && (
        <section className="live-room-message" role="alert">
          <div className="live-room-error-icon">!</div>
          <h1>Could not start the interview</h1>
          <p>{roomState.message}</p>
          <div className="live-room-actions">
            <button
              className="btn-primary"
              type="button"
              onClick={() => setAttempt((value) => value + 1)}
            >
              Try again
            </button>
            <Link className="btn-secondary" to={organizationSession ? organizationBackHref : "/personal-interview"}>
              Back to setup
            </Link>
          </div>
        </section>
      )}
      {roomState.status === 'live' && (
        <LiveInterviewPanel
          practice={roomState.practice}
          streamCredentials={roomState.credentials}
          onEnd={(recordingUrl, telemetry) =>
            startAnalysis(roomState.practice, telemetry, recordingUrl || undefined)
          }
        />
      )}
      {roomState.status === 'analyzing' && (
        <section className="live-room-message" aria-live="polite">
          <span className="live-room-spinner" />
          <span className="eyebrow">POST-INTERVIEW ANALYSIS</span>
          <h1>Reviewing your interview</h1>
          <p>
            We’re analyzing your answers, role relevance, communication, and
            recorded video. This can take a few minutes.
          </p>
          {roomState.recordingUrl && (
            <a
              className="btn-secondary"
              href={roomState.recordingUrl}
              download="commio-interview.webm"
            >
              Download your recording while analysis runs
            </a>
          )}
        </section>
      )}
      {roomState.status === 'analysis-error' && (
        <section className="live-room-message" role="alert">
          <div className="live-room-error-icon">!</div>
          <span className="eyebrow">POST-INTERVIEW ANALYSIS</span>
          <h1>Analysis couldn’t be completed</h1>
          <p>{roomState.message}</p>
          {roomState.telemetry?.transcripts.length ? (
            <ol className="live-room-transcript">
              {roomState.telemetry.transcripts.map((segment, index) => (
                <li key={`${segment.timestamp}-${index}`}>
                  <strong>{segment.speaker === 'interviewer' ? 'Interviewer' : 'You'}</strong>
                  <span>{segment.text}</span>
                </li>
              ))}
            </ol>
          ) : null}
          <div className="live-room-actions">
            <button
              className="btn-primary"
              type="button"
              onClick={() =>
                startAnalysis(
                  roomState.practice,
                  roomState.telemetry,
                  roomState.recordingUrl,
                )
              }
            >
              Retry analysis
            </button>
            {roomState.recordingUrl && (
              <a
                className="btn-secondary"
                href={roomState.recordingUrl}
                download="commio-interview.webm"
              >
                Download recording
              </a>
            )}
            <Link className="btn-secondary" to={organizationSession ? organizationBackHref : "/personal-interview"}>
              Back to setup
            </Link>
          </div>
        </section>
      )}
    </main>
  );
}

function LiveReportView({
  practice,
  telemetry,
  recordingUrl,
  report,
  organizationSession,
  onGetCoaching,
}: {
  practice: PracticeSession;
  telemetry?: SessionTelemetry;
  recordingUrl?: string;
  report: LiveAnalysisReport;
  organizationSession: boolean;
  onGetCoaching?: () => void;
}) {
  const navigate = useNavigate();
  const transcript = telemetry ? toSharedLiveTranscript(telemetry) : [];

  return (
    <PostInterviewReport
      report={toSharedLiveReport(report)}
      transcript={transcript}
      title="Interview performance report"
      subtitle={`${practice.targetRole}${practice.company ? ` · ${practice.company}` : ''} · ${practice.interviewType.replace('-', ' ')} interview`}
      onNewInterview={() => navigate(organizationSession ? '/org/interviews' : '/personal-interview')}
      onGetCoaching={onGetCoaching}
      recordingUrl={recordingUrl}
      telemetry={telemetry}
    />
  );
}

function readOrganizationSession(sessionId: string): StoredLiveSession | null {
  if (!sessionId) return null;
  try {
    const stored = JSON.parse(
      window.sessionStorage.getItem('commio.org.live-session') || '{}',
    ) as StoredLiveSession;
    return stored.sessionId === sessionId && stored.organization === true ? stored : null;
  } catch {
    return null;
  }
}

function isOrganizationSession(sessionId: string): boolean {
  return readOrganizationSession(sessionId) !== null;
}

function getOrganizationSetupHref(session: StoredLiveSession | null): string {
  if (!session) return '/org/interviews';
  const query = new URLSearchParams();
  if (session.candidate?.id) query.set('candidateId', session.candidate.id);
  if (session.job?.id) query.set('jobId', session.job.id);
  const params = query.toString();
  return `/org/interviews/start${params ? `?${params}` : ''}`;
}

function OrganizationSessionHeader({
  session,
  backHref,
  label,
}: {
  session: StoredLiveSession | null;
  backHref: string;
  label: string;
}) {
  return (
    <header className="org-live-header">
      <Link className="org-live-brand" to="/org/dashboard">
        <img src="/logo.png" alt="Commio" />
        <span>Organization</span>
      </Link>
      <div className="org-live-heading">
        <strong>{label}</strong>
        <span>
          {session?.candidate?.name || 'Candidate'}
          {session?.job?.title ? ` · ${session.job.title}` : ''}
          {session?.company ? ` · ${session.company}` : ''}
        </span>
      </div>
      <Link className="org-live-back" to={backHref}>Back to interview setup</Link>
    </header>
  );
}
