import React, { useEffect, useRef, useState } from "react";

import "../styles/personal-interview.css";
import { Sidebar } from "../components/Sidebar";
import { Link, useNavigate } from "react-router-dom";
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
} from "lucide-react";
import { toast, Toaster } from "sonner";
import { COACHING_SOURCE_KEY } from "../lib/personal-coaching";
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
} from "../lib/personal-interviews";
import {
  PostInterviewReport,
  type PostInterviewReportData,
  type PostInterviewTranscriptTurn,
} from "../components/PostInterviewReport";

type InterviewMode = "live" | "recorded";
type InterviewView = "setup" | "history";
type InterviewType = "behavioral" | "technical" | "mixed" | "system-design";
type Difficulty = "beginner" | "intermediate" | "advanced";
type Stage =
  | "uploaded"
  | "extracting_cv"
  | "extracting_jd"
  | "extracting_audio"
  | "transcribing"
  | "analyzing_speech"
  | "detecting_questions"
  | "analyzing_video"
  | "matching_cv"
  | "matching_jd"
  | "fusing_analysis"
  | "generating_report"
  | "completed";
type ExtractedDocument = { file: File; text: string };
type JobDescription = { file?: File; text: string };
type CoverageItem = {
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
};
type InterviewReport = {
  tips_verdict?: { verdict: string; confidence: string; reason: string };
  kpi_scores?: Record<string, number | undefined>;
  question_results?: Array<{
    id: string;
    question: string;
    category: string;
    candidateAnswer: string;
    communicationScore: number;
    contentScore: number;
    technicalRelevanceScore: number;
    bodyLanguageObservation: string;
    aiFeedback: string;
  }>;
  timeline_events?: Array<{
    id: string;
    timeLabel: string;
    title: string;
    description: string;
    badgeType: string;
  }>;
  summary?: string;
  strengths?: string[];
  improvements?: string[];
  coaching_recommendations?: string[];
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
    items: CoverageItem[];
  };
};
type TranscriptSegment = {
  start: number;
  end: number;
  text: string;
  speaker?: "candidate" | "interviewer";
};

