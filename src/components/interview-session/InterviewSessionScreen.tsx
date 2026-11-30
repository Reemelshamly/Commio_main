'use client';

import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import {
  ArrowUp,
  Camera,
  CheckCircle2,
  Clock3,
  FileText,
  Mic,
  Rocket,
  Trash2,
  Video,
} from 'lucide-react';
import {
  createRecordedInterview,
  getRecordedInterviewStatus,
  startRecordedQuestionDetection,
  extractDocument,
  getSessionAnalysis,
  getSessionSpeech,
  uploadRecordedInterviewVideo,
  type FacialAnalysisSummary,
} from '@/lib/recorded-interview-client';
import {
  deletePersonalInterview,
  getRememberedPersonalCv,
  getPersonalInterviewRecording,
  listPersonalInterviews,
  saveRememberedPersonalCv,
  savePersonalInterview,
  toSharedRecordedTranscript,
  type SavedPersonalInterview,
  type RememberedPersonalCv,
} from '@/lib/personal-interviews';
import { PostInterviewReport } from '@/components/PostInterviewReport';
import { withMeasuredEyeContactKpi } from '@/lib/eye-contact-kpi';
import type {
  AsrEngine,
  InterviewType,
  Difficulty,
  InputMode,
  PracticeSession,
} from '@/lib/interview-session-types';
import {
  ASR_ENGINE_LABELS,
  UPLOAD_ASR_ENGINES,
  LIVE_ASR_ENGINES,
} from '@/lib/interview-session-types';
import type { PostInterviewReportData, PostInterviewTranscriptTurn } from '@/components/PostInterviewReport';
import { COACHING_SOURCE_KEY } from '@/lib/personal-coaching';

type TranscriptSegment = {
  start: number;
  end: number;
  text: string;
  speaker?: 'candidate' | 'interviewer';
};

type JobDescription = { file?: File; text: string };
type ExtractedDocument = { file: File; text: string };

type InterviewReport = {
  tips_verdict?: { verdict: string; confidence: string; reason: string };
  kpi_scores?: Record<string, number | null | undefined>;
  question_results?: Array<{
    id: string;
    question: string;
    category: string;
    timestampSeconds?: number;
    durationSeconds?: number;
    candidateAnswer: string;
    communicationScore: number | null;
    contentScore: number | null;
    technicalRelevanceScore: number | null;
    bodyLanguageObservation: string;
    aiFeedback: string;
    feedbackEvidence?: string;
    feedbackStrength?: string;
    feedbackImprovement?: string;
    feedbackNextStep?: string;
    starBreakdown?: {
      situation: boolean;
      task: boolean;
      action: boolean;
      result: boolean;
    };
  }>;
  timeline_events?: Array<{
    id: string;
    timeLabel: string;
    title: string;
    description: string;
    badgeType: string;
  }>;
  behavior_timeline?: Array<{
    start_time: number;
    end_time: number;
    video_metrics: {
      face_presence_ratio: number;
      head_motion_mean: number;
      gaze_stability: number;
    };
  }>;
  summary?: string;
  strengths?: string[];
  improvements?: string[];
  coaching_recommendations?: string[];
};

type Stage =
  | 'uploaded'
  | 'extracting_cv'
  | 'extracting_jd'
  | 'extracting_audio'
  | 'transcribing'
  | 'analyzing_speech'
  | 'detecting_questions'
  | 'analyzing_video'
  | 'matching_cv'
  | 'matching_jd'
  | 'fusing_analysis'
  | 'generating_report'
  | 'completed';

const analysisPhases: { title: string; stages: Stage[] }[] = [
  {
    title: 'Processing video & audio',
    stages: ['uploaded', 'extracting_cv', 'extracting_jd', 'extracting_audio', 'transcribing'],
  },
  {
    title: 'Extracting answers & facial telemetry',
    stages: ['analyzing_speech', 'detecting_questions', 'analyzing_video', 'matching_cv', 'matching_jd'],
  },
  {
    title: 'Generating AI evaluation report',
    stages: ['fusing_analysis', 'generating_report', 'completed'],
  },
];

