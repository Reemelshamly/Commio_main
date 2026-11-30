import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  Circle,
  Clock3,
  Eye,
  Lightbulb,
  Gauge,
  MessageSquareText,
  Play,
  ScanFace,
  Sparkles,
  User,
} from 'lucide-react';
import type { SessionTelemetry } from '../lib/video-analysis';
import type { FacialAnalysisSummary } from '../lib/recorded-interview-client';
import { withMeasuredEyeContactKpi } from '../lib/eye-contact-kpi';
import '../styles/live-session.css';

export interface PostInterviewQuestion {
  id: string;
  question: string;
  category: string;
  timestampSeconds?: number;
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

export type GazeTimelineCategory =
  | 'looking_at_camera'
  | 'brief_gaze_shift'
  | 'prolonged_looking_away';

export interface PostInterviewTimelineEvent {
  id: string;
  seconds: number;
  endSeconds?: number;
  kind?: 'question' | 'answer' | 'camera' | 'facial';
  facialCategory?: 'gaze' | 'smile' | 'eyebrow' | 'blink' | 'camera';
  gazeType?: GazeTimelineCategory;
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
  behaviorTimeline?: Array<{
    start_time: number;
    end_time: number;
    video_metrics: {
      face_presence_ratio: number;
      head_motion_mean: number;
      gaze_stability: number;
    };
  }>;
  facialAnalysis?: FacialAnalysisSummary | null;
}

type TimelineFilter =
  | 'all'
  | 'question'
  | 'answer'
  | 'brief_gaze_shift'
  | 'prolonged_looking_away';
type ReportTab = 'overview' | 'skills' | 'timeline' | 'qa' | 'transcript';

function formatSeconds(seconds: number): string {
  const safeSeconds = Math.max(0, Math.floor(seconds));
  return `${String(Math.floor(safeSeconds / 60)).padStart(2, '0')}:${String(safeSeconds % 60).padStart(2, '0')}`;
}

function overviewScoreTone(score?: number): 'strong' | 'steady' | 'focus' | 'empty' {
  if (typeof score !== 'number') return 'empty';
  if (score >= 75) return 'strong';
  if (score >= 55) return 'steady';
  return 'focus';
}

function tenPointTone(score: number | null | undefined): 'strong' | 'steady' | 'focus' | 'empty' {
  if (typeof score !== 'number' || !Number.isFinite(score)) return 'empty';
  return overviewScoreTone(score * 10);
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
  facialAnalysis: facialAnalysisProp,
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
  facialAnalysis?: FacialAnalysisSummary | null;
}) {
  const [activeTab, setActiveTab] = useState<ReportTab>('overview');
  const [openQuestion, setOpenQuestion] = useState<string | null>(report.questions[0]?.id ?? null);
  const [timelineFilter, setTimelineFilter] = useState<TimelineFilter>('all');
  const [videoDuration, setVideoDuration] = useState(0);
  const [videoTime, setVideoTime] = useState(0);
  const [hoveredMarker, setHoveredMarker] = useState<PostInterviewTimelineEvent | null>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const hasRecording = Boolean(recordingUrl || recordingFile);
  const facialAnalysis = facialAnalysisProp ?? report.facialAnalysis;
  const displayKpiScores = useMemo(
    () => withMeasuredEyeContactKpi(report.kpiScores, facialAnalysis),
    [facialAnalysis, report.kpiScores],
  );
  const hasMeasuredEyeContact =
    facialAnalysis?.status === 'completed' &&
    typeof facialAnalysis.gaze?.eye_contact_percent === 'number' &&
    Number.isFinite(facialAnalysis.gaze.eye_contact_percent);
  const displayOverallScore = useMemo(() => {
    if (!hasMeasuredEyeContact) return report.overallScore;
    const values = Object.values(displayKpiScores).filter(
      (value): value is number => typeof value === 'number' && Number.isFinite(value),
    );
    if (!values.length) return report.overallScore;
    const average = values.reduce((sum, value) => sum + value, 0) / values.length;
    return Math.round(average <= 10 ? average * 10 : average);
  }, [displayKpiScores, hasMeasuredEyeContact, report.overallScore]);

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

  const rawDuration = useMemo(() => {
    if (Number.isFinite(videoDuration) && videoDuration > 0) {
      return videoDuration;
    }
    const tipsEnd = (report.behaviorTimeline ?? []).reduce((max, seg) => Math.max(max, seg.end_time), 0);
    const facialEnd = (facialAnalysis?.events ?? []).reduce((max, ev) => Math.max(max, ev.end_seconds), 0);
    const telemetryEnd = telemetry?.samples?.length
      ? Math.max(
          0,
          (telemetry.samples[telemetry.samples.length - 1].timestamp -
            (telemetry.recordingStartTime ?? telemetry.startTime)) /
            1000,
        )
      : 0;
    return Math.max(tipsEnd, facialEnd, telemetryEnd, 0);
  }, [facialAnalysis, report.behaviorTimeline, telemetry, videoDuration]);

  const timelineEvents = useMemo(() => {
    // 1. Gather all questions and answers
    const questionEvents: PostInterviewTimelineEvent[] = [];
    const detectedQuestionTimes: number[] = [];

    // 1a. From report.questions (AI analysis questions)
    (report.questions || []).forEach((q, idx) => {
      let qTime: number | null = null;
      if (typeof q.timestampSeconds === 'number' && Number.isFinite(q.timestampSeconds)) {
        qTime = q.timestampSeconds;
      } else if (transcript.length > 0) {
        // Try finding matching turn in transcript by text overlap
        const cleanQ = q.question.toLowerCase().replace(/[^a-z0-9\s]/g, '');
        const qWords = cleanQ.split(/\s+/).filter((w) => w.length > 3);
        const matchTurn = transcript.find((turn) => {
          const lower = turn.text.toLowerCase();
          return (
            qWords.length > 0 &&
            qWords.filter((w) => lower.includes(w)).length >= Math.min(3, qWords.length)
          );
        });
        if (matchTurn) {
          qTime = matchTurn.startSeconds;
        } else if (q.candidateAnswer) {
          // Find where candidate answer begins; question occurs right before
          const cleanA = q.candidateAnswer.toLowerCase().replace(/[^a-z0-9\s]/g, '');
          const ansWords = cleanA.split(/\s+/).filter((w) => w.length > 3);
          const ansTurn = transcript.find((turn) => {
            const lower = turn.text.toLowerCase();
            return (
              ansWords.length > 0 &&
              ansWords.filter((w) => lower.includes(w)).length >= Math.min(3, ansWords.length)
            );
          });
          if (ansTurn) {
            qTime = Math.max(0, ansTurn.startSeconds - 2);
          }
        }
      }

      if (qTime === null) {
        // Fallback: space evenly across interview duration
        const total = rawDuration > 0 ? rawDuration : 60;
        qTime = Math.round(((idx + 0.3) / Math.max(1, report.questions.length)) * total);
      }

      detectedQuestionTimes.push(qTime);
      questionEvents.push({
        id: `question-report-${q.id || idx}`,
        seconds: qTime,
        kind: 'question',
        title: q.question.length > 60 ? `${q.question.slice(0, 57)}...` : q.question,
        description: q.question,
      });
    });

    // 1b. From transcript turns: identify questions vs answers
    const transcriptEvents: PostInterviewTimelineEvent[] = transcript.map((turn, index) => {
      const trimmed = turn.text.trim();
      const isExplicitInterviewer = turn.speaker === 'interviewer';
      const looksLikeQuestion =
        turn.speaker !== 'candidate' &&
        (trimmed.endsWith('?') ||
          /^(what|why|how|can you|could you|tell me|describe|explain|walk me through|share with|in your opinion)/i.test(
            trimmed,
          ));

      // Avoid duplicate question marker if already captured from report.questions within 3s
      const isNearDetectedQ = detectedQuestionTimes.some(
        (t) => Math.abs(t - turn.startSeconds) < 3,
      );

      const isQuestion = (isExplicitInterviewer || looksLikeQuestion) && !isNearDetectedQ;

      return {
        id: `transcript-${index}-${turn.startSeconds}`,
        seconds: turn.startSeconds,
        kind: isQuestion ? ('question' as const) : ('answer' as const),
        title: isQuestion
          ? trimmed.length > 60
            ? `${trimmed.slice(0, 57)}...`
            : trimmed
          : 'Your answer',
        description: trimmed,
      };
    });

    // 1c. From report.timelineEvents (if any pre-existing questions/answers)
    const preExistingQa = (report.timelineEvents || []).filter(
      (e) => e.kind === 'question' || e.kind === 'answer',
    );

    const baseQaEvents = [...questionEvents, ...transcriptEvents, ...preExistingQa];

    // 2. Pre-existing gaze events if already present
    const preExistingGaze = (report.timelineEvents || []).filter(
      (e): e is PostInterviewTimelineEvent =>
        e.gazeType === 'brief_gaze_shift' ||
        e.gazeType === 'prolonged_looking_away',
    );

    const gazeEvents: PostInterviewTimelineEvent[] = [...preExistingGaze];

    if (!preExistingGaze.length) {
      // Identify gaze shifts (Brief gaze shifts & Prolonged looking away)
      const facialGazeEvents = (facialAnalysis?.events ?? []).filter((e) => e.category === 'gaze');
      if (facialGazeEvents.length > 0) {
        for (const event of facialGazeEvents) {
          const start = event.start_seconds;
          const end = event.end_seconds ?? start + 0.5;
          const duration = Math.max(0.2, end - start);
          const isBrief = duration < 2.0;
          const gazeType: GazeTimelineCategory = isBrief ? 'brief_gaze_shift' : 'prolonged_looking_away';
          const title = isBrief ? 'Brief gaze shift' : 'Prolonged looking away';
          const description =
            event.description ||
            (isBrief
              ? `Brief glance away lasting ${duration.toFixed(1)}s before returning to camera.`
              : `Looked away from camera for ${duration.toFixed(1)}s.`);

          gazeEvents.push({
            id: `gaze-${event.id || start.toFixed(2)}`,
            seconds: start,
            endSeconds: end,
            kind: 'facial',
            facialCategory: 'gaze',
            gazeType,
            title,
            description,
          });
        }
      } else if (telemetry?.samples?.length) {
        const samples = [...telemetry.samples].sort((a, b) => a.timestamp - b.timestamp);
        const startTime = telemetry.recordingStartTime ?? telemetry.startTime;
        let shiftStart: number | null = null;
        let shiftEnd: number | null = null;

        for (const sample of samples) {
          if (!sample.faceVisible) continue;
          const sec = Math.max(0, (sample.timestamp - startTime) / 1000);
          const isAway = sample.eyeContactScore < 50;

          if (isAway) {
            if (shiftStart === null) shiftStart = sec;
            shiftEnd = sec;
          } else if (shiftStart !== null && shiftEnd !== null) {
            const duration = Math.max(0.2, shiftEnd - shiftStart);
            const isBrief = duration < 2.0;
            const gazeType: GazeTimelineCategory = isBrief ? 'brief_gaze_shift' : 'prolonged_looking_away';
            gazeEvents.push({
              id: `gaze-telemetry-${shiftStart.toFixed(2)}`,
              seconds: shiftStart,
              endSeconds: shiftEnd,
              kind: 'facial',
              gazeType,
              title: isBrief ? 'Brief gaze shift' : 'Prolonged looking away',
              description: isBrief
                ? `Glanced away from camera for ${duration.toFixed(1)}s.`
                : `Looked away from camera for ${duration.toFixed(1)}s.`,
            });
            shiftStart = null;
            shiftEnd = null;
          }
        }
        if (shiftStart !== null && shiftEnd !== null) {
          const duration = Math.max(0.2, shiftEnd - shiftStart);
          const isBrief = duration < 2.0;
          const gazeType: GazeTimelineCategory = isBrief ? 'brief_gaze_shift' : 'prolonged_looking_away';
          gazeEvents.push({
            id: `gaze-telemetry-${shiftStart.toFixed(2)}`,
            seconds: shiftStart,
            endSeconds: shiftEnd,
            kind: 'facial',
            gazeType,
            title: isBrief ? 'Brief gaze shift' : 'Prolonged looking away',
            description: isBrief
              ? `Glanced away from camera for ${duration.toFixed(1)}s.`
              : `Looked away from camera for ${duration.toFixed(1)}s.`,
          });
        }
      } else if (report.behaviorTimeline?.length) {
        for (const seg of report.behaviorTimeline) {
          if (
            seg.video_metrics.face_presence_ratio >= 0.5 &&
            seg.video_metrics.gaze_stability < 0.5 &&
            seg.end_time > seg.start_time
          ) {
            const duration = seg.end_time - seg.start_time;
            const isBrief = duration < 2.0;
            const gazeType: GazeTimelineCategory = isBrief ? 'brief_gaze_shift' : 'prolonged_looking_away';
            gazeEvents.push({
              id: `gaze-seg-${seg.start_time.toFixed(2)}`,
              seconds: seg.start_time,
              endSeconds: seg.end_time,
              kind: 'facial',
              gazeType,
              title: isBrief ? 'Brief gaze shift' : 'Prolonged looking away',
              description: isBrief
                ? `Brief gaze instability for ${duration.toFixed(1)}s.`
                : `Prolonged gaze shift away from camera for ${duration.toFixed(1)}s.`,
            });
          }
        }
      }
    }

    return [...baseQaEvents, ...gazeEvents].sort((a, b) => a.seconds - b.seconds);
  }, [facialAnalysis, rawDuration, report.behaviorTimeline, report.questions, report.timelineEvents, telemetry, transcript]);

  const filteredTimelineEvents = useMemo(() => {
    if (timelineFilter === 'all') return timelineEvents;
    if (timelineFilter === 'question' || timelineFilter === 'answer') {
      return timelineEvents.filter((event) => event.kind === timelineFilter);
    }
    return timelineEvents.filter((event) => event.gazeType === timelineFilter);
  }, [timelineEvents, timelineFilter]);

  const seekTo = (seconds: number) => {
    if (!videoRef.current || !Number.isFinite(seconds)) return;
    videoRef.current.currentTime = Math.min(
      videoDuration || Number.POSITIVE_INFINITY,
      Math.max(0, seconds),
    );
    void videoRef.current.play().catch(() => {});
  };

  const previewAt = (seconds: number) => {
    const video = videoRef.current;
    if (!video || !Number.isFinite(seconds)) return;
    video.pause();
    video.currentTime = Math.min(
      videoDuration || Number.POSITIVE_INFINITY,
      Math.max(0, seconds),
    );
  };

  const timelineFilters: { id: TimelineFilter; label: string }[] = [
    {
      id: 'all',
      label: `All (${timelineEvents.length})`,
    },
    {
      id: 'question',
      label: `Questions (${timelineEvents.filter((e) => e.kind === 'question').length})`,
    },
    {
      id: 'answer',
      label: `Answers (${timelineEvents.filter((e) => e.kind === 'answer').length})`,
    },
    {
      id: 'brief_gaze_shift',
      label: `Brief gaze shifts (${timelineEvents.filter((e) => e.gazeType === 'brief_gaze_shift').length})`,
    },
    {
      id: 'prolonged_looking_away',
      label: `Prolonged looking away (${timelineEvents.filter((e) => e.gazeType === 'prolonged_looking_away').length})`,
    },
  ];

  const speechMarkers = useMemo(() => {
    return timelineEvents.filter((event) => event.kind === 'question');
  }, [timelineEvents]);

  const gazeShiftMarkers = useMemo(() => {
    return timelineEvents.filter(
      (event) =>
        event.gazeType === 'brief_gaze_shift' ||
        event.gazeType === 'prolonged_looking_away',
    );
  }, [timelineEvents]);

  const effectiveDuration = useMemo(() => {
    if (rawDuration > 0) return rawDuration;
    const maxTimelineEvent = timelineEvents.reduce(
      (max, e) => Math.max(max, e.endSeconds ?? e.seconds),
      0,
    );
    return Math.max(maxTimelineEvent, 0.001);
  }, [rawDuration, timelineEvents]);

  const playheadPercent =
    effectiveDuration > 0
      ? Math.min(100, Math.max(0, (videoTime / effectiveDuration) * 100))
      : 0;

  const tabs: { id: ReportTab; label: string }[] = [
    { id: 'overview', label: 'Overview' },
    ...(Object.values(displayKpiScores).some((score) => typeof score === 'number') ||
    telemetry ||
    facialAnalysis?.status === 'completed'
      ? [{ id: 'skills' as const, label: 'Skill scores' }]
      : []),
    ...(timelineEvents.length ? [{ id: 'timeline' as const, label: 'Interactive timeline' }] : []),
    ...(report.questions.length ? [{ id: 'qa' as const, label: 'Answer review' }] : []),
    ...(transcript.length ? [{ id: 'transcript' as const, label: 'Transcript' }] : []),
  ];

  const overviewStrengths = report.strengths.filter(Boolean).slice(0, 4);
  const overviewImprovements = report.improvements.filter(Boolean).slice(0, 4);
  const overviewPractice = report.coachingRecommendations.find(Boolean);
  const eyeContactPercent = facialAnalysis?.gaze?.eye_contact_percent;
  const faceDetectedPercent = facialAnalysis?.face_detection_rate_percent;
  const skillEyeContactPercent = eyeContactPercent ?? cameraMetrics.eyeContact;
  const skillFaceDetectionRate = faceDetectedPercent ?? cameraMetrics.faceRate;
  const gazeCoveragePercent = facialAnalysis?.gaze?.classifiable_coverage_percent;
  const scoreTone = overviewScoreTone(displayOverallScore);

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
              {(speechMarkers.length > 0 || gazeShiftMarkers.length > 0) && (
                <>
                  <div className="live-report-video-timeline-header">
                    <span className="live-report-video-timeline-label">Interactive timeline</span>
                    <span className="live-report-marker-tooltip-time">
                      {formatSeconds(videoTime)} / {formatSeconds(effectiveDuration)}
                    </span>
                  </div>

                  <div
                    className="live-report-marker-track"
                    role="group"
                    aria-label="Interactive timeline marker track"
                  >
                    <span
                      className="live-report-playhead"
                      aria-hidden="true"
                      style={{
                        left: `${playheadPercent}%`,
                      }}
                    />

                    {/* Track 1: Questions line track */}
                    <div
                      className="live-report-marker-line live-report-marker-line-qa"
                      aria-label="Questions line track"
                    >
                      {speechMarkers.map((event) => {
                        const leftPercent =
                          effectiveDuration > 0
                            ? Math.min(100, Math.max(0, (event.seconds / effectiveDuration) * 100))
                            : 0;
                        return (
                          <button
                            key={event.id}
                            type="button"
                            className={`live-report-marker live-report-marker-${event.kind || 'question'}`}
                            style={{
                              left: `${leftPercent}%`,
                            }}
                            title={`${formatSeconds(event.seconds)} · ${event.title}`}
                            aria-label={`Seek to ${formatSeconds(event.seconds)}: ${event.title}`}
                            onClick={() => seekTo(event.seconds)}
                            onMouseEnter={() => {
                              setHoveredMarker(event);
                              previewAt(event.seconds);
                            }}
                            onMouseLeave={() => setHoveredMarker(null)}
                            onFocus={() => {
                              setHoveredMarker(event);
                              previewAt(event.seconds);
                            }}
                            onBlur={() => setHoveredMarker(null)}
                          />
                        );
                      })}
                    </div>

                    {/* Track 2: Brief gaze shifts and prolonged looking away */}
                    <div
                      className="live-report-marker-line live-report-marker-line-visual"
                      aria-label="Gaze shifts line track"
                    >
                      {gazeShiftMarkers.map((event) => {
                        const leftPercent =
                          effectiveDuration > 0
                            ? Math.min(100, Math.max(0, (event.seconds / effectiveDuration) * 100))
                            : 0;
                        const markerClass =
                          event.gazeType === 'brief_gaze_shift'
                            ? 'live-report-marker-brief-shift'
                            : 'live-report-marker-prolonged-shift';

                        return (
                          <button
                            key={event.id}
                            type="button"
                            className={`live-report-marker ${markerClass}`}
                            style={{
                              left: `${leftPercent}%`,
                            }}
                            title={`${formatSeconds(event.seconds)} · ${event.title}`}
                            aria-label={`Seek to ${formatSeconds(event.seconds)}: ${event.title}`}
                            onClick={() => seekTo(event.seconds)}
                            onMouseEnter={() => {
                              setHoveredMarker(event);
                              previewAt(event.seconds);
                            }}
                            onMouseLeave={() => setHoveredMarker(null)}
                            onFocus={() => {
                              setHoveredMarker(event);
                              previewAt(event.seconds);
                            }}
                            onBlur={() => setHoveredMarker(null)}
                          />
                        );
                      })}
                    </div>

                    {hoveredMarker && effectiveDuration > 0 && (
                      <div
                        className="live-report-marker-tooltip"
                        style={{
                          left: `${Math.min(92, Math.max(8, (hoveredMarker.seconds / effectiveDuration) * 100))}%`,
                        }}
                      >
                        <span className="live-report-marker-tooltip-time">
                          {formatSeconds(hoveredMarker.seconds)}
                          {hoveredMarker.endSeconds !== undefined &&
                            `–${formatSeconds(hoveredMarker.endSeconds)}`}
                        </span>
                        <span className="live-report-marker-tooltip-title">{hoveredMarker.title}</span>
                        {hoveredMarker.description && (
                          <span className="live-report-marker-tooltip-desc">
                            {hoveredMarker.description}
                          </span>
                        )}
                      </div>
                    )}
                  </div>

                  <div className="live-report-marker-legend" aria-label="Interactive timeline legend">
                    <div className="live-report-marker-legend-group">
                      <span className="live-report-marker-legend-title">Interview:</span>
                      <span className="live-report-marker-question-key">Questions</span>
                    </div>
                    <div className="live-report-marker-legend-group">
                      <span className="live-report-marker-legend-title">Gaze &amp; Presence:</span>
                      <span className="live-report-marker-camera-key">Looking at camera (Default)</span>
                      <span className="live-report-marker-brief-shift-key">Brief gaze shifts</span>
                      <span className="live-report-marker-prolonged-shift-key">Prolonged looking away</span>
                    </div>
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
            <div className="live-report-content live-report-overview">
              <article className="live-report-card live-report-overview-hero">
                <div className="live-report-overview-hero-main">
                  <div
                    className={`live-report-score-ring is-${scoreTone}`}
                    style={{
                      ['--p' as string]:
                        typeof displayOverallScore === 'number'
                          ? Math.min(100, Math.max(0, displayOverallScore))
                          : 0,
                    }}
                    aria-label={
                      typeof displayOverallScore === 'number'
                        ? `Overall score ${displayOverallScore} out of 100`
                        : 'Overall score not available'
                    }
                  >
                    <div className="live-report-score-ring-inner">
                      <strong>
                        {typeof displayOverallScore === 'number' ? displayOverallScore : '—'}
                      </strong>
                      <span>of 100</span>
                    </div>
                  </div>

                  <div className="live-report-overview-hero-copy">
                    <div className="live-report-overview-kicker">
                      <span className="eyebrow">Session result</span>
                      {report.confidence && (
                        <span className="live-report-overview-pill">
                          Confidence · {report.confidence}
                        </span>
                      )}
                    </div>
                    <h2>{report.verdict || 'Interview practice review'}</h2>
                    <p>
                      {report.verdictReason ||
                        report.summary ||
                        'Your interview analysis is complete.'}
                    </p>
                    <p className="live-report-overview-note">
                      {typeof displayOverallScore === 'number'
                        ? `${report.scoreDescription ? `${report.scoreDescription} ` : ''}This is a practice signal, not a hiring decision.`
                        : 'Not enough reliable data for an overall score.'}
                    </p>
                  </div>
                </div>

                <div className="live-report-overview-stats" aria-label="Session snapshot">
                  <button
                    type="button"
                    className="live-report-overview-stat"
                    onClick={() => report.questions.length > 0 && setActiveTab('qa')}
                    disabled={report.questions.length === 0}
                  >
                    <span className="live-report-overview-stat-icon">
                      <MessageSquareText size={16} />
                    </span>
                    <span>
                      <strong>{report.questions.length}</strong>
                      <small>Questions reviewed</small>
                    </span>
                    {report.questions.length > 0 && <ArrowRight size={14} />}
                  </button>

                  <div className="live-report-overview-stat">
                    <span className="live-report-overview-stat-icon">
                      <Eye size={16} />
                    </span>
                    <span>
                      <strong>
                        {facialAnalysis?.status === 'completed' && eyeContactPercent != null
                          ? `${eyeContactPercent}%`
                          : '—'}
                      </strong>
                      <small>Eye contact</small>
                    </span>
                  </div>

                  <div className="live-report-overview-stat">
                    <span className="live-report-overview-stat-icon">
                      <ScanFace size={16} />
                    </span>
                    <span>
                      <strong>
                        {facialAnalysis?.status === 'completed' && faceDetectedPercent != null
                          ? `${faceDetectedPercent}%`
                          : facialAnalysis?.status === 'error'
                            ? 'N/A'
                            : '—'}
                      </strong>
                      <small>
                        {facialAnalysis?.status === 'error'
                          ? facialAnalysis.error || 'Face analysis unavailable'
                          : 'Face detected'}
                      </small>
                    </span>
                  </div>
                </div>
              </article>

              <div className="live-report-overview-split">
                <article className="live-report-card live-report-overview-panel is-strength">
                  <div className="live-report-overview-panel-head">
                    <span className="live-report-overview-panel-icon">
                      <CheckCircle2 size={18} />
                    </span>
                    <div>
                      <h3>What went well</h3>
                      <p>Keep doing these in the next round.</p>
                    </div>
                  </div>
                  {overviewStrengths.length > 0 ? (
                    <ul>
                      {overviewStrengths.map((item) => (
                        <li key={item}>
                          <CheckCircle2 size={14} />
                          <span>{item}</span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="live-report-overview-empty">
                      No specific strengths were identified.
                    </p>
                  )}
                </article>

                <article className="live-report-card live-report-overview-panel is-focus">
                  <div className="live-report-overview-panel-head">
                    <span className="live-report-overview-panel-icon">
                      <AlertTriangle size={18} />
                    </span>
                    <div>
                      <h3>Focus next</h3>
                      <p>The highest-leverage places to improve.</p>
                    </div>
                  </div>
                  {overviewImprovements.length > 0 ? (
                    <ul>
                      {overviewImprovements.map((item) => (
                        <li key={item}>
                          <AlertTriangle size={14} />
                          <span>{item}</span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="live-report-overview-empty">
                      No priority improvements were identified.
                    </p>
                  )}
                  {report.questions.length > 0 && (
                    <button type="button" onClick={() => setActiveTab('qa')}>
                      See answer feedback
                      <ArrowRight size={14} />
                    </button>
                  )}
                </article>
              </div>

              {overviewPractice && (
                <article className="live-report-card live-report-overview-practice">
                  <span className="live-report-overview-panel-icon">
                    <Sparkles size={18} />
                  </span>
                  <div>
                    <span className="eyebrow">Try next</span>
                    <p>{overviewPractice}</p>
                  </div>
                </article>
              )}
            </div>
          )}

          {activeTab === 'skills' && (
            <div className="live-report-content live-report-skills">
              <article className="live-report-card">
                <div className="live-report-section-head">
                  <span className="live-report-section-icon">
                    <Gauge size={18} />
                  </span>
                  <div>
                    <span className="eyebrow">Skill scores</span>
                    <h2>How each skill landed</h2>
                    <p>Each skill is scored out of 10 from this session.</p>
                  </div>
                </div>
                {Object.entries(displayKpiScores).length ? (
                  <div className="live-report-kpis">
                    {Object.entries(displayKpiScores).map(([name, value]) => {
                      const tone = tenPointTone(value);
                      return (
                        <div className={`live-report-kpi is-${tone}`} key={name}>
                          <span>{name.replace(/_/g, ' ')}</span>
                          {typeof value === 'number' ? (
                            <>
                              <strong>
                                {value.toFixed(1)}
                                <small>/10</small>
                              </strong>
                              <span className="live-report-kpi-track">
                                <i style={{ width: `${Math.min(100, Math.max(0, value * 10))}%` }} />
                              </span>
                            </>
                          ) : (
                            <strong className="live-report-kpi-unavailable">Not scored</strong>
                          )}
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <p className="live-report-empty-copy">
                    Performance scoring was not returned for this report.
                  </p>
                )}
              </article>
              {(telemetry || facialAnalysis?.status === 'completed') && (
                <article className="live-report-card">
                  <div className="live-report-section-head">
                    <span className="live-report-section-icon">
                      <Eye size={18} />
                    </span>
                    <div>
                      <span className="eyebrow">On-camera signals</span>
                      <h2>Presence while speaking</h2>
                      <p>Eye contact uses recorded gaze when available; posture uses live telemetry.</p>
                    </div>
                  </div>
                  <div className="live-report-overview-stats">
                    <div className="live-report-overview-stat">
                      <span className="live-report-overview-stat-icon">
                        <Eye size={16} />
                      </span>
                      <span>
                        <strong>
                          {skillEyeContactPercent == null ? '—' : `${skillEyeContactPercent}%`}
                        </strong>
                        <small>Eye contact</small>
                      </span>
                    </div>
                    {cameraMetrics.posture !== null && (
                      <div className="live-report-overview-stat">
                        <span className="live-report-overview-stat-icon">
                          <User size={16} />
                        </span>
                        <span>
                          <strong>{cameraMetrics.posture}%</strong>
                          <small>Average posture</small>
                        </span>
                      </div>
                    )}
                    {skillFaceDetectionRate != null && (
                      <div className="live-report-overview-stat">
                        <span className="live-report-overview-stat-icon">
                          <ScanFace size={16} />
                        </span>
                        <span>
                          <strong>{skillFaceDetectionRate}%</strong>
                          <small>Face detection rate</small>
                        </span>
                      </div>
                    )}
                  </div>
                  {skillEyeContactPercent == null && (
                    <p className="live-report-empty-copy">
                      Not enough classifiable eye-gaze data
                      {gazeCoveragePercent == null
                        ? '.'
                        : ` (${gazeCoveragePercent}% of frames were classifiable).`}
                    </p>
                  )}
                </article>
              )}
            </div>
          )}

          {activeTab === 'timeline' && (
            <article className="live-report-card live-report-timeline">
              <div className="live-report-section-head">
                <span className="live-report-section-icon">
                  <Clock3 size={18} />
                </span>
                <div>
                  <span className="eyebrow">Interactive timeline</span>
                  <h2>Moments worth reviewing</h2>
                  <p>
                    {hasRecording
                      ? 'Hover to preview, click to play from that moment.'
                      : 'Key questions, answers, and gaze shifts from this session.'}
                  </p>
                </div>
                <span className="live-report-overview-pill">
                  {filteredTimelineEvents.length} events
                </span>
              </div>
              <div className="live-report-timeline-filters" role="toolbar" aria-label="Interactive timeline filters">
                {timelineFilters.map((filter) => (
                  <button
                    key={filter.id}
                    type="button"
                    className={`live-report-timeline-filter${timelineFilter === filter.id ? ' active' : ''}`}
                    onClick={() => setTimelineFilter(filter.id)}
                  >
                    {filter.label}
                  </button>
                ))}
              </div>
              {filteredTimelineEvents.length ? (
                <ol>
                  {filteredTimelineEvents.map((event) => {
                    const eventClass =
                      event.kind === 'question'
                        ? 'live-report-timeline-question'
                        : event.kind === 'answer'
                          ? 'live-report-timeline-answer'
                          : event.gazeType === 'brief_gaze_shift'
                            ? 'live-report-timeline-brief-shift'
                            : event.gazeType === 'prolonged_looking_away'
                              ? 'live-report-timeline-prolonged-shift'
                              : 'live-report-timeline-noface';
                    const EventIcon =
                      event.kind === 'question'
                        ? MessageSquareText
                        : event.kind === 'answer'
                          ? User
                          : event.gazeType === 'brief_gaze_shift'
                            ? Eye
                            : event.gazeType === 'prolonged_looking_away'
                              ? AlertTriangle
                              : ScanFace;

                    return (
                      <li key={event.id}>
                        <button
                          type="button"
                          className={`live-report-timeline-event ${eventClass}`}
                          onClick={() => seekTo(event.seconds)}
                          onMouseEnter={() => hasRecording && previewAt(event.seconds)}
                          onFocus={() => hasRecording && previewAt(event.seconds)}
                          disabled={!hasRecording}
                        >
                          <span className="live-report-timeline-icon">
                            <EventIcon size={15} />
                          </span>
                          <time>{formatSeconds(event.seconds)}</time>
                          <span>
                            <strong>{event.title}</strong>
                            <small>{event.description}</small>
                          </span>
                          {hasRecording && (
                            <b>
                              <Play size={12} />
                              Play
                            </b>
                          )}
                        </button>
                      </li>
                    );
                  })}
                </ol>
              ) : (
                <p className="live-report-empty-copy">No timestamped events match this filter.</p>
              )}
            </article>
          )}

          {activeTab === 'qa' && (
            <div className="live-report-content live-report-qa">
              {report.questions.length ? (
                <>
                  <header className="live-report-qa-intro">
                    <div>
                      <span className="eyebrow">Answer review</span>
                      <h2>
                        {report.questions.length}{' '}
                        {report.questions.length === 1 ? 'question' : 'questions'}
                      </h2>
                      <p>Open one at a time. Read your answer first, then the notes underneath.</p>
                    </div>
                    <QaAverages questions={report.questions} />
                  </header>
                  {report.questions.map((question, index) => {
                    const isOpen = openQuestion === question.id;
                    const canSeek = hasRecording && typeof question.timestampSeconds === 'number';
                    return (
                      <article
                        className={`live-report-card live-report-question-accordion${isOpen ? ' is-open' : ''}`}
                        key={question.id || index}
                      >
                        <button
                          type="button"
                          className="live-report-accordion-header"
                          aria-expanded={isOpen}
                          onClick={() => setOpenQuestion(isOpen ? null : question.id)}
                        >
                          <span className="live-report-qa-index">{String(index + 1).padStart(2, '0')}</span>
                          <div className="live-report-accordion-title">
                            <span className="eyebrow">{question.category || 'Question'}</span>
                            <strong>{question.question || 'Question text unavailable'}</strong>
                            {!isOpen && (
                              <p className="live-report-qa-preview">
                                {answerPreview(question.candidateAnswer)}
                              </p>
                            )}
                          </div>
                          <QaScoreCluster question={question} />
                          <ChevronDown
                            size={18}
                            className={`live-report-accordion-chevron${isOpen ? ' is-open' : ''}`}
                          />
                        </button>
                        {isOpen && (
                          <div className="live-report-qa-body">
                            <section className="live-report-qa-answer">
                              <div className="live-report-qa-answer-head">
                                <h3>Your answer</h3>
                                {canSeek && (
                                  <button
                                    type="button"
                                    className="live-report-qa-seek"
                                    onClick={() => seekTo(question.timestampSeconds!)}
                                  >
                                    <Play size={12} />
                                    {formatSeconds(question.timestampSeconds!)}
                                  </button>
                                )}
                              </div>
                              <p>{question.candidateAnswer || 'No answer was captured.'}</p>
                              {question.starBreakdown && (
                                <div className="live-report-star-breakdown" aria-label="STAR answer elements">
                                  {(['situation', 'task', 'action', 'result'] as const).map((part) => {
                                    const covered = Boolean(question.starBreakdown?.[part]);
                                    return (
                                      <span className={covered ? 'present' : 'missing'} key={part}>
                                        {covered ? <CheckCircle2 size={14} /> : <Circle size={14} />}
                                        {part}
                                      </span>
                                    );
                                  })}
                                </div>
                              )}
                            </section>
                            <section className="live-report-qa-notes">
                              {question.feedbackEvidence && (
                                <blockquote>
                                  <span>From your answer</span>
                                  {question.feedbackEvidence}
                                </blockquote>
                              )}
                              {question.feedbackStrength && (
                                <FeedbackItem
                                  label="What worked"
                                  value={question.feedbackStrength}
                                  tone="strength"
                                />
                              )}
                              {question.feedbackImprovement && (
                                <FeedbackItem
                                  label="Sharpen next time"
                                  value={question.feedbackImprovement}
                                  tone="focus"
                                />
                              )}
                              {question.feedbackNextStep && (
                                <FeedbackItem
                                  label="Try this"
                                  value={question.feedbackNextStep}
                                  tone="practice"
                                />
                              )}
                              {!question.feedbackStrength &&
                                !question.feedbackImprovement &&
                                !question.feedbackNextStep && (
                                  <p className="live-report-qa-fallback">
                                    {question.feedback || 'No detailed feedback was returned.'}
                                  </p>
                                )}
                              {question.bodyLanguageObservation && (
                                <p className="live-report-body-observation">
                                  <Eye size={14} />
                                  <span>
                                    <strong>On camera</strong>
                                    {question.bodyLanguageObservation}
                                  </span>
                                </p>
                              )}
                            </section>
                          </div>
                        )}
                      </article>
                    );
                  })}
                </>
              ) : (
                <article className="live-report-card">
                  <p className="live-report-empty-copy">No question-level analysis is available.</p>
                </article>
              )}
            </div>
          )}

          {activeTab === 'transcript' && (
            <article className="live-report-card live-report-transcript">
              <div className="live-report-section-head">
                <span className="live-report-section-icon">
                  <MessageSquareText size={18} />
                </span>
                <div>
                  <span className="eyebrow">Interview transcript</span>
                  <h2>{transcript.length} captured turns</h2>
                  <p>
                    {hasRecording
                      ? 'Click a timestamp to jump to that moment in the recording.'
                      : 'The spoken exchange from this practice session.'}
                  </p>
                </div>
              </div>
              {transcript.length ? (
                <ol>
                  {transcript.map((turn, index) => {
                    const speaker =
                      turn.speaker === 'interviewer'
                        ? 'interviewer'
                        : turn.speaker === 'candidate'
                          ? 'candidate'
                          : 'unknown';
                    return (
                      <li
                        key={`${turn.startSeconds}-${index}`}
                        className={`live-report-transcript-turn is-${speaker}`}
                      >
                        {hasRecording ? (
                          <button
                            type="button"
                            className="live-report-transcript-seek"
                            onClick={() => seekTo(turn.startSeconds)}
                          >
                            {formatSeconds(turn.startSeconds)}
                          </button>
                        ) : (
                          <time>{formatSeconds(turn.startSeconds)}</time>
                        )}
                        <div>
                          <span>
                            {speaker === 'interviewer'
                              ? 'Interviewer'
                              : speaker === 'candidate'
                                ? 'You'
                                : 'Transcript'}
                          </span>
                          <p>{turn.text}</p>
                        </div>
                      </li>
                    );
                  })}
                </ol>
              ) : (
                <p className="live-report-empty-copy">No transcript turns were captured.</p>
              )}
            </article>
          )}
        </div>
      </div>
    </section>
  );
}

function FeedbackItem({
  label,
  value,
  tone = 'neutral',
}: {
  label: string;
  value: string;
  tone?: 'strength' | 'focus' | 'practice' | 'neutral';
}) {
  const Icon = tone === 'strength' ? CheckCircle2 : tone === 'practice' ? Lightbulb : Sparkles;
  return (
    <div className={`live-report-feedback-item is-${tone}`}>
      <span className="live-report-feedback-icon" aria-hidden="true">
        <Icon size={15} />
      </span>
      <div>
        <strong>{label}</strong>
        <p>{value}</p>
      </div>
    </div>
  );
}

function QaScoreCluster({ question }: { question: PostInterviewQuestion }) {
  const scores: Array<[string, string, number | null]> = [
    ['Talk', 'Communication', question.communicationScore],
    ['Content', 'Content', question.contentScore],
    ['Fit', 'Relevance', question.relevanceScore],
  ];
  return (
    <div className="live-report-qa-scores" aria-label="Question scores">
      {scores.map(([label, fullLabel, score]) => (
        <span className={`live-report-qa-score is-${tenPointTone(score)}`} key={label} title={fullLabel}>
          <small>{label}</small>
          <b>{formatQuestionScore(score)}</b>
          <i style={{ ['--fill' as string]: `${scoreFill(score)}%` }} />
        </span>
      ))}
    </div>
  );
}

function QaAverages({ questions }: { questions: PostInterviewQuestion[] }) {
  const averages: Array<[string, number | null]> = [
    ['Communication', meanScore(questions.map((question) => question.communicationScore))],
    ['Content', meanScore(questions.map((question) => question.contentScore))],
    ['Relevance', meanScore(questions.map((question) => question.relevanceScore))],
  ];
  return (
    <div className="live-report-qa-averages" aria-label="Average scores">
      {averages.map(([label, score]) => (
        <span key={label}>
          <small>{label}</small>
          <b>{formatQuestionScore(score)}</b>
        </span>
      ))}
    </div>
  );
}

function meanScore(scores: Array<number | null>): number | null {
  const values = scores.filter((score): score is number => typeof score === 'number' && Number.isFinite(score));
  if (!values.length) return null;
  return values.reduce((total, score) => total + score, 0) / values.length;
}

function scoreFill(score: number | null): number {
  if (typeof score !== 'number' || !Number.isFinite(score)) return 0;
  return Math.max(0, Math.min(100, score * 10));
}

function answerPreview(text: string): string {
  const clean = text.replace(/\s+/g, ' ').trim();
  if (!clean) return 'No answer was captured for this question.';
  return clean.length > 148 ? `${clean.slice(0, 145).trimEnd()}…` : clean;
}

function formatQuestionScore(score: number | null): string {
  return typeof score === 'number' && Number.isFinite(score) ? score.toFixed(1) : '—';
}
