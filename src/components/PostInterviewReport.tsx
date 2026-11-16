import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, Sparkles } from 'lucide-react';
import type { SessionTelemetry } from '../lib/video-analysis';
import '../styles/live-session.css';

export interface PostInterviewQuestion {
  id: string;
  question: string;
  category: string;
  candidateAnswer: string;
  communicationScore: number | null;
  contentScore: number | null;
  relevanceScore: number | null;
  feedback: string;
  feedbackEvidence?: string;
  feedbackStrength?: string;
  feedbackImprovement?: string;
  feedbackNextStep?: string;
  bodyLanguageObservation?: string;
  starBreakdown?: {
    situation: boolean;
    task: boolean;
    action: boolean;
    result: boolean;
  };
}

export interface PostInterviewTranscriptTurn {
  startSeconds: number;
  text: string;
  speaker?: 'candidate' | 'interviewer';
}

export interface PostInterviewTimelineEvent {
  id: string;
  seconds: number;
  kind?: 'question' | 'answer' | 'camera';
  title: string;
  description: string;
}

export interface PostInterviewReportData {
  overallScore?: number;
  scoreDescription?: string;
  verdict?: string;
  confidence?: string;
  verdictReason?: string;
  kpiScores: Record<string, number | null>;
  questions: PostInterviewQuestion[];
  summary: string;
  strengths: string[];
  improvements: string[];
  coachingRecommendations: string[];
  timelineEvents: PostInterviewTimelineEvent[];
}

type ReportTab = 'overview' | 'skills' | 'timeline' | 'qa' | 'transcript';

function formatSeconds(seconds: number): string {
  const safeSeconds = Math.max(0, Math.floor(seconds));
  return `${String(Math.floor(safeSeconds / 60)).padStart(2, '0')}:${String(safeSeconds % 60).padStart(2, '0')}`;
}