function toSharedReport(
  report: InterviewReport,
  facialAnalysis?: FacialAnalysisSummary | null,
): PostInterviewReportData {
  const summary = (report.summary || '').replace(/^Verdict:\s*.*?\.\s*/i, '').trim();
  const timelineEvents = (report.timeline_events || []).flatMap((event) => {
    const timeMatch = event.timeLabel.match(/^(?:(\d+):)?(\d{1,2}):(\d{2})$/);
    if (!timeMatch) return [];
    const seconds =
      Number(timeMatch[1] || 0) * 3600 +
      Number(timeMatch[2]) * 60 +
      Number(timeMatch[3]);
    return [{
      id: event.id,
      seconds,
      title: event.title,
      description: event.description,
    }];
  });

  const rawKpiScores = Object.fromEntries(
    Object.entries(report.kpi_scores || {}).filter(
      (entry): entry is [string, number] => typeof entry[1] === 'number',
    ),
  );
  const kpiScores = withMeasuredEyeContactKpi(rawKpiScores, facialAnalysis);
  const kpiValues = Object.values(kpiScores).filter(
    (value): value is number => typeof value === 'number' && Number.isFinite(value),
  );
  let overallScore: number | undefined;
  let scoreDescription: string | undefined;
  if (kpiValues.length > 0) {
    const avg = kpiValues.reduce((a, b) => a + b, 0) / kpiValues.length;
    overallScore = Math.round(avg <= 10 ? avg * 10 : avg);
    scoreDescription = 'Average of available skill scores.';
  } else if (report.question_results?.length) {
    const qScores = report.question_results.flatMap((q) => [
      q.communicationScore,
      q.contentScore,
      q.technicalRelevanceScore,
    ]).filter((s): s is number => typeof s === 'number' && Number.isFinite(s));
    if (qScores.length > 0) {
      const avg = qScores.reduce((a, b) => a + b, 0) / qScores.length;
      overallScore = Math.round(avg <= 10 ? avg * 10 : avg);
      scoreDescription = 'Average of available question scores.';
    }
  }

  return {
    overallScore,
    scoreDescription,
    verdict: report.tips_verdict?.verdict || 'Complete',
    confidence: report.tips_verdict?.confidence || '',
    verdictReason: report.tips_verdict?.reason || '',
    kpiScores,
    questions: (report.question_results || []).map((question) => ({
      id: question.id,
      question: question.question,
      category: question.category,
      timestampSeconds:
        typeof question.timestampSeconds === 'number'
          ? question.timestampSeconds
          : typeof (question as { timestamp_seconds?: number }).timestamp_seconds === 'number'
            ? (question as { timestamp_seconds?: number }).timestamp_seconds
            : typeof (question as { question_start_time?: number }).question_start_time === 'number'
              ? (question as { question_start_time?: number }).question_start_time
              : undefined,
      candidateAnswer: question.candidateAnswer,
      communicationScore: question.communicationScore,
      contentScore: question.contentScore,
      relevanceScore: question.technicalRelevanceScore,
      feedback: question.aiFeedback,
      feedbackEvidence: question.feedbackEvidence,
      feedbackStrength: question.feedbackStrength,
      feedbackImprovement: question.feedbackImprovement,
      feedbackNextStep: question.feedbackNextStep,
      bodyLanguageObservation: question.bodyLanguageObservation,
      starBreakdown: question.starBreakdown,
    })),
    summary,
    strengths: report.strengths || [],
    improvements: report.improvements || [],
    coachingRecommendations: report.coaching_recommendations || [],
    timelineEvents,
    behaviorTimeline: report.behavior_timeline,
    facialAnalysis,
  };
}

function toSharedTranscript(transcript: TranscriptSegment[]): PostInterviewTranscriptTurn[] {
  return transcript.map((segment) => ({
    startSeconds: segment.start,
    text: segment.text,
    speaker: segment.speaker,
  }));
}

function formatSavedInterviewDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? 'Date unavailable'
    : date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : 'The request could not be completed.';
}

async function waitForPoll(delayMs: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(new DOMException('Request was cancelled.', 'AbortError'));
      return;
    }
    let timer: ReturnType<typeof setTimeout>;
    const onAbort = () => {
      window.clearTimeout(timer);
      reject(new DOMException('Request was cancelled.', 'AbortError'));
    };
    timer = window.setTimeout(() => {
      signal.removeEventListener('abort', onAbort);
      resolve();
    }, delayMs);
    signal.addEventListener('abort', onAbort, { once: true });
  });
}

export interface InterviewSessionScreenProps {
  initialSession?: PracticeSession;
}

