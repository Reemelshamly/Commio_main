import type { PostInterviewReportData, PostInterviewTranscriptTurn } from '../components/PostInterviewReport';
import type { LiveAnalysisReport } from '../pages/LiveSession';
import type { PracticeSession } from '../app/interview-session/types';
import type { SessionTelemetry } from './video-analysis';

const DATABASE_NAME = 'commio-personal-interviews';
const DATABASE_VERSION = 2;
const INTERVIEW_STORE = 'interviews';
const RECORDING_STORE = 'recordings';
const CV_STORE = 'remembered-cv';

export interface SavedPersonalInterview {
  id: string;
  ownerId: string;
  createdAt: string;
  role: string;
  company: string;
  interviewType: PracticeSession['interviewType'];
  difficulty: PracticeSession['difficulty'];
  report: PostInterviewReportData;
  transcript: PostInterviewTranscriptTurn[];
  telemetry?: SessionTelemetry;
}

interface StoredInterview extends SavedPersonalInterview {
  key: string;
}

interface LegacyStoredInterview extends Omit<StoredInterview, 'report' | 'transcript'> {
  report: PostInterviewReportData | LiveAnalysisReport;
  transcript?: PostInterviewTranscriptTurn[];
}

interface StoredRecording {
  key: string;
  blob: Blob;
}

export interface RememberedPersonalCv {
  file: File;
  text: string;
}

interface StoredPersonalCv {
  key: string;
  blob: Blob;
  name: string;
  type: string;
  lastModified: number;
  text: string;
}

function accountId(): string {
  try {
    const user = JSON.parse(window.sessionStorage.getItem('commioUser') || '{}') as {
      id?: unknown;
      email?: unknown;
    };
    if (typeof user.id === 'string' && user.id.trim()) return user.id.trim().toLowerCase();
    if (typeof user.email === 'string' && user.email.trim()) return user.email.trim().toLowerCase();
  } catch (error) {
    console.warn('Could not identify the signed-in personal account for saved interviews.', error);
  }
  return 'local-account';
}

function recordKey(ownerId: string, id: string): string {
  return `${ownerId}:${id}`;
}

function isLiveAnalysisReport(
  report: PostInterviewReportData | LiveAnalysisReport,
): report is LiveAnalysisReport {
  return 'overall_score' in report && 'questions_analysis' in report;
}

function openDatabase(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    if (!('indexedDB' in window)) {
      reject(new Error('This browser does not support saved interview storage.'));
      return;
    }

    const request = window.indexedDB.open(DATABASE_NAME, DATABASE_VERSION);
    request.onupgradeneeded = () => {
      const database = request.result;
      if (!database.objectStoreNames.contains(INTERVIEW_STORE)) {
        database.createObjectStore(INTERVIEW_STORE, { keyPath: 'key' });
      }
      if (!database.objectStoreNames.contains(RECORDING_STORE)) {
        database.createObjectStore(RECORDING_STORE, { keyPath: 'key' });
      }
      if (!database.objectStoreNames.contains(CV_STORE)) {
        database.createObjectStore(CV_STORE, { keyPath: 'key' });
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error || new Error('Could not open saved interview storage.'));
    request.onblocked = () => reject(new Error('Saved interview storage is blocked by another browser tab.'));
  });
}

function waitForTransaction(transaction: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    transaction.oncomplete = () => resolve();
    transaction.onerror = () =>
      reject(transaction.error || new Error('Could not update saved interviews.'));
    transaction.onabort = () =>
      reject(transaction.error || new Error('The saved interview update was cancelled.'));
  });
}

export async function saveRememberedPersonalCv(cv: RememberedPersonalCv): Promise<void> {
  const key = accountId();
  const database = await openDatabase();
  try {
    const transaction = database.transaction(CV_STORE, 'readwrite');
    transaction.objectStore(CV_STORE).put({
      key,
      blob: cv.file,
      name: cv.file.name,
      type: cv.file.type,
      lastModified: cv.file.lastModified,
      text: cv.text,
    } satisfies StoredPersonalCv);
    await waitForTransaction(transaction);
  } finally {
    database.close();
  }
}

export async function getRememberedPersonalCv(): Promise<RememberedPersonalCv | null> {
  const database = await openDatabase();
  try {
    const transaction = database.transaction(CV_STORE, 'readonly');
    const request = transaction.objectStore(CV_STORE).get(accountId()) as IDBRequest<StoredPersonalCv | undefined>;
    const stored = await new Promise<StoredPersonalCv | undefined>((resolve, reject) => {
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error || new Error('Could not load your remembered CV.'));
    });
    if (!stored) return null;
    const file = new File([stored.blob], stored.name, {
      type: stored.type,
      lastModified: stored.lastModified,
    });
    return { file, text: stored.text };
  } finally {
    database.close();
  }
}

export async function savePersonalInterview(input: {
  id: string;
  practice: Pick<PracticeSession, 'targetRole' | 'company' | 'interviewType' | 'difficulty'>;
  report: PostInterviewReportData;
  transcript: PostInterviewTranscriptTurn[];
  telemetry?: SessionTelemetry;
  recording: Blob;
}): Promise<void> {
  const ownerId = accountId();
  const key = recordKey(ownerId, input.id);
  const interview: StoredInterview = {
    key,
    id: input.id,
    ownerId,
    createdAt: new Date().toISOString(),
    role: input.practice.targetRole,
    company: input.practice.company,
    interviewType: input.practice.interviewType,
    difficulty: input.practice.difficulty,
    report: input.report,
    transcript: input.transcript,
    telemetry: input.telemetry,
  };

  const database = await openDatabase();
  try {
    const transaction = database.transaction([INTERVIEW_STORE, RECORDING_STORE], 'readwrite');
    transaction.objectStore(INTERVIEW_STORE).put(interview);
    transaction.objectStore(RECORDING_STORE).put({ key, blob: input.recording } satisfies StoredRecording);
    await waitForTransaction(transaction);
  } finally {
    database.close();
  }
}