function toSharedReport(report: InterviewReport): PostInterviewReportData {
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

  const kpiValues = Object.values(report.kpi_scores || {}).filter(
    (v): v is number => typeof v === "number" && Number.isFinite(v)
  );
  let overallScore: number | undefined;
  if (kpiValues.length > 0) {
    const avg = kpiValues.reduce((a, b) => a + b, 0) / kpiValues.length;
    overallScore = Math.round(avg <= 10 ? avg * 10 : avg);
  } else if (report.question_results?.length) {
    const qScores = report.question_results.flatMap((q) => [
      q.communicationScore,
      q.contentScore,
      q.technicalRelevanceScore,
    ]).filter((s): s is number => typeof s === "number" && Number.isFinite(s));
    if (qScores.length > 0) {
      const avg = qScores.reduce((a, b) => a + b, 0) / qScores.length;
      overallScore = Math.round(avg <= 10 ? avg * 10 : avg);
    }
  }

  return {
    overallScore,
    verdict: report.tips_verdict?.verdict || "Complete",
    confidence: report.tips_verdict?.confidence || "",
    verdictReason: report.tips_verdict?.reason || "",
    kpiScores: Object.fromEntries(
      Object.entries(report.kpi_scores || {}).filter(
        (entry): entry is [string, number] => typeof entry[1] === "number",
      ),
    ),
    questions: (report.question_results || []).map((question) => ({
      id: question.id,
      question: question.question,
      category: question.category,
      candidateAnswer: question.candidateAnswer,
      communicationScore: question.communicationScore,
      contentScore: question.contentScore,
      relevanceScore: question.technicalRelevanceScore,
      feedback: question.aiFeedback,
    })),
    summary: report.summary || "",
    strengths: report.strengths || [],
    improvements: report.improvements || [],
    coachingRecommendations: report.coaching_recommendations || [],
    coverage: report.cv_coverage
      ? {
          available: report.cv_coverage.available,
          reason: report.cv_coverage.reason,
          coverageRatio: report.cv_coverage.coverage_ratio,
          summary: {
            total: report.cv_coverage.summary.total,
            discussed: report.cv_coverage.summary.discussed,
            notDiscussed: report.cv_coverage.summary.not_discussed,
            notJudged: report.cv_coverage.summary.not_judged,
          },
          items: report.cv_coverage.items.map((item) => ({
            id: item.id,
            kind: item.kind,
            label: item.label,
            detail: item.detail,
            covered: item.covered,
            generic: item.generic,
            score: item.score,
            matchedTerms: item.matched_terms,
            question: item.question,
            answerExcerpt: item.answer_excerpt,
          })),
        }
      : undefined,
    timelineEvents,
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
    ? "Date unavailable"
    : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

const API_BASE =
  (
    window as Window & { COMMIO_WEB_API_BASE?: string }
  ).COMMIO_WEB_API_BASE?.replace(/\/+$/, "") ||
  import.meta.env.VITE_COMMIO_API_BASE?.replace(/\/+$/, "") ||
  "";
const analysisPhases: { title: string; stages: Stage[] }[] = [
  {
    title: "Processing video & audio",
    stages: ["uploaded", "extracting_cv", "extracting_jd", "extracting_audio", "transcribing"],
  },
  {
    title: "Extracting answers & facial telemetry",
    stages: ["analyzing_speech", "detecting_questions", "analyzing_video", "matching_cv", "matching_jd"],
  },
  {
    title: "Generating AI evaluation report",
    stages: ["fusing_analysis", "generating_report", "completed"],
  },
];

function errorText(error: unknown): string {
  return error instanceof Error
    ? error.message
    : "The request could not be completed.";
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, init);
  const payload = (await response.json().catch(() => null)) as
    (T & { error?: string | { message?: string }; detail?: string }) | null;
  if (!response.ok) {
    const error =
      typeof payload?.error === "string"
        ? payload.error
        : payload?.error?.message ||
          payload?.detail ||
          `Request failed (${response.status}).`;
    throw new Error(error);
  }
  if (!payload) throw new Error("The service returned an empty response.");
  return payload;
}

function waitForPoll(delayMs: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(new DOMException("Request was cancelled.", "AbortError"));
      return;
    }
    const onAbort = () => {
      window.clearTimeout(timer);
      reject(new DOMException("Request was cancelled.", "AbortError"));
    };
    const timer = window.setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, delayMs);
    signal.addEventListener("abort", onAbort, { once: true });
  });
}

async function extractDocument(file: File): Promise<string> {
  try {
    const data = new FormData();
    data.append("file", file);
    const result = await requestJson<{
      success: boolean;
      text?: string;
      error?: string;
    }>("/api/documents/extract", { method: "POST", body: data });
    if (result.success && result.text) {
      return result.text;
    }
    throw new Error(result.error || "No readable text was found in this document.");
  } catch (error) {
    if (/\.(txt|md)$/i.test(file.name)) {
      const text = (await file.text()).trim();
      if (text) return text;
    }
    throw error;
  }
}