export default function InterviewSessionScreen({
}: InterviewSessionScreenProps) {
  const navigate = useNavigate();
  const [activeView, setActiveView] = useState<'setup' | 'history'>('setup');
  const [mode, setMode] = useState<InputMode>('live');
  const [role, setRole] = useState('');
  const [company, setCompany] = useState('');
  const [type, setType] = useState<InterviewType>('mixed');
  const [difficulty, setDifficulty] = useState<Difficulty>('intermediate');
  const [questionCount, setQuestionCount] = useState(8);
  const [cv, setCv] = useState<ExtractedDocument | null>(null);
  const [rememberedCv, setRememberedCv] = useState<RememberedPersonalCv | null>(null);
  const [rememberedCvError, setRememberedCvError] = useState<string | null>(null);
  const [jobDescription, setJobDescription] = useState<JobDescription | null>(null);
  const [jobDescriptionInput, setJobDescriptionInput] = useState<'upload' | 'text'>('upload');
  const [video, setVideo] = useState<File | null>(null);
  const [liveAsrEngine, setLiveAsrEngine] = useState<AsrEngine>('whisper');
  const [uploadAsrEngine, setUploadAsrEngine] = useState<AsrEngine>('whisper');
  const [documentLoading, setDocumentLoading] = useState<'cv' | 'jd' | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [sessionId, setSessionId] = useState('');
  const [stage, setStage] = useState<Stage>('uploaded');
  const [completedStages, setCompletedStages] = useState<Stage[]>([]);
  const [report, setReport] = useState<InterviewReport | null>(null);
  const [facialAnalysis, setFacialAnalysis] = useState<FacialAnalysisSummary | null>(null);
  const [reportSaved, setReportSaved] = useState(false);
  const [transcript, setTranscript] = useState<TranscriptSegment[]>([]);
  const [savedInterviews, setSavedInterviews] = useState<SavedPersonalInterview[]>([]);
  const [selectedSavedId, setSelectedSavedId] = useState<string | null>(null);
  const [savedFacialAnalysis, setSavedFacialAnalysis] = useState<FacialAnalysisSummary | null>(null);
  const [savedRecording, setSavedRecording] = useState<{ id: string; url: string }>();
  const [savedError, setSavedError] = useState<string | null>(null);
  const [savedLoading, setSavedLoading] = useState(true);
  const [selectedForDeletion, setSelectedForDeletion] = useState<Set<string>>(new Set());
  const startedAnalysisRef = useRef(false);
  const facialRefreshSessionRef = useRef<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const selectedSavedInterview = savedInterviews.find((item) => item.id === selectedSavedId);
  const selectedRecordingUrl =
    selectedSavedId && savedRecording?.id === selectedSavedId ? savedRecording.url : undefined;

  useEffect(() => () => abortRef.current?.abort(), []);

  useEffect(() => {
    if (
      !report ||
      !sessionId ||
      facialAnalysis?.events !== undefined ||
      facialRefreshSessionRef.current === sessionId
    ) return;
    facialRefreshSessionRef.current = sessionId;
    const controller = new AbortController();
    void getRecordedInterviewStatus(sessionId, controller.signal)
      .then((update) => {
        if (update.facial_analysis) setFacialAnalysis(update.facial_analysis);
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          console.warn('Could not refresh recorded facial analysis:', reason);
        }
      });
    return () => controller.abort();
  }, [facialAnalysis, report, sessionId]);

  useEffect(() => {
    if (!selectedSavedInterview) {
      setSavedFacialAnalysis(null);
      return;
    }

    const embeddedFacialAnalysis = selectedSavedInterview.report.facialAnalysis ?? null;
    setSavedFacialAnalysis(embeddedFacialAnalysis);
    if (embeddedFacialAnalysis?.events !== undefined) return;

    const controller = new AbortController();
    void getRecordedInterviewStatus(selectedSavedInterview.id, controller.signal)
      .then((update) => {
        if (update.facial_analysis) setSavedFacialAnalysis(update.facial_analysis);
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          console.warn('Could not refresh saved facial analysis:', reason);
        }
      });
    return () => controller.abort();
  }, [selectedSavedInterview]);

  const refreshSavedInterviews = async () => {
    try {
      setSavedInterviews(await listPersonalInterviews());
      setSavedError(null);
    } catch (reason) {
      setSavedError(errorText(reason));
    } finally {
      setSavedLoading(false);
    }
  };

  useEffect(() => {
    let active = true;
    void listPersonalInterviews()
      .then((items) => {
        if (active) setSavedInterviews(items);
      })
      .catch((reason: unknown) => {
        if (active) setSavedError(errorText(reason));
      })
      .finally(() => {
        if (active) setSavedLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    void getRememberedPersonalCv()
      .then((savedCv) => {
        if (active) setRememberedCv(savedCv);
      })
      .catch((reason: unknown) => {
        if (active) setRememberedCvError(errorText(reason));
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    let objectUrl: string | undefined;
    if (!selectedSavedId) return () => {
      active = false;
    };
    void getPersonalInterviewRecording(selectedSavedId)
      .then((recording) => {
        if (!active || !recording) return;
        objectUrl = URL.createObjectURL(recording);
        setSavedRecording({ id: selectedSavedId, url: objectUrl });
      })
      .catch((reason: unknown) => {
        if (active) setSavedError(errorText(reason));
      });
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [selectedSavedId]);

  const selectDocument = async (kind: 'cv' | 'jd', file?: File) => {
    if (!file) return;
    setError('');
    setDocumentLoading(kind);
    try {
      const text = await extractDocument(file);
      if (kind === 'cv') {
        setCv({ file, text });
        const savedCv = { file, text };
        setRememberedCv(savedCv);
        setRememberedCvError(null);
        void saveRememberedPersonalCv(savedCv).catch((reason: unknown) => {
          const message = errorText(reason);
          setRememberedCvError(`This CV is ready for this session, but could not be remembered: ${message}`);
          console.error('[Interview setup] Could not remember the uploaded CV:', reason);
        });
      } else {
        setJobDescription({ file, text });
      }
    } catch (reason) {
      setError(errorText(reason));
      if (kind === 'cv') setCv(null);
      else setJobDescription(null);
    } finally {
      setDocumentLoading(null);
    }
  };

  const startLiveInterview = () => {
    if (!role.trim() || !cv || !jobDescription?.text.trim()) {
      setError('Add the target role, CV, and job description before starting.');
      return;
    }
    const id = `personal-${crypto.randomUUID()}`;
    const session = {
      sessionId: id,
      personalAccount: true,
      company: company.trim(),
      candidate: {
        id: `candidate-${crypto.randomUUID()}`,
        name: 'Reem Mousa',
        cv_text: cv.text,
      },
      job: {
        id: `role-${crypto.randomUUID()}`,
        title: role.trim(),
        description: jobDescription.text,
      },
      config: {
        interviewType: type,
        questionCount,
        difficulty,
        asrEngine: liveAsrEngine,
      },
    };
    window.sessionStorage.setItem(
      'commio.org.live-session',
      JSON.stringify(session),
    );
    navigate(`/live-session?sessionId=${encodeURIComponent(id)}`);
  };

  const startRecordedAnalysis = async () => {
    if (!role.trim() || !cv || !jobDescription?.text.trim() || !video) {
      setError('Add the role, CV, job description, and interview video before analysis.');
      return;
    }
    setBusy(true);
    setError('');
    setSavedError(null);
    setSelectedSavedId(null);
    setReport(null);
    setFacialAnalysis(null);
    setReportSaved(false);
    setTranscript([]);
    setCompletedStages([]);
    setStage('uploaded');
    startedAnalysisRef.current = false;
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      const created = await createRecordedInterview({
        role: role.trim(),
        company: company.trim(),
        jobDescription: jobDescription.text,
        cvFile: cv.file,
        asrEngine: uploadAsrEngine,
      });
      if (!created.session_id || created.status === 'error') {
        throw new Error(
          created.error || 'The analysis service did not create a session.',
        );
      }
      setSessionId(created.session_id);

      // Upload the recording through the recorded-interview backend so it
      // extracts audio and runs the processing pipeline for this session.
      try {
        await uploadRecordedInterviewVideo(created.session_id, video);
      } catch (uploadError) {
        throw new Error(
          uploadError instanceof Error
            ? `Could not upload recording: ${uploadError.message}`
            : 'Could not upload recording.'
        );
      }

      while (!controller.signal.aborted) {
        const update = await getRecordedInterviewStatus(created.session_id, controller.signal);
        setStage(update.status === 'error' ? 'uploaded' : (update.status as Stage));
        setCompletedStages((update.completedStages ?? []) as Stage[]);
        setFacialAnalysis(update.facial_analysis ?? null);
        if (update.status === 'error')
          throw new Error(update.error || 'Interview processing failed.');

        if (update.tipsReady && !startedAnalysisRef.current) {
          startedAnalysisRef.current = true;
          await startRecordedQuestionDetection(created.session_id);
        }
        if (update.status === 'completed') {
          const result = await getSessionAnalysis(created.session_id);
          if (result.status !== 'completed' || !result.analysis) {
            throw new Error(
              result.error?.message || 'The completed report could not be loaded.',
            );
          }
          let completedTranscript: TranscriptSegment[] = [];
          try {
            const speech = await getSessionSpeech(created.session_id);
            completedTranscript = (speech.transcript?.segments || []) as TranscriptSegment[];
            setTranscript(completedTranscript);
          } catch (transcriptError) {
            console.warn(
              'The report was ready, but the detailed transcript could not be loaded:',
              transcriptError,
            );
          }
          setReport(result.analysis as InterviewReport);
          try {
            await savePersonalInterview({
              id: created.session_id,
              practice: {
                targetRole: role.trim(),
                company: company.trim(),
                interviewType: type,
                difficulty,
              },
              report: toSharedReport(result.analysis as InterviewReport, update.facial_analysis),
              transcript: toSharedRecordedTranscript(completedTranscript),
              recording: video,
            });
            setReportSaved(true);
            await refreshSavedInterviews();
          } catch (reason) {
            const message = errorText(reason);
            setSavedError(`Analysis is ready, but this interview could not be saved: ${message}`);
            console.error('[Saved interviews] Could not save recorded interview:', reason);
          }
          setBusy(false);
          return;
        }
        await waitForPoll(1500, controller.signal);
      }
    } catch (reason) {
      if (!controller.signal.aborted) setError(errorText(reason));
    } finally {
      setBusy(false);
    }
  };

  const cancelAnalysis = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setBusy(false);
  };

  const reset = () => {
    cancelAnalysis();
    setError('');
    setSavedError(null);
    setReport(null);
    setFacialAnalysis(null);
    setReportSaved(false);
    setTranscript([]);
    setSelectedSavedId(null);
    setSessionId('');
    setStage('uploaded');
    setCompletedStages([]);
    startedAnalysisRef.current = false;
  };

  const deleteSavedInterview = async (interview: SavedPersonalInterview) => {
    const title = `${interview.role}${interview.company ? ` · ${interview.company}` : ''}`;
    if (!window.confirm(`Delete the saved interview "${title}" and its recording?`)) return;
    try {
      await deletePersonalInterview(interview.id);
      if (selectedSavedId === interview.id) setSelectedSavedId(null);
      setSelectedForDeletion((prev) => {
        if (!prev.has(interview.id)) return prev;
        const next = new Set(prev);
        next.delete(interview.id);
        return next;
      });
      await refreshSavedInterviews();
    } catch (reason) {
      setSavedError(errorText(reason));
    }
  };

  const toggleSelectForDeletion = (id: string) => {
    setSelectedForDeletion((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const allInterviewsSelected =
    savedInterviews.length > 0 && savedInterviews.every((item) => selectedForDeletion.has(item.id));

  const someInterviewsSelected = selectedForDeletion.size > 0;

  const toggleSelectAll = () => {
    setSelectedForDeletion((prev) => {
      if (savedInterviews.every((item) => prev.has(item.id))) return new Set();
      return new Set(savedInterviews.map((item) => item.id));
    });
  };

  const deleteSelectedInterviews = async () => {
    const ids = Array.from(selectedForDeletion);
    if (ids.length === 0) return;
    const label = `${ids.length} selected saved interview${ids.length > 1 ? 's' : ''}`;
    if (!window.confirm(`Delete ${label} and their recordings?`)) return;
    try {
      await Promise.all(ids.map((id) => deletePersonalInterview(id)));
      setSelectedForDeletion(new Set());
      if (selectedSavedId && ids.includes(selectedSavedId)) setSelectedSavedId(null);
      await refreshSavedInterviews();
    } catch (reason) {
      setSavedError(errorText(reason));
    }
  };

  const openSavedCoaching = (interview: SavedPersonalInterview) => {
    try {
      window.sessionStorage.setItem(
        COACHING_SOURCE_KEY,
        JSON.stringify({
          report: interview.report,
          interviewTitle: `${interview.role}${interview.company ? ` · ${interview.company}` : ''}`,
          role: interview.role,
          company: interview.company,
          createdAt: interview.createdAt,
        }),
      );
      navigate('/coaching');
    } catch (reason) {
      toast.error(`Could not open coaching: ${errorText(reason)}`);
    }
  };

  const readyToLaunch =
    Boolean(role.trim()) &&
    Boolean(cv) &&
    Boolean(jobDescription?.text.trim()) &&
    Boolean(mode !== 'recorded' || video) &&
    !documentLoading;
  const estimatedDuration = `${Math.max(5, questionCount * 2 - 1)}–${questionCount * 2 + 4} mins`;

  return (
    <main className="personal-shell">
      <header className="personal-header">
        <span className="personal-header-label">PERSONAL ACCOUNT / INTERVIEW</span>
        <div className="personal-header-actions">
          <a className="header-back" href="/dashboard">
            Back to dashboard
          </a>
        </div>
      </header>

      {!busy && !report && activeView === 'history' && selectedSavedInterview && (
        <section className="setup-page saved-interview-report">
          <button
            type="button"
            className="saved-interviews-back"
            onClick={() => {
              setSavedRecording(undefined);
              setSelectedSavedId(null);
              setSavedError(null);
            }}
          >
            Back to History &amp; Reports
          </button>
          {savedError && <p className="saved-interviews-error" role="alert">{savedError}</p>}
          <PostInterviewReport
            report={selectedSavedInterview.report}
            transcript={selectedSavedInterview.transcript}
            title="Interview performance report"
            subtitle={`${selectedSavedInterview.role}${selectedSavedInterview.company ? ` · ${selectedSavedInterview.company}` : ''} · ${formatSavedInterviewDate(selectedSavedInterview.createdAt)}`}
            onNewInterview={reset}
            onGetCoaching={() => openSavedCoaching(selectedSavedInterview)}
            recordingUrl={selectedRecordingUrl}
            telemetry={selectedSavedInterview.telemetry}
            facialAnalysis={savedFacialAnalysis}
          />
        </section>
      )}

      {!busy && !report && !selectedSavedInterview && (
        <section className="setup-page">
          <div className="page-intro">
            <span className="eyebrow">PERSONAL INTERVIEW</span>
            <h1>{activeView === 'setup' ? 'Set up your next interview' : 'History & Reports'}</h1>
            <p>
              {activeView === 'setup'
                ? 'Practice role-specific questions with a live AI interviewer or upload a recording to get personalized feedback.'
                : 'Review previous interview sessions, scores, recordings, and detailed AI analysis.'}
            </p>
          </div>
          <div className="interview-view-switch" role="tablist" aria-label="Interview views">
            <button
              type="button"
              role="tab"
              aria-selected={activeView === 'setup'}
              className={activeView === 'setup' ? 'active' : ''}
              onClick={() => {
                setActiveView('setup');
                setSelectedSavedId(null);
                setSavedError(null);
              }}
            >
              Setup New Interview
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeView === 'history'}
              className={activeView === 'history' ? 'active' : ''}
              onClick={() => {
                setActiveView('history');
                setSelectedSavedId(null);
                setSavedError(null);
              }}
            >
              History &amp; Reports <span>{savedInterviews.length}</span>
            </button>
          </div>
          {activeView === 'history' ? (
            <section className="saved-interviews-section" aria-labelledby="saved-interviews-title">
              <div className="saved-interviews-heading">
                <div>
                  <span className="eyebrow">YOUR HISTORY</span>
                  <h2 id="saved-interviews-title">Past sessions &amp; reports</h2>
                  <p>Review overall scores, dates, recordings, and detailed analysis.</p>
                </div>
                <span className="saved-interviews-count">{savedInterviews.length} saved</span>
              </div>
              {savedInterviews.length > 0 && !savedLoading && (
                <div className="saved-interviews-toolbar">
                  <label className="saved-interview-select-all">
                    <input
                      type="checkbox"
                      checked={allInterviewsSelected}
                      ref={(node) => {
                        if (node) node.indeterminate = !allInterviewsSelected && someInterviewsSelected;
                      }}
                      onChange={toggleSelectAll}
                      aria-label="Select all saved interviews"
                    />
                    <span>Select all</span>
                  </label>
                  {someInterviewsSelected && (
                    <div className="saved-interviews-toolbar-actions">
                      <span className="saved-interview-selected-count">
                        {selectedForDeletion.size} selected
                      </span>
                      <button
                        type="button"
                        className="saved-interview-delete-selected"
                        onClick={() => void deleteSelectedInterviews()}
                      >
                        <Trash2 size={14} />
                        Delete selected
                      </button>
                    </div>
                  )}
                </div>
              )}
              {savedError && <p className="saved-interviews-error" role="alert">{savedError}</p>}
              {savedLoading ? (
                <p className="saved-interviews-empty" role="status">Loading your saved interviews…</p>
              ) : savedInterviews.length === 0 ? (
                <div className="saved-interviews-empty">
                  <Clock3 size={20} />
                  <span>Completed live interviews and analyzed uploads will appear here.</span>
                </div>
              ) : (
                <div className="saved-interviews-list">
                  {savedInterviews.map((interview) => (
                    <article className="saved-interview-card" key={interview.id}>
                      <input
                        type="checkbox"
                        className="saved-interview-checkbox"
                        checked={selectedForDeletion.has(interview.id)}
                        onChange={() => toggleSelectForDeletion(interview.id)}
                        aria-label={`Select saved interview for ${interview.role}`}
                      />
                      <div className="saved-interview-open">
                        <span className="saved-interview-info">
                          <strong>{interview.role}</strong>
                          <span>
                            {interview.company || 'Personal practice'} · {interview.interviewType.replace('-', ' ')} · {interview.telemetry ? 'Live interview' : 'Uploaded recording'}
                          </span>
                          <small>{formatSavedInterviewDate(interview.createdAt)}</small>
                        </span>
                        {typeof interview.report.overallScore === 'number' && (
                          <span className="saved-interview-score">
                            <strong>{interview.report.overallScore}</strong><small> / 100</small>
                          </span>
                        )}
                      </div>
                      <button
                        type="button"
                        className="saved-interview-review"
                        onClick={() => {
                          setSavedRecording(undefined);
                          setSavedError(null);
                          setSelectedSavedId(interview.id);
                        }}
                      >
                        Review Report
                      </button>
                      <button
                        type="button"
                        className="saved-interview-delete"
                        aria-label={`Delete saved interview for ${interview.role}`}
                        title="Delete saved interview"
                        onClick={() => void deleteSavedInterview(interview)}
                      >
                        <Trash2 size={16} />
                      </button>
                    </article>
                  ))}
                </div>
              )}
            </section>
          ) : (
            <div className="launchpad-layout">
              <div className="setup-card launchpad-form">
                <div
                  className="mode-switch"
                  role="tablist"
                  aria-label="Interview mode"
                >
                  <button
                    type="button"
                    role="tab"
                    aria-selected={mode === 'live'}
                    className={mode === 'live' ? 'selected' : ''}
                    onClick={() => {
                      setMode('live');
                      setError('');
                    }}
                  >
                    <Video size={16} /> Live AI Interview
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={mode === 'recorded'}
                    className={mode === 'recorded' ? 'selected' : ''}
                    onClick={() => {
                      setMode('recorded');
                      setError('');
                    }}
                  >
                    <ArrowUp size={16} /> Upload Video
                  </button>
                </div>
                <div className="form-grid">
                  <label className="field">
                    <span>
                      Target role <b>*</b>
                    </span>
                    <input
                      value={role}
                      onChange={(event) => setRole(event.target.value)}
                      placeholder="e.g. Product Designer"
                    />
                  </label>
                  <label className="field">
                    <span>Company</span>
                    <input
                      value={company}
                      onChange={(event) => setCompany(event.target.value)}
                      placeholder="Company name"
                    />
                  </label>
                </div>
                <div className="upload-heading">
                  <div>
                    <h2>Interview context</h2>
                    <p>
                      Your documents help tailor questions and evaluate your
                      answers.
                    </p>
                  </div>
                  <span>Required</span>
                </div>
                <div className="upload-grid">
                  <div className="cv-context-control">
                    <label className="document-picker">
                      <span className="file-icon">
                        {documentLoading === 'cv' ? (
                          <span className="mini-spinner" />
                        ) : cv ? (
                          <CheckCircle2 size={18} />
                        ) : (
                          <ArrowUp size={18} />
                        )}
                      </span>
                      <span className="document-copy">
                        <strong>{cv?.file?.name || 'CV or resume'}</strong>
                        <small>
                          {documentLoading === 'cv'
                            ? 'Parsing document...'
                            : cv
                              ? 'Ready · Parsed successfully'
                              : 'PDF, DOCX, TXT, or Markdown • up to 10 MB'}
                        </small>
                      </span>
                      <span className="choose-file">{cv ? 'Replace' : 'Browse'}</span>
                      <input
                        type="file"
                        accept=".pdf,.docx,.txt,.md"
                        onChange={(event) => void selectDocument('cv', event.target.files?.[0])}
                      />
                    </label>
                    {!cv && rememberedCv && (
                      <button
                        className="use-last-cv"
                        type="button"
                        onClick={() => {
                          setCv({ file: rememberedCv.file, text: rememberedCv.text });
                          setRememberedCvError(null);
                          setError('');
                        }}
                      >
                        Use last uploaded CV: {rememberedCv.file.name}
                      </button>
                    )}
                    {rememberedCvError && <small className="remembered-cv-error" role="status">{rememberedCvError}</small>}
                  </div>
                  <div className="job-description-input">
                    <div className="jd-input-toggle" aria-label="Job description input method">
                      <button
                        type="button"
                        aria-pressed={jobDescriptionInput === 'text'}
                        className={jobDescriptionInput === 'text' ? 'selected' : ''}
                        disabled={documentLoading === 'jd'}
                        onClick={() => {
                          setJobDescriptionInput('text');
                          setJobDescription(null);
                          setError('');
                        }}
                      >
                        Enter text
                      </button>
                      <button
                        type="button"
                        aria-pressed={jobDescriptionInput === 'upload'}
                        className={jobDescriptionInput === 'upload' ? 'selected' : ''}
                        disabled={documentLoading === 'jd'}
                        onClick={() => {
                          setJobDescriptionInput('upload');
                          setJobDescription(null);
                          setError('');
                        }}
                      >
                        Upload file
                      </button>
                    </div>
                    {jobDescriptionInput === 'text' ? (
                      <label className="jd-text-entry">
                        <span>Job description</span>
                        <textarea
                          value={jobDescription?.text || ''}
                          maxLength={40_000}
                          placeholder="Paste the job description here..."
                          onChange={(event) =>
                            setJobDescription({ text: event.target.value })
                          }
                        />
                        <small>
                          {jobDescription?.text.length || 0}/40,000 characters
                        </small>
                      </label>
                    ) : (
                      <label className="document-picker">
                        <span className="file-icon">
                          {documentLoading === 'jd' ? (
                            <span className="mini-spinner" />
                          ) : jobDescription ? (
                            <CheckCircle2 size={18} />
                          ) : (
                            <ArrowUp size={18} />
                          )}
                        </span>
                        <span className="document-copy">
                          <strong>{jobDescription?.file?.name || 'Job description'}</strong>
                          <small>
                            {documentLoading === 'jd'
                              ? 'Parsing document...'
                              : jobDescription
                                ? 'Ready · Parsed successfully'
                                : 'PDF, DOCX, TXT, or Markdown • up to 10 MB'}
                          </small>
                        </span>
                        <span className="choose-file">{jobDescription ? 'Replace' : 'Browse'}</span>
                        <input
                          type="file"
                          accept=".pdf,.docx,.txt,.md"
                          onChange={(event) => void selectDocument('jd', event.target.files?.[0])}
                        />
                      </label>
                    )}
                  </div>
                </div>
                <section className="drill-settings" aria-label="Interview settings">
                  <div className="drill-settings-title">
                    <h2>Drill settings</h2>
                    <label className="interview-type-select">
                      <span>Interview type</span>
                      <select
                        value={type}
                        onChange={(event) => setType(event.target.value as InterviewType)}
                      >
                        <option value="behavioral">Behavioral</option>
                        <option value="technical">Technical</option>
                        <option value="mixed">Mixed</option>
                        <option value="system-design">System design</option>
                      </select>
                    </label>
                  </div>
                  <div className="chip-setting">
                    <span>Difficulty</span>
                    <div className="setting-chips" role="group" aria-label="Difficulty">
                      {([
                        ['beginner', 'Easy'],
                        ['intermediate', 'Medium'],
                        ['advanced', 'Hard'],
                      ] as const).map(([value, label]) => (
                        <button
                          key={value}
                          type="button"
                          aria-pressed={difficulty === value}
                          className={difficulty === value ? 'active' : ''}
                          onClick={() => setDifficulty(value)}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  </div>
                  {mode === 'live' && (
                    <div className="chip-setting">
                      <span>Number of questions</span>
                      <div className="setting-chips" role="group" aria-label="Question count">
                        {[5, 8, 10, 12].map((count) => (
                          <button
                            key={count}
                            type="button"
                            aria-pressed={questionCount === count}
                            className={questionCount === count ? 'active' : ''}
                            onClick={() => setQuestionCount(count)}
                          >
                            {count}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                  {mode === 'live' && (
                    <div className="chip-setting">
                      <span>ASR engine</span>
                      <div className="setting-chips" role="group" aria-label="ASR engine">
                        {LIVE_ASR_ENGINES.map((engine) => (
                          <button
                            key={engine}
                            type="button"
                            aria-pressed={liveAsrEngine === engine}
                            className={liveAsrEngine === engine ? 'active' : ''}
                            onClick={() => setLiveAsrEngine(engine)}
                          >
                            {ASR_ENGINE_LABELS[engine]}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                  {mode === 'recorded' && (
                    <div className="chip-setting">
                      <span>ASR engine</span>
                      <div className="setting-chips" role="group" aria-label="ASR engine">
                        {UPLOAD_ASR_ENGINES.map((engine) => (
                          <button
                            key={engine}
                            type="button"
                            aria-pressed={uploadAsrEngine === engine}
                            className={uploadAsrEngine === engine ? 'active' : ''}
                            onClick={() => setUploadAsrEngine(engine)}
                          >
                            {ASR_ENGINE_LABELS[engine]}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                </section>
                {mode === 'recorded' && (
                  <label className="video-picker">
                    <span className="video-icon">▶</span>
                    <span>
                      <strong>{video?.name || 'Choose interview video'}</strong>
                      <small>MP4, MOV, or WebM</small>
                    </span>
                    <input
                      type="file"
                      accept="video/mp4,video/quicktime,video/webm,.mp4,.mov,.webm"
                      onChange={(event) => {
                        setVideo(event.target.files?.[0] || null);
                        setError('');
                      }}
                    />
                    <span className="choose-file">Browse</span>
                  </label>
                )}
                {error && (
                  <p className="form-error" role="alert">{error}</p>
                )}
              </div>
              <aside className="preflight-card">
                <div className="preflight-heading">
                  <span className="preflight-icon"><Rocket size={17} /></span>
                  <div><span className="eyebrow">BEFORE YOU START</span><h2>Session readiness</h2></div>
                </div>
                <div className="preflight-row">
                  <span className="preflight-row-icon"><Video size={16} /></span>
                  <div><small>Target position</small><strong>{role.trim() || 'Add a target role'}{company.trim() ? ` at ${company.trim()}` : ''}</strong></div>
                </div>
                <div className="preflight-row">
                  <span className="preflight-row-icon"><CheckCircle2 size={16} /></span>
                  <div><small>CV status</small><strong>{cv ? `${cv.file.name} · Parsed successfully` : 'Upload or use your last CV'}</strong></div>
                </div>
                <div className="preflight-row">
                  <span className="preflight-row-icon"><FileText size={16} /></span>
                  <div><small>Job rubric</small><strong>{jobDescription?.text.trim() ? `${jobDescription.text.trim().length.toLocaleString()} characters loaded` : 'Add a job description'}</strong></div>
                </div>
                {mode === 'live' && (
                  <div className="preflight-row">
                    <span className="preflight-row-icon"><Clock3 size={16} /></span>
                    <div><small>Estimated duration</small><strong>~{estimatedDuration} ({questionCount} questions)</strong></div>
                  </div>
                )}
                <div className="preflight-device">
                  {mode === 'live' ? <><Camera size={16} /><Mic size={16} /><span>Camera and microphone permissions will be requested when you enter.</span></> : <><Video size={16} /><span>Your uploaded video will be analyzed privately.</span></>}
                </div>
                {error && <p className="form-error" role="alert">{error}</p>}
                <button
                  className="primary-button preflight-launch"
                  type="button"
                  disabled={!readyToLaunch}
                  onClick={() => mode === 'live' ? startLiveInterview() : void startRecordedAnalysis()}
                >
                  {mode === 'live' ? <><Rocket size={16} /> Enter Interview Room</> : <><Rocket size={16} /> Analyze Interview Video</>}
                </button>
                <p className="preflight-footnote">
                  {mode === 'live'
                    ? 'Your role and documents tailor each question and analysis.'
                    : video ? `Ready to analyze ${video.name}.` : 'Choose a video to enable analysis.'}
                </p>
              </aside>
            </div>
          )}
        </section>
      )}

      {busy && (
        <section className="progress-page" aria-live="polite">
          <div className="progress-icon">
            <span className="progress-spinner" />
          </div>
          <span className="eyebrow">RECORDED INTERVIEW</span>
          <h1>Building your interview report</h1>
          <p className="progress-subtitle">
            This can take several minutes. You can stay on this page while
            analysis runs.
          </p>
          <div className="analysis-phases">
            {analysisPhases.map((phase, index) => {
              const activePhase = analysisPhases.findIndex((item) => item.stages.includes(stage));
              const done = index < activePhase || phase.stages.every((item) => completedStages.includes(item));
              const current = index === activePhase && !done;
              return (
                <div className={`analysis-phase${done ? ' done' : ''}${current ? ' current' : ''}`} key={phase.title}>
                  <span className="analysis-phase-indicator">
                    {done ? <CheckCircle2 size={18} /> : current ? <span className="mini-spinner" /> : index + 1}
                  </span>
                  <div>
                    <strong>{phase.title}</strong>
                    <small>{done ? 'Complete' : current ? 'In progress' : 'Up next'}</small>
                  </div>
                </div>
              );
            })}
          </div>
          {sessionId && <p className="session-note">Session {sessionId}</p>}
          {error && (
            <p className="form-error" role="alert">{error}</p>
          )}
          <button
            className="secondary-button"
            type="button"
            onClick={cancelAnalysis}
          >
            Cancel
          </button>
        </section>
      )}

      {report && (
        <>
        {savedError ? (
          <p className="saved-interviews-error report-save-notice" role="alert">{savedError}</p>
        ) : reportSaved ? (
          <p className="report-save-success" role="status">Interview and analysis saved in History &amp; Reports on this device.</p>
        ) : null}
        <PostInterviewReport
          report={toSharedReport(report, facialAnalysis)}
          facialAnalysis={facialAnalysis}
          transcript={toSharedTranscript(transcript)}
          title="Your interview report"
          subtitle={`${role.trim() || 'Practice interview'}${company.trim() ? ` · ${company.trim()}` : ''} · Recorded session`}
          onNewInterview={reset}
          recordingFile={video}
          onGetCoaching={() => {
            try {
              window.sessionStorage.setItem(
                COACHING_SOURCE_KEY,
                JSON.stringify({
                  report: toSharedReport(report, facialAnalysis),
                  interviewTitle: `${role.trim() || 'Interview'}${company.trim() ? ` · ${company.trim()}` : ''}`,
                  role: role.trim(),
                  company: company.trim(),
                  createdAt: new Date().toISOString(),
                }),
              );
              navigate('/coaching');
            } catch (reason) {
              toast.error(
                reason instanceof Error
                  ? `Could not open coaching: ${reason.message}`
                  : 'Could not open coaching.',
              );
            }
          }}
        />
        </>
      )}
    </main>
  );
}