export async function listPersonalInterviews(): Promise<SavedPersonalInterview[]> {
  const ownerId = accountId();
  const database = await openDatabase();
  try {
    const transaction = database.transaction(INTERVIEW_STORE, 'readonly');
    const request = transaction.objectStore(INTERVIEW_STORE).getAll() as IDBRequest<LegacyStoredInterview[]>;
    const interviews = await new Promise<LegacyStoredInterview[]>((resolve, reject) => {
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error || new Error('Could not load saved interviews.'));
    });
    return interviews
      .filter((interview) => interview.ownerId === ownerId)
      .sort((left, right) => right.createdAt.localeCompare(left.createdAt))
      .map(({ key: _key, ...interview }) => {
        const report = isLiveAnalysisReport(interview.report)
          ? toSharedLiveReport(interview.report)
          : interview.report;
        return {
          ...interview,
          report,
          transcript:
            interview.transcript ??
            (interview.telemetry ? toSharedLiveTranscript(interview.telemetry) : []),
        };
      });
  } finally {
    database.close();
  }
}

export async function getPersonalInterviewRecording(id: string): Promise<Blob | null> {
  const key = recordKey(accountId(), id);
  const database = await openDatabase();
  try {
    const transaction = database.transaction(RECORDING_STORE, 'readonly');
    const request = transaction.objectStore(RECORDING_STORE).get(key) as IDBRequest<StoredRecording | undefined>;
    const stored = await new Promise<StoredRecording | undefined>((resolve, reject) => {
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error || new Error('Could not load the saved recording.'));
    });
    return stored?.blob ?? null;
  } finally {
    database.close();
  }
}

export async function deletePersonalInterview(id: string): Promise<void> {
  const key = recordKey(accountId(), id);
  const database = await openDatabase();
  try {
    const transaction = database.transaction([INTERVIEW_STORE, RECORDING_STORE], 'readwrite');
    transaction.objectStore(INTERVIEW_STORE).delete(key);
    transaction.objectStore(RECORDING_STORE).delete(key);
    await waitForTransaction(transaction);
  } finally {
    database.close();
  }
}

export function toSharedLiveReport(report: LiveAnalysisReport): PostInterviewReportData {
  const rawOverallScore = report.overall_score;
  const overallScore =
    typeof rawOverallScore === 'number' && Number.isFinite(rawOverallScore)
      ? Math.round(rawOverallScore <= 10 ? rawOverallScore * 10 : rawOverallScore)
      : undefined;
  const hasVerdict = Boolean(
    report.tips_verdict && report.tips_verdict.verdict.toLowerCase() !== 'unknown',
  );
  const summary = hasVerdict
    ? report.tips_verdict?.reason ?? ''
    : overallScore === undefined
      ? 'An overall practice score was not returned. Review the available skill scores and answer feedback below.'
      : 'An overall practice score is available, but a final coaching summary was not returned.';
  return {
    overallScore,
    scoreDescription:
      overallScore !== undefined
        ? 'Overall score supplied by the interview analysis.'
        : undefined,
    verdict: report.tips_verdict?.verdict ?? '',
    confidence:
      report.tips_verdict?.confidence.toLowerCase() === 'unknown'
        ? ''
        : report.tips_verdict?.confidence ?? '',
    verdictReason: summary,
    kpiScores: report.kpi_scores,
    questions: report.questions_analysis.map((question) => ({
      id: question.id,
      question: question.question,
      category: question.category,
      candidateAnswer: question.candidate_answer,
      communicationScore: question.communication_score,
      contentScore: question.content_score,
      relevanceScore: question.technical_relevance_score,
      feedback: question.ai_feedback,
      feedbackEvidence: question.feedback_evidence,
      feedbackStrength: question.feedback_strength,
      feedbackImprovement: question.feedback_improvement,
      feedbackNextStep: question.feedback_next_step,
      bodyLanguageObservation: question.body_language_observation,
      starBreakdown: question.star_breakdown,
    })),
    summary,
    strengths: report.strengths,
    improvements: report.improvements,
    coachingRecommendations: report.coaching_recommendations,
    timelineEvents: [],
  };
}

export function toSharedLiveTranscript(
  telemetry: SessionTelemetry,
): PostInterviewTranscriptTurn[] {
  const startTime = telemetry.recordingStartTime ?? telemetry.startTime;
  return telemetry.transcripts.map((turn) => ({
    startSeconds: Math.max(0, (turn.timestamp - startTime) / 1000),
    text: turn.text,
    speaker: turn.speaker,
  }));
}

export function toSharedRecordedTranscript(
  transcript: { start: number; text: string; speaker?: 'candidate' | 'interviewer' }[],
): PostInterviewTranscriptTurn[] {
  return transcript.map((turn) => ({
    startSeconds: turn.start,
    text: turn.text,
    speaker: turn.speaker,
  }));
}