function App() {
  const navigate = useNavigate();
  const [activeView, setActiveView] = useState<InterviewView>("setup");
  const [mode, setMode] = useState<InterviewMode>("live");
  const [role, setRole] = useState("");
  const [company, setCompany] = useState("");
  const [type, setType] = useState<InterviewType>("mixed");
  const [difficulty, setDifficulty] = useState<Difficulty>("intermediate");
  const [questionCount, setQuestionCount] = useState(8);
  const [cv, setCv] = useState<ExtractedDocument | null>(null);
  const [rememberedCv, setRememberedCv] = useState<RememberedPersonalCv | null>(null);
  const [rememberedCvError, setRememberedCvError] = useState<string | null>(null);
  const [jobDescription, setJobDescription] = useState<JobDescription | null>(
    null,
  );
  const [jobDescriptionInput, setJobDescriptionInput] = useState<
    "upload" | "text"
  >("upload");
  const [video, setVideo] = useState<File | null>(null);
  const [documentLoading, setDocumentLoading] = useState<"cv" | "jd" | null>(
    null,
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [sessionId, setSessionId] = useState("");
  const [stage, setStage] = useState<Stage>("uploaded");
  const [completedStages, setCompletedStages] = useState<Stage[]>([]);
  const [report, setReport] = useState<InterviewReport | null>(null);
  const [reportSaved, setReportSaved] = useState(false);
  const [transcript, setTranscript] = useState<TranscriptSegment[]>([]);
  const [savedInterviews, setSavedInterviews] = useState<SavedPersonalInterview[]>([]);
  const [selectedSavedId, setSelectedSavedId] = useState<string | null>(null);
  const [savedRecording, setSavedRecording] = useState<{ id: string; url: string }>();
  const [savedError, setSavedError] = useState<string | null>(null);
  const [savedLoading, setSavedLoading] = useState(true);
  const startedAnalysisRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);
  const selectedSavedInterview = savedInterviews.find((item) => item.id === selectedSavedId);
  const selectedRecordingUrl =
    selectedSavedId && savedRecording?.id === selectedSavedId ? savedRecording.url : undefined;

  useEffect(() => () => abortRef.current?.abort(), []);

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

  const selectDocument = async (kind: "cv" | "jd", file?: File) => {
    if (!file) return;
    setError("");
    setDocumentLoading(kind);
    try {
      const text = await extractDocument(file);
      if (kind === "cv") {
        setCv({ file, text });
        const savedCv = { file, text };
        setRememberedCv(savedCv);
        setRememberedCvError(null);
        void saveRememberedPersonalCv(savedCv).catch((reason: unknown) => {
          const message = errorText(reason);
          setRememberedCvError(`This CV is ready for this session, but could not be remembered: ${message}`);
          console.error("[Interview setup] Could not remember the uploaded CV:", reason);
        });
      }
      else setJobDescription({ file, text });
    } catch (reason) {
      setError(errorText(reason));
      if (kind === "cv") setCv(null);
      else setJobDescription(null);
    } finally {
      setDocumentLoading(null);
    }
  };

  const startLiveInterview = () => {
    if (!role.trim() || !cv || !jobDescription?.text.trim()) {
      setError("Add the target role, CV, and job description before starting.");
      return;
    }
    const id = `personal-${crypto.randomUUID()}`;
    const session = {
      sessionId: id,
      personalAccount: true,
      company: company.trim(),
      candidate: {
        id: `candidate-${crypto.randomUUID()}`,
        name: "Reem Mousa",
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
        asrEngine: "whisper",
      },
    };
    window.sessionStorage.setItem(
      "commio.org.live-session",
      JSON.stringify(session),
    );
    navigate(`/live-session?sessionId=${encodeURIComponent(id)}`);
  };

  const startRecordedAnalysis = async () => {
    if (!role.trim() || !cv || !jobDescription?.text.trim() || !video) {
      setError(
        "Add the role, CV, job description, and interview video before analysis.",
      );
      return;
    }
    setBusy(true);
    setError("");
    setSavedError(null);
    setSelectedSavedId(null);
    setReport(null);
    setReportSaved(false);
    setTranscript([]);
    setCompletedStages([]);
    setStage("uploaded");
    startedAnalysisRef.current = false;
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      const body = new FormData();
      body.append("role", role.trim());
      body.append("company", company.trim());
      body.append("job_description", jobDescription.text);
      body.append("cv_file", cv.file, cv.file.name);
      body.append("video_file", video, video.name);
      const created = await requestJson<{
        session_id: string;
        status: Stage | "error";
        error?: string;
      }>("/api/recorded-interviews", { method: "POST", body });
      if (!created.session_id || created.status === "error") {
        throw new Error(
          created.error || "The analysis service did not create a session.",
        );
      }
      setSessionId(created.session_id);

      while (!controller.signal.aborted) {
        const update = await requestJson<{
          session_id: string;
          status: Stage | "error";
          completed_stages?: Stage[];
          tips_ready?: boolean;
          error?: string;
        }>(
          `/api/recorded-interviews/${encodeURIComponent(created.session_id)}`,
          {
            signal: controller.signal,
            cache: "no-store",
          },
        );
        setStage(update.status === "error" ? "uploaded" : update.status);
        setCompletedStages(update.completed_stages || []);
        if (update.status === "error")
          throw new Error(update.error || "Interview processing failed.");

        if (update.tips_ready && !startedAnalysisRef.current) {
          startedAnalysisRef.current = true;
          await requestJson(
            `/api/recorded-interviews/${encodeURIComponent(created.session_id)}/analyze`,
            { method: "POST", signal: controller.signal },
          );
        }
        if (update.status === "completed") {
          const result = await requestJson<{
            status: string;
            analysis?: InterviewReport;
            error?: { message?: string };
          }>(
            `/api/session/analyze?sessionId=${encodeURIComponent(created.session_id)}`,
            {
              signal: controller.signal,
              cache: "no-store",
            },
          );
          if (result.status !== "completed" || !result.analysis) {
            throw new Error(
              result.error?.message ||
                "The completed report could not be loaded.",
            );
          }
          let completedTranscript: TranscriptSegment[] = [];
          try {
            const speech = await requestJson<{
              transcript?: { segments?: TranscriptSegment[] } | null;
            }>(
              `/api/session/speech?sessionId=${encodeURIComponent(created.session_id)}`,
              {
                signal: controller.signal,
                cache: "no-store",
              },
            );
            completedTranscript = speech.transcript?.segments || [];
            setTranscript(completedTranscript);
          } catch (transcriptError) {
            console.warn(
              "The report was ready, but the detailed transcript could not be loaded:",
              transcriptError,
            );
          }
          setReport(result.analysis);
          try {
            await savePersonalInterview({
              id: created.session_id,
              practice: {
                targetRole: role.trim(),
                company: company.trim(),
                interviewType: type,
                difficulty,
              },
              report: toSharedReport(result.analysis),
              transcript: toSharedRecordedTranscript(completedTranscript),
              recording: video,
            });
            setReportSaved(true);
            await refreshSavedInterviews();
          } catch (reason) {
            const message = errorText(reason);
            setSavedError(`Analysis is ready, but this interview could not be saved: ${message}`);
            console.error("[Saved interviews] Could not save recorded interview:", reason);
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
    setError("");
    setSavedError(null);
    setReport(null);
    setReportSaved(false);
    setTranscript([]);
    setSelectedSavedId(null);
    setSessionId("");
    setStage("uploaded");
    setCompletedStages([]);
    startedAnalysisRef.current = false;
  };

  const deleteSavedInterview = async (interview: SavedPersonalInterview) => {
    const title = `${interview.role}${interview.company ? ` · ${interview.company}` : ""}`;
    if (!window.confirm(`Delete the saved interview "${title}" and its recording?`)) return;
    try {
      await deletePersonalInterview(interview.id);
      if (selectedSavedId === interview.id) setSelectedSavedId(null);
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
          interviewTitle: `${interview.role}${interview.company ? ` · ${interview.company}` : ""}`,
          role: interview.role,
          company: interview.company,
          createdAt: interview.createdAt,
        }),
      );
      navigate("/coaching");
    } catch (reason) {
      toast.error(`Could not open coaching: ${errorText(reason)}`);
    }
  };

  const readyToLaunch =
    Boolean(role.trim()) &&
    Boolean(cv) &&
    Boolean(jobDescription?.text.trim()) &&
    Boolean(mode !== "recorded" || video) &&
    !documentLoading;
  const estimatedDuration = `${Math.max(5, questionCount * 2 - 1)}–${questionCount * 2 + 4} mins`;

  return (
    <main className="personal-shell">
      <header className="personal-header">
        <span className="personal-header-label">PERSONAL ACCOUNT / INTERVIEW</span>
        <div className="personal-header-actions">
          <Link className="header-back" to="/dashboard">Back to dashboard</Link>
        </div>
      </header>

      {!busy && !report && activeView === "history" && selectedSavedInterview && (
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
            subtitle={`${selectedSavedInterview.role}${selectedSavedInterview.company ? ` · ${selectedSavedInterview.company}` : ""} · ${formatSavedInterviewDate(selectedSavedInterview.createdAt)}`}
            onNewInterview={reset}
            onGetCoaching={() => openSavedCoaching(selectedSavedInterview)}
            recordingUrl={selectedRecordingUrl}
            telemetry={selectedSavedInterview.telemetry}
          />
        </section>
      )}

      {!busy && !report && !selectedSavedInterview && (
        <section className="setup-page">
          <div className="page-intro">
            <span className="eyebrow">PERSONAL INTERVIEW</span>
            <h1>{activeView === "setup" ? "Set up your next interview" : "History & Reports"}</h1>
            <p>
              {activeView === "setup"
                ? "Practice role-specific questions with a live AI interviewer or upload a recording to get personalized feedback."
                : "Review previous interview sessions, scores, recordings, and detailed AI analysis."}
            </p>
          </div>
          <div className="interview-view-switch" role="tablist" aria-label="Interview views">
            <button
              type="button"
              role="tab"
              aria-selected={activeView === "setup"}
              className={activeView === "setup" ? "active" : ""}
              onClick={() => {
                setActiveView("setup");
                setSelectedSavedId(null);
                setSavedError(null);
              }}
            >
              Setup New Interview
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeView === "history"}
              className={activeView === "history" ? "active" : ""}
              onClick={() => {
                setActiveView("history");
                setSelectedSavedId(null);
                setSavedError(null);
              }}
            >
              History &amp; Reports <span>{savedInterviews.length}</span>
            </button>
          </div>
          {activeView === "history" ? (
            <section className="saved-interviews-section" aria-labelledby="saved-interviews-title">
              <div className="saved-interviews-heading">
                <div>
                  <span className="eyebrow">YOUR HISTORY</span>
                  <h2 id="saved-interviews-title">Past sessions &amp; reports</h2>
                  <p>Review overall scores, dates, recordings, and detailed analysis.</p>
                </div>
                <span className="saved-interviews-count">{savedInterviews.length} saved</span>
              </div>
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
                      <div className="saved-interview-open">
                        <span className="saved-interview-info">
                          <strong>{interview.role}</strong>
                          <span>
                            {interview.company || "Personal practice"} · {interview.interviewType.replace("-", " ")} · {interview.telemetry ? "Live interview" : "Uploaded recording"}
                          </span>
                          <small>{formatSavedInterviewDate(interview.createdAt)}</small>
                        </span>
                        {typeof interview.report.overallScore === "number" && (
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
                aria-selected={mode === "live"}
                className={mode === "live" ? "selected" : ""}
                onClick={() => {
                  setMode("live");
                  setError("");
                }}
              >
                <Video size={16} /> Live AI Interview
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mode === "recorded"}
                className={mode === "recorded" ? "selected" : ""}
                onClick={() => {
                  setMode("recorded");
                  setError("");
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
                <DocumentPicker
                  title="CV or resume"
                  description="PDF, DOCX, TXT, or Markdown • up to 10 MB"
                  document={cv}
                  loading={documentLoading === "cv"}
                  accept=".pdf,.docx,.txt,.md"
                  onSelect={(file) => void selectDocument("cv", file)}
                />
                {!cv && rememberedCv && (
                  <button
                    className="use-last-cv"
                    type="button"
                    onClick={() => {
                      setCv({ file: rememberedCv.file, text: rememberedCv.text });
                      setRememberedCvError(null);
                      setError("");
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
                    aria-pressed={jobDescriptionInput === "text"}
                    className={jobDescriptionInput === "text" ? "selected" : ""}
                    disabled={documentLoading === "jd"}
                    onClick={() => {
                      setJobDescriptionInput("text");
                      setJobDescription(null);
                      setError("");
                    }}
                  >
                    Enter text
                  </button>
                  <button
                    type="button"
                    aria-pressed={jobDescriptionInput === "upload"}
                    className={jobDescriptionInput === "upload" ? "selected" : ""}
                    disabled={documentLoading === "jd"}
                    onClick={() => {
                      setJobDescriptionInput("upload");
                      setJobDescription(null);
                      setError("");
                    }}
                  >
                    Upload file
                  </button>
                </div>
                {jobDescriptionInput === "text" ? (
                  <label className="jd-text-entry">
                    <span>Job description</span>
                    <textarea
                      value={jobDescription?.text || ""}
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
                  <DocumentPicker
                    title="Job description"
                    description="PDF, DOCX, TXT, or Markdown • up to 10 MB"
                    document={jobDescription}
                    loading={documentLoading === "jd"}
                    accept=".pdf,.docx,.txt,.md"
                    onSelect={(file) => void selectDocument("jd", file)}
                  />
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
                    ["beginner", "Easy"],
                    ["intermediate", "Medium"],
                    ["advanced", "Hard"],
                  ] as const).map(([value, label]) => (
                    <button
                      key={value}
                      type="button"
                      aria-pressed={difficulty === value}
                      className={difficulty === value ? "active" : ""}
                      onClick={() => setDifficulty(value)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>
              {mode === "live" && (
                <div className="chip-setting">
                  <span>Number of questions</span>
                  <div className="setting-chips" role="group" aria-label="Question count">
                    {[5, 8, 10, 12].map((count) => (
                      <button
                        key={count}
                        type="button"
                        aria-pressed={questionCount === count}
                        className={questionCount === count ? "active" : ""}
                        onClick={() => setQuestionCount(count)}
                      >
                        {count}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </section>
            {mode === "recorded" && (
              <label className="video-picker">
                <span className="video-icon">▶</span>
                <span>
                  <strong>{video?.name || "Choose interview video"}</strong>
                  <small>MP4, MOV, or WebM</small>
                </span>
                <input
                  type="file"
                  accept="video/mp4,video/quicktime,video/webm,.mp4,.mov,.webm"
                  onChange={(event) => {
                    setVideo(event.target.files?.[0] || null);
                    setError("");
                  }}
                />
                <span className="choose-file">Browse</span>
              </label>
            )}
            {error && (
              <p className="form-error" role="alert">
                {error}
              </p>
            )}
          </div>
          <aside className="preflight-card">
            <div className="preflight-heading">
              <span className="preflight-icon"><Rocket size={17} /></span>
              <div><span className="eyebrow">BEFORE YOU START</span><h2>Session readiness</h2></div>
            </div>
            <div className="preflight-row">
              <span className="preflight-row-icon"><Video size={16} /></span>
              <div><small>Target position</small><strong>{role.trim() || "Add a target role"}{company.trim() ? ` at ${company.trim()}` : ""}</strong></div>
            </div>
            <div className="preflight-row">
              <span className="preflight-row-icon"><CheckCircle2 size={16} /></span>
              <div><small>CV status</small><strong>{cv ? `${cv.file.name} · Parsed successfully` : "Upload or use your last CV"}</strong></div>
            </div>
            <div className="preflight-row">
              <span className="preflight-row-icon"><FileText size={16} /></span>
              <div><small>Job rubric</small><strong>{jobDescription?.text.trim() ? `${jobDescription.text.trim().length.toLocaleString()} characters loaded` : "Add a job description"}</strong></div>
            </div>
            {mode === "live" && (
              <div className="preflight-row">
                <span className="preflight-row-icon"><Clock3 size={16} /></span>
                <div><small>Estimated duration</small><strong>~{estimatedDuration} ({questionCount} questions)</strong></div>
              </div>
            )}
            <div className="preflight-device">
              {mode === "live" ? <><Camera size={16} /><Mic size={16} /><span>Camera and microphone permissions will be requested when you enter.</span></> : <><Video size={16} /><span>Your uploaded video will be analyzed privately.</span></>}
            </div>
            {error && <p className="form-error" role="alert">{error}</p>}
            <button
              className="primary-button preflight-launch"
              type="button"
              disabled={!readyToLaunch}
              onClick={() => mode === "live" ? startLiveInterview() : void startRecordedAnalysis()}
            >
              {mode === "live" ? <><Rocket size={16} /> Enter Interview Room</> : <><Rocket size={16} /> Analyze Interview Video</>}
            </button>
            <p className="preflight-footnote">
              {mode === "live"
                ? "Your role and documents tailor each question and analysis."
                : video ? `Ready to analyze ${video.name}.` : "Choose a video to enable analysis."}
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
                <div className={`analysis-phase${done ? " done" : ""}${current ? " current" : ""}`} key={phase.title}>
                  <span className="analysis-phase-indicator">
                    {done ? <CheckCircle2 size={18} /> : current ? <span className="mini-spinner" /> : index + 1}
                  </span>
                  <div>
                    <strong>{phase.title}</strong>
                    <small>{done ? "Complete" : current ? "In progress" : "Up next"}</small>
                  </div>
                </div>
              );
            })}
          </div>
          {sessionId && <p className="session-note">Session {sessionId}</p>}
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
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
          report={toSharedReport(report)}
          transcript={toSharedTranscript(transcript)}
          title="Interview complete"
          subtitle={`Recorded interview analysis · ${sessionId}`}
          onNewInterview={reset}
          recordingFile={video}
          onGetCoaching={() => {
            try {
              window.sessionStorage.setItem(
                COACHING_SOURCE_KEY,
                JSON.stringify({
                  report: toSharedReport(report),
                  interviewTitle: `${role.trim() || "Interview"}${company.trim() ? ` · ${company.trim()}` : ""}`,
                  role: role.trim(),
                  company: company.trim(),
                  createdAt: new Date().toISOString(),
                }),
              );
              navigate("/coaching");
            } catch (reason) {
              toast.error(
                reason instanceof Error
                  ? `Could not open coaching: ${reason.message}`
                  : "Could not open coaching.",
              );
            }
          }}
        />
        </>
      )}
    </main>
  );
}

function DocumentPicker({
  title,
  description,
  document,
  loading,
  accept,
  onSelect,
}: {
  title: string;
  description: string;
  document: JobDescription | ExtractedDocument | null;
  loading: boolean;
  accept: string;
  onSelect: (file?: File) => void;
}) {
  return (
    <label className={`document-picker${document ? " has-document" : ""}`}>
      <span className="file-icon">
        {loading ? <span className="mini-spinner" /> : document ? <CheckCircle2 size={18} /> : <ArrowUp size={18} />}
      </span>
      <span className="document-copy">
        <strong>
          {document?.file?.name ||
            (document ? "Job description text" : title)}
        </strong>
        <small>
          {loading
            ? "Parsing document..."
            : document
              ? "Ready · Parsed successfully"
              : description}
        </small>
      </span>
      <span className="choose-file">{document ? "Replace" : "Browse"}</span>
      <input
        type="file"
        accept={accept}
        onChange={(event) => onSelect(event.target.files?.[0])}
      />
    </label>
  );
}

export const PersonalInterview: React.FC = () => (
  <>
    <Toaster richColors position="top-center" />
    <div className="app personal-app">
      <Sidebar />
      <div id="personal-interview-root"><App /></div>
    </div>
  </>
);