export function PostInterviewReport({
  report,
  transcript,
  title,
  subtitle,
  onNewInterview,
  onGetCoaching,
  recordingUrl,
  recordingFile,
  telemetry,
}: {
  report: PostInterviewReportData;
  transcript: PostInterviewTranscriptTurn[];
  title: string;
  subtitle: string;
  onNewInterview: () => void;
  onGetCoaching?: () => void;
  recordingUrl?: string;
  recordingFile?: File | null;
  telemetry?: SessionTelemetry;
}) {
  const [activeTab, setActiveTab] = useState<ReportTab>('overview');
  const [openQuestion, setOpenQuestion] = useState<string | null>(report.questions[0]?.id ?? null);
  const [timelineFilter, setTimelineFilter] = useState<'all' | 'question' | 'answer' | 'camera'>('all');
  const [videoDuration, setVideoDuration] = useState(0);
  const [videoTime, setVideoTime] = useState(0);
  const videoRef = useRef<HTMLVideoElement>(null);
  const hasRecording = Boolean(recordingUrl || recordingFile);

  useEffect(() => {
    const video = videoRef.current;
    if (!recordingFile || recordingUrl || !video) return;
    const url = URL.createObjectURL(recordingFile);
    video.src = url;
    video.load();
    return () => {
      URL.revokeObjectURL(url);
      video.removeAttribute('src');
      video.load();
    };
  }, [recordingFile, recordingUrl]);

  const cameraMetrics = useMemo(() => {
    const samples = telemetry?.samples ?? [];
    const visible = samples.filter((sample) => sample.faceVisible);
    const average = (values: number[]) =>
      values.length ? Math.round(values.reduce((sum, value) => sum + value, 0) / values.length) : null;
    return {
      eyeContact: average(visible.map((sample) => sample.eyeContactScore)),
      posture: average(visible.map((sample) => sample.postureScore)),
      faceRate: samples.length ? Math.round((visible.length / samples.length) * 100) : null,
    };
  }, [telemetry]);

  const timelineEvents = useMemo(() => {
    if (report.timelineEvents.length) return report.timelineEvents;
    const fromTranscript = transcript.map((turn, index) => ({
      id: `transcript-${index}-${turn.startSeconds}`,
      seconds: turn.startSeconds,
      kind: (turn.speaker === 'interviewer' ? 'question' : 'answer') as 'question' | 'answer',
      title: turn.speaker === 'interviewer' ? 'Interviewer question' : 'Your answer',
      description: turn.text,
    }));
    if (!telemetry) return fromTranscript;

    const samples = [...telemetry.samples].sort((a, b) => a.timestamp - b.timestamp);
    const startTime = telemetry.recordingStartTime ?? telemetry.startTime;
    let lastCameraEvent = Number.NEGATIVE_INFINITY;
    let previousVisible: boolean | undefined;
    return [
      ...fromTranscript,
      ...samples.flatMap((sample) => {
        const seconds = Math.max(0, (sample.timestamp - startTime) / 1000);
        const changedToMissing = sample.faceVisible === false && previousVisible !== false;
        previousVisible = sample.faceVisible;
        if (!changedToMissing || seconds - lastCameraEvent < 5) return [];
        lastCameraEvent = seconds;
        return [{
          id: `camera-${sample.timestamp}`,
          seconds,
          kind: 'camera' as const,
          title: 'Face not detected',
          description: 'The camera could not detect a face at this point in the recording.',
        }];
      }),
    ].sort((a, b) => a.seconds - b.seconds);
  }, [report.timelineEvents, telemetry, transcript]);

  const filteredTimelineEvents = useMemo(() => {
    if (timelineFilter === 'all') return timelineEvents;
    return timelineEvents.filter((event) => event.kind === timelineFilter);
  }, [timelineEvents, timelineFilter]);

  const seekTo = (seconds: number) => {
    if (!videoRef.current || !Number.isFinite(seconds)) return;
    videoRef.current.currentTime = Math.max(0, seconds);
    void videoRef.current.play().catch(() => {});
  };

  const tabs: { id: ReportTab; label: string }[] = [
    { id: 'overview', label: 'Overview' },
    ...(Object.values(report.kpiScores).some((score) => typeof score === 'number') || telemetry
      ? [{ id: 'skills' as const, label: 'Skill scores' }]
      : []),
    ...(timelineEvents.length ? [{ id: 'timeline' as const, label: 'Key moments' }] : []),
    ...(report.questions.length ? [{ id: 'qa' as const, label: 'Answer review' }] : []),
    ...(transcript.length ? [{ id: 'transcript' as const, label: 'Transcript' }] : []),
  ];

  return (
    <section className="live-report">
      <header className="live-report-header">
        <div>
          <span className="eyebrow">POST-INTERVIEW ANALYSIS</span>
          <h1>{title}</h1>
          <p>{subtitle}</p>
        </div>
        {onGetCoaching ? (
          <div className="live-report-actions">
            <button className="btn-primary" type="button" onClick={onGetCoaching}>
              <Sparkles size={16} />
              Get Personalized Coaching
              <ArrowRight size={16} />
            </button>
            <button className="btn-secondary" type="button" onClick={onNewInterview}>
              Start another interview
            </button>
          </div>
        ) : (
          <button className="btn-primary" type="button" onClick={onNewInterview}>
            Start another interview
          </button>
        )}
      </header>

      <div className="live-report-layout">
        {hasRecording && (
          <aside className="live-report-video-col">
            <article className="live-report-card live-report-video-card">
              <div className="live-report-card-heading">
                <div>
                  <span className="eyebrow">SESSION RECORDING</span>
                  <h2>Review the interview</h2>
                </div>
              </div>
              <video
                ref={videoRef}
                className="live-report-video"
                src={recordingUrl}
                controls
                preload="metadata"
                onLoadedMetadata={(e) => setVideoDuration(e.currentTarget.duration || 0)}
                onTimeUpdate={(e) => setVideoTime(e.currentTarget.currentTime || 0)}
              >
                Your browser does not support video playback.
              </video>
              {timelineEvents.length > 0 && (
                <>
                  <div
                    className="live-report-marker-track"
                    role="group"
                    aria-label="Recording event markers"
                  >
                    <span
                      className="live-report-playhead"
                      aria-hidden="true"
                      style={{
                        left: `${videoDuration ? Math.min(100, (videoTime / videoDuration) * 100) : 0}%`,
                      }}
                    />
                    {timelineEvents.map((event) => (
                      <button
                        key={event.id}
                        type="button"
                        className={`live-report-marker live-report-marker-${event.kind || 'question'}`}
                        style={{
                          left: `${videoDuration ? Math.min(100, (event.seconds / videoDuration) * 100) : 0}%`,
                        }}
                        title={`${formatSeconds(event.seconds)} · ${event.title}`}
                        aria-label={`Seek to ${formatSeconds(event.seconds)}: ${event.title}`}
                        onClick={() => seekTo(event.seconds)}
                      />
                    ))}
                  </div>
                  <div className="live-report-marker-legend" aria-label="Timeline marker legend">
                    <span className="live-report-marker-question-key">Questions</span>
                    <span className="live-report-marker-answer-key">Answers</span>
                    <span className="live-report-marker-camera-key">Camera signals</span>
                  </div>
                </>
              )}
            </article>
          </aside>
        )}

        <div className="live-report-content-col">
          <nav className="live-report-tabs" aria-label="Interview report sections" role="tablist">
            {tabs.map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={activeTab === tab.id}
                className={activeTab === tab.id ? 'active' : ''}
                onClick={() => setActiveTab(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </nav>

          {activeTab === 'overview' && (
            <div className="live-report-content">
              <article className="live-report-card live-report-hero">
                <div className="live-report-hero-gauge">
                  <svg className="live-report-gauge-svg" viewBox="0 0 120 120">
                    <circle className="live-report-gauge-track" cx="60" cy="60" r="50" />
                    <circle
                      className="live-report-gauge-fill"
                      cx="60"
                      cy="60"
                      r="50"
                      strokeDasharray={`${
                        report.overallScore !== undefined
                          ? (Math.min(100, Math.max(0, report.overallScore)) / 100) * 314.16
                          : 0
                      } 314.16`}
                    />
                  </svg>
                  <div className="live-report-gauge-label">
                    <strong>{report.overallScore !== undefined ? report.overallScore : '—'}</strong>
                    {report.overallScore !== undefined && <small>/100</small>}
                  </div>
                </div>
                <div className="live-report-hero-body">
                  <span className="eyebrow">PRACTICE SNAPSHOT</span>
                  <h2 className="live-report-hero-verdict">
                    Interview practice review
                    {report.confidence && (
                      <span className="badge-info text-xs ml-2 font-normal">
                        Analysis confidence: {report.confidence}
                      </span>
                    )}
                  </h2>
                  <p>{report.verdictReason || report.summary || 'Your interview analysis is complete.'}</p>
                  {report.overallScore !== undefined && (
                    <p className="live-report-note">
                      {report.scoreDescription && `${report.scoreDescription} `}
                      This score is a practice signal for this session, not a hiring decision.
                    </p>
                  )}
                  {report.overallScore === undefined && (
                    <p className="live-report-note">
                      Not enough reliable data was available for an overall score; unavailable data is not counted as zero.
                    </p>
                  )}
                </div>
              </article>

              <div className="live-report-score-grid">
                <article className="live-report-card live-report-quick-stats">
                  <span className="eyebrow">QUESTIONS REVIEWED</span>
                  <strong>{report.questions.length}</strong>
                  <span>Question and answer pairs</span>
                </article>
              </div>

              {report.summary && report.summary !== report.verdictReason && (
                <article className="live-report-card">
                  <span className="eyebrow">EXECUTIVE SUMMARY</span>
                  <p className="live-report-summary">{report.summary}</p>
                </article>
              )}

              <div className="live-report-columns">
                <ListCard
                  title="Strengths"
                  values={report.strengths}
                  emptyText="No specific strengths were identified."
                />
                <ListCard
                  title="Areas to improve"
                  values={report.improvements}
                  emptyText="No priority improvements were identified."
                />
              </div>

              {report.questions.length > 0 && (
                <div className="live-report-card live-report-cta-banner">
                  <div>
                    <span className="eyebrow">ANSWER REVIEW</span>
                    <h3>See what worked and what to try next</h3>
                    <p>Review your answers alongside the feedback and scores for each question.</p>
                  </div>
                  <button className="btn-primary" type="button" onClick={() => setActiveTab('qa')}>
                    Review answers <ArrowRight size={16} />
                  </button>
                </div>
              )}

              {report.coachingRecommendations.length > 0 && (
                <article className="live-report-card live-report-practice-plan">
                  <span className="eyebrow">PRACTICE NEXT</span>
                  <h2>Focused next steps</h2>
                  <ol>
                    {report.coachingRecommendations.map((rec, index) => (
                      <li key={`${index}-${rec}`}>{rec}</li>
                    ))}
                  </ol>
                </article>
              )}
            </div>
          )}

          {activeTab === 'skills' && (
            <div className="live-report-content">
              <article className="live-report-card">
                <span className="eyebrow">SKILL SCORES · OUT OF 10</span>
                {Object.entries(report.kpiScores).length ? (
                  <div className="live-report-kpis">
                    {Object.entries(report.kpiScores).map(([name, value]) => (
                      <div className="live-report-kpi" key={name}>
                        <span>{name.replace(/_/g, ' ')}</span>
                        {typeof value === 'number' ? (
                          <>
                            <strong>{value.toFixed(1)}<small>/10</small></strong>
                            <span className="live-report-kpi-track">
                              <i style={{ width: `${Math.min(100, Math.max(0, value * 10))}%` }} />
                            </span>
                          </>
                        ) : (
                          <strong className="live-report-kpi-unavailable">Not scored</strong>
                        )}
                      </div>
                    ))}
                  </div>
                ) : (
                  <p>Performance scoring was not returned for this report.</p>
                )}
              </article>
              {telemetry && (
                <article className="live-report-card">
                  <span className="eyebrow">OPTIONAL ON-CAMERA SIGNALS</span>
                  {cameraMetrics.eyeContact === null || cameraMetrics.posture === null ? (
                    <p>No face was detected often enough to calculate reliable camera metrics.</p>
                  ) : (
                    <div className="live-report-mini-metrics">
                      <span>Average eye contact <strong>{cameraMetrics.eyeContact}%</strong></span>
                      <span>Average posture <strong>{cameraMetrics.posture}%</strong></span>
                      <span>Face detection rate <strong>{cameraMetrics.faceRate}%</strong></span>
                    </div>
                  )}
                  <p className="live-report-note">These are heuristic estimates based on detected frames, not a measure of intent or interview quality.</p>
                </article>
              )}
            </div>
          )}

          {activeTab === 'timeline' && (
            <article className="live-report-card live-report-timeline">
              <div className="live-report-card-heading">
                <div>
                  <span className="eyebrow">SYNCHRONIZED ANALYSIS TIMELINE</span>
                  <h2>Key moments</h2>
                </div>
                <span>{filteredTimelineEvents.length} events</span>
              </div>
              <div className="live-report-timeline-filters" role="toolbar" aria-label="Timeline event filters">
                {(['all', 'question', 'answer', 'camera'] as const).map((filter) => (
                  <button
                    key={filter}
                    type="button"
                    className={`live-report-timeline-filter${timelineFilter === filter ? ' active' : ''}`}
                    onClick={() => setTimelineFilter(filter)}
                  >
                    {filter === 'all'
                      ? `All (${timelineEvents.length})`
                      : filter === 'question'
                        ? 'Questions'
                        : filter === 'answer'
                          ? 'Answers'
                          : 'Camera Signals'}
                  </button>
                ))}
              </div>
              {filteredTimelineEvents.length ? (
                <ol>
                  {filteredTimelineEvents.map((event) => (
                    <li key={event.id}>
                      <button
                        type="button"
                        className={`live-report-timeline-event live-report-timeline-${event.kind || 'question'}`}
                        onClick={() => seekTo(event.seconds)}
                        disabled={!hasRecording}
                      >
                        <time>{formatSeconds(event.seconds)}</time>
                        <span><strong>{event.title}</strong><small>{event.description}</small></span>
                        {hasRecording && <b>Play</b>}
                      </button>
                    </li>
                  ))}
                </ol>
              ) : (
                <p>No timestamped events match this filter.</p>
              )}
            </article>
          )}

          {activeTab === 'qa' && (
            <div className="live-report-content">
              {report.questions.length ? report.questions.map((question, index) => (
                <article className="live-report-card live-report-question-accordion" key={question.id || index}>
                  <button
                    type="button"
                    className="live-report-accordion-header"
                    aria-expanded={openQuestion === question.id}
                    onClick={() => setOpenQuestion(openQuestion === question.id ? null : question.id)}
                  >
                    <div className="live-report-accordion-title">
                      <span className="eyebrow">{question.category || 'QUESTION'} · {String(index + 1).padStart(2, '0')}</span>
                      <strong>{question.question || 'Question text unavailable'}</strong>
                    </div>
                    <div className="live-report-question-scores">
                      <span>Communication <b>{formatQuestionScore(question.communicationScore)}</b></span>
                      <span>Content <b>{formatQuestionScore(question.contentScore)}</b></span>
                      <span>Relevance <b>{formatQuestionScore(question.relevanceScore)}</b></span>
                    </div>
                  </button>
                  {openQuestion === question.id && (
                    <div className="live-report-accordion-inner">
                      <div className="live-report-qa-columns">
                        <div className="live-report-qa-col">
                          <h3>Your answer</h3>
                          <p>{question.candidateAnswer || 'No answer was captured.'}</p>
                          {question.starBreakdown && (
                            <div className="live-report-star-breakdown" aria-label="STAR answer elements">
                              <h4>STAR elements</h4>
                              {(['situation', 'task', 'action', 'result'] as const).map((part) => (
                                <span className={question.starBreakdown?.[part] ? 'present' : 'missing'} key={part}>
                                  {part}: {question.starBreakdown?.[part] ? 'covered' : 'not identified'}
                                </span>
                              ))}
                            </div>
                          )}
                        </div>
                        <div className="live-report-qa-col live-report-feedback">
                          <h3>Feedback</h3>
                          {question.feedbackEvidence && (
                            <blockquote>
                              <span>Evidence from your answer</span>
                              “{question.feedbackEvidence}”
                            </blockquote>
                          )}
                          {question.feedbackStrength && <FeedbackItem label="What worked" value={question.feedbackStrength} />}
                          {question.feedbackImprovement && <FeedbackItem label="Improve next time" value={question.feedbackImprovement} />}
                          {question.feedbackNextStep && <FeedbackItem label="Try this" value={question.feedbackNextStep} />}
                          {!question.feedbackStrength && !question.feedbackImprovement && !question.feedbackNextStep && (
                            <p>{question.feedback || 'No detailed feedback was returned.'}</p>
                          )}
                          {question.bodyLanguageObservation && (
                            <p className="live-report-body-observation">
                              <strong>On-camera note:</strong> {question.bodyLanguageObservation}
                            </p>
                          )}
                        </div>
                      </div>
                    </div>
                  )}
                </article>
              )) : <article className="live-report-card"><p>No question-level analysis is available.</p></article>}
            </div>
          )}

          {activeTab === 'transcript' && (
            <article className="live-report-card live-report-transcript">
              <div className="live-report-card-heading">
                <div><span className="eyebrow">INTERVIEW TRANSCRIPT</span><h2>{transcript.length} captured turns</h2></div>
              </div>
              {transcript.length ? (
                <ol>
                  {transcript.map((turn, index) => (
                    <li key={`${turn.startSeconds}-${index}`}>
                      {hasRecording ? (
                        <button type="button" className="live-report-transcript-seek" onClick={() => seekTo(turn.startSeconds)}>
                          {formatSeconds(turn.startSeconds)}
                        </button>
                      ) : <time>{formatSeconds(turn.startSeconds)}</time>}
                      <div>
                        <span>{turn.speaker === 'interviewer' ? 'Interviewer' : turn.speaker === 'candidate' ? 'You' : 'Transcript'}</span>
                        <p>{turn.text}</p>
                      </div>
                    </li>
                  ))}
                </ol>
              ) : <p>No transcript turns were captured.</p>}
            </article>
          )}
        </div>
      </div>
    </section>
  );
}

function ListCard({
  title,
  values,
  emptyText,
}: {
  title: string;
  values: string[];
  emptyText: string;
}) {
  return (
    <article className="live-report-card live-report-list">
      <span className="eyebrow">{title}</span>
      {values.length ? <ul>{values.map((value, index) => <li key={`${index}-${value}`}>{value}</li>)}</ul> : <p>{emptyText}</p>}
    </article>
  );
}

function FeedbackItem({ label, value }: { label: string; value: string }) {
  return (
    <div className="live-report-feedback-item">
      <strong>{label}</strong>
      <p>{value}</p>
    </div>
  );
}

function formatQuestionScore(score: number | null): string {
  return typeof score === 'number' && Number.isFinite(score)
    ? `${score.toFixed(1)}/10`
    : 'Not scored';
}
