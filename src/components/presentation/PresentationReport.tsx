import React, { useEffect, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Award,
  Check,
  CheckCircle2,
  Clock3,
  Copy,
  Edit3,
  Layers,
  Lightbulb,
  Minimize2,
  Presentation,
  RefreshCw,
  Sparkles,
  TrendingUp,
  Video,
} from "lucide-react";
import {
  cleanMojibake,
  type PresentationAnalysisReport,
} from "../../services/presentationAnalysisService";
import { BodyLanguageReportView } from "./BodyLanguageReportView";
import { ContentReportView } from "./ContentReportView";

export interface PresentationReportProps {
  report: PresentationAnalysisReport;
  videoFile?: File | null;
  slidesPdfFile?: File | null;
  presentationType?: string;
  topic?: string;
  onAnalyzeAnother: () => void;
  onEditContext?: () => void;
}

type TabKey = "overview" | "deep-dive" | "timeline" | "coaching";

function formatPlayerTime(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function getText(
  value: unknown,
  fields: string[] = ["text", "title", "name", "description", "recommendation", "rationale", "improvement"]
): string {
  if (typeof value === "string") return value;
  if (!isRecord(value)) return "";
  for (const field of fields) {
    const fieldValue = value[field];
    if (typeof fieldValue === "string" && fieldValue.trim()) {
      return fieldValue;
    }
  }
  return "";
}

function getScoreTier(score: number | null): {
  tier: string;
  description: string;
  colorClass: string;
} {
  if (score === null) {
    return {
      tier: "Not scored",
      description: "Insufficient evidence to generate an overall numerical score.",
      colorClass: "tier-neutral",
    };
  }
  if (score >= 85) {
    return {
      tier: "Outstanding Delivery",
      description: "Strong confidence, polished structure, and compelling audience presence.",
      colorClass: "tier-excellent",
    };
  }
  if (score >= 70) {
    return {
      tier: "Solid Performance",
      description: "Effective communication with specific opportunities for refinement.",
      colorClass: "tier-good",
    };
  }
  if (score >= 50) {
    return {
      tier: "Developing Presenter",
      description: "Foundation is clear; focusing on targeted habits will accelerate impact.",
      colorClass: "tier-moderate",
    };
  }
  return {
    tier: "Needs Focus",
    description: "Key physical and structural adjustments needed for effective engagement.",
    colorClass: "tier-needs-work",
  };
}

export const PresentationReport: React.FC<PresentationReportProps> = ({
  report: rawReport,
  videoFile,
  slidesPdfFile,
  presentationType = "General speech",
  topic,
  onAnalyzeAnother,
  onEditContext,
}) => {
  const report = React.useMemo(() => cleanMojibake(rawReport), [rawReport]);
  const [activeTab, setActiveTab] = useState<TabKey>("overview");
  const [showMediaDock, setShowMediaDock] = useState<boolean>(Boolean(videoFile));
  const [copiedSummary, setCopiedSummary] = useState(false);
  const [videoDuration, setVideoDuration] = useState(0);
  const [videoCurrentTime, setVideoCurrentTime] = useState(0);

  const videoRef = useRef<HTMLVideoElement>(null);
  const pdfFrameRef = useRef<HTMLIFrameElement>(null);

  const isBodyLanguage = report.analysis_type === "body_language";
  const content = report.content_slides;
  const bodyLanguage = report.body_language;
  const overallScore = report.score;
  const scoreTier = getScoreTier(overallScore);

  // Setup video object URL
  useEffect(() => {
    if (!videoFile || !videoRef.current) return;
    const url = URL.createObjectURL(videoFile);
    const video = videoRef.current;
    video.src = url;
    return () => {
      URL.revokeObjectURL(url);
      video.removeAttribute("src");
      video.load();
    };
  }, [videoFile]);

  // Setup pdf object URL
  useEffect(() => {
    if (!slidesPdfFile || !pdfFrameRef.current) return;
    const url = URL.createObjectURL(slidesPdfFile);
    const frame = pdfFrameRef.current;
    frame.src = url;
    return () => {
      URL.revokeObjectURL(url);
      frame.removeAttribute("src");
    };
  }, [slidesPdfFile]);

  const seekTo = (seconds: number) => {
    if (!videoRef.current || !Number.isFinite(seconds)) return;
    if (!showMediaDock) setShowMediaDock(true);
    videoRef.current.currentTime = Math.max(0, seconds);
    void videoRef.current.play().catch(() => {});
  };

  const handleCopySummary = async () => {
    const textToCopy = `Commio Presentation Analysis Report
Type: ${report.analysis_type === "both" ? "Body Language & Content & Slides" : isBodyLanguage ? "Body Language & Presence" : "Content & Slides"}
Overall Score: ${overallScore !== null ? `${overallScore}/100` : "Not scored"}
Summary: ${report.summary}`;
    try {
      await navigator.clipboard.writeText(textToCopy);
      setCopiedSummary(true);
      setTimeout(() => setCopiedSummary(false), 2200);
    } catch {
      // ignore clipboard error
    }
  };

  const strengthsList = (report.strengths || []).map((item) => ({
    title: getText(item, ["title", "text", "name"]) || "Key Strength",
    detail: getText(item, ["description", "recommendation", "rationale"]),
    timestamp: isRecord(item) && typeof item.timestamp === "string" ? item.timestamp : null,
  }));

  const areasList = (report.areas_to_improve || []).map((item) => ({
    title: getText(item, ["title", "text", "name"]) || "Area to Refine",
    detail: getText(item, ["description", "recommendation", "rationale", "improvement"]),
    timestamp: isRecord(item) && typeof item.timestamp === "string" ? item.timestamp : null,
  }));

  const recommendationsList = (report.recommendations || []).map((item) =>
    typeof item === "string" ? item : getText(item, ["recommendation", "description", "text"])
  ).filter(Boolean);

  const timelineCount = report.activity_timeline?.length || 0;
  const coveredTopicsCount =
    content?.topic_coverage?.filter((t) => t.status?.toLowerCase() === "covered").length || 0;
  const totalTopicsCount = content?.topic_coverage?.length || 0;

  return (
    <section className="presentation-report-container" aria-label="Presentation Analysis Report">
      {/* 1. Header Bar */}
      <header className="presentation-report-hero-header">
        <div className="presentation-report-hero-copy">
          <div className="presentation-eyebrow-row">
            <span className="presentation-eyebrow">
              <Sparkles size={13} />
              COMMIO · PRESENTATION COACH RESULTS
            </span>
            <span className="presentation-status-tag">
              <CheckCircle2 size={13} /> Analysis complete
            </span>
          </div>
          <h2>
            {isBodyLanguage
              ? "Body Language & Delivery Report"
              : "Content Structure & Slide Report"}
          </h2>
          <div className="presentation-context-tags">
            <span className="presentation-tag tag-primary">
              {isBodyLanguage ? <Activity size={13} /> : <Presentation size={13} />}
              {isBodyLanguage ? "Body Language Workflow" : "Content & Slides Workflow"}
            </span>
            <span className="presentation-tag tag-neutral">{presentationType}</span>
            {topic && <span className="presentation-tag tag-neutral">Topic: {topic}</span>}
          </div>
        </div>

        <div className="presentation-report-hero-actions">
          {videoFile && (
            <button
              type="button"
              className={`presentation-btn-secondary ${showMediaDock ? "is-active" : ""}`}
              onClick={() => setShowMediaDock(!showMediaDock)}
              title={showMediaDock ? "Hide synchronized video player" : "Open video player"}
            >
              <Video size={15} />
              <span>{showMediaDock ? "Hide Video Player" : "Show Video Player"}</span>
            </button>
          )}

          <button
            type="button"
            className="presentation-btn-secondary"
            onClick={handleCopySummary}
            title="Copy executive summary"
          >
            {copiedSummary ? <Check size={15} /> : <Copy size={15} />}
            <span>{copiedSummary ? "Copied!" : "Copy Summary"}</span>
          </button>

          {onEditContext && (
            <button
              type="button"
              className="presentation-btn-secondary"
              onClick={onEditContext}
              title="Edit inputs and re-analyze"
            >
              <Edit3 size={15} />
              <span>Edit Inputs</span>
            </button>
          )}

          <button
            type="button"
            className="presentation-btn-primary"
            onClick={onAnalyzeAnother}
          >
            <RefreshCw size={15} />
            <span>New Analysis</span>
          </button>
        </div>
      </header>

      {/* 2. Synchronized Video / Media Dock (Collapsible) */}
      {showMediaDock && videoFile && (
        <section className="presentation-media-dock">
          <div className="presentation-media-dock-header">
            <div className="presentation-media-dock-title">
              <Video size={16} />
              <strong>Synchronized Presentation Player</strong>
              <span className="presentation-time-btn">
                {formatPlayerTime(videoCurrentTime)} / {formatPlayerTime(videoDuration)}
              </span>
              <span className="presentation-media-dock-hint">
                Click any timestamp in findings to jump video.
              </span>
            </div>
            <button
              type="button"
              className="presentation-media-dock-close"
              onClick={() => setShowMediaDock(false)}
              aria-label="Close media player"
            >
              <Minimize2 size={15} />
            </button>
          </div>

          <div className="presentation-media-dock-player-wrap">
            <video
              ref={videoRef}
              controls
              preload="metadata"
              className="presentation-dock-video"
              onLoadedMetadata={(e) => setVideoDuration(e.currentTarget.duration || 0)}
              onTimeUpdate={(e) => setVideoCurrentTime(e.currentTarget.currentTime || 0)}
            >
              Your browser does not support video playback.
            </video>
          </div>
        </section>
      )}

      {/* 3. Executive KPI & Score Hero */}
      <section className="presentation-kpi-hero-banner">
        {/* Score Ring / Badge Box */}
        <div className={`presentation-score-hero-card ${scoreTier.colorClass}`}>
          <span className="presentation-score-hero-label">
            {isBodyLanguage ? "Physical Presence Score" : "Content Quality Score"}
          </span>
          <div className="presentation-score-hero-display">
            <strong className="presentation-score-hero-num">
              {overallScore !== null ? overallScore : "--"}
            </strong>
            <span className="presentation-score-hero-denom">/100</span>
          </div>
          <div className="presentation-score-hero-tier">
            <Award size={14} />
            <span>{scoreTier.tier}</span>
          </div>
          <p className="presentation-score-hero-desc">{scoreTier.description}</p>
        </div>

        {/* Dynamic Metric Tiles */}
        <div className="presentation-kpi-tiles-grid">
          {isBodyLanguage ? (
            <>
              <div className="presentation-kpi-tile">
                <span className="presentation-kpi-tile-label">Measured Categories</span>
                <strong className="presentation-kpi-tile-value">
                  {Object.keys(bodyLanguage?.categories || {}).length} Areas
                </strong>
                <span className="presentation-kpi-tile-sub">Posture, Gestures, Movement, Head</span>
              </div>
              <div className="presentation-kpi-tile">
                <span className="presentation-kpi-tile-label">Delivery Moments</span>
                <strong className="presentation-kpi-tile-value">{timelineCount} Detected</strong>
                <span className="presentation-kpi-tile-sub">
                  {strengthsList.length} strengths · {areasList.length} to refine
                </span>
              </div>
              <div className="presentation-kpi-tile">
                <span className="presentation-kpi-tile-label">Actionable Focus</span>
                <strong className="presentation-kpi-tile-value">
                  {recommendationsList.length || areasList.length} Items
                </strong>
                <span className="presentation-kpi-tile-sub">Targeted coaching takeaways</span>
              </div>
            </>
          ) : (
            <>
              <div className="presentation-kpi-tile">
                <span className="presentation-kpi-tile-label">Slide Topic Coverage</span>
                <strong className="presentation-kpi-tile-value">
                  {content?.topic_coverage_score !== null && content?.topic_coverage_score !== undefined
                    ? `${content.topic_coverage_score}/100`
                    : "Not scored"}
                </strong>
                <span className="presentation-kpi-tile-sub">
                  {coveredTopicsCount} of {totalTopicsCount} topics addressed
                </span>
              </div>
              <div className="presentation-kpi-tile">
                <span className="presentation-kpi-tile-label">Criteria Coverage</span>
                <strong className="presentation-kpi-tile-value">
                  {content?.criteria_coverage_percent ?? 0}%
                </strong>
                <span className="presentation-kpi-tile-sub">
                  {content?.criteria?.length || 0} evaluated standards
                </span>
              </div>
              <div className="presentation-kpi-tile">
                <span className="presentation-kpi-tile-label">Coaching Actions</span>
                <strong className="presentation-kpi-tile-value">
                  {recommendationsList.length || areasList.length} Items
                </strong>
                <span className="presentation-kpi-tile-sub">For slide deck &amp; script flow</span>
              </div>
            </>
          )}
        </div>
      </section>

      {/* 4. Tab Navigation Bar */}
      <nav className="presentation-tabs-nav" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "overview"}
          className={`presentation-tab-nav-btn ${activeTab === "overview" ? "is-active" : ""}`}
          onClick={() => setActiveTab("overview")}
        >
          <TrendingUp size={16} />
          <span>Executive Overview</span>
        </button>

        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "deep-dive"}
          className={`presentation-tab-nav-btn ${activeTab === "deep-dive" ? "is-active" : ""}`}
          onClick={() => setActiveTab("deep-dive")}
        >
          <Layers size={16} />
          <span>
            {isBodyLanguage ? "Delivery Breakdown" : "Topics & Criteria"}
          </span>
        </button>

        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "timeline"}
          className={`presentation-tab-nav-btn ${activeTab === "timeline" ? "is-active" : ""}`}
          onClick={() => setActiveTab("timeline")}
        >
          <Clock3 size={16} />
          <span>
            {isBodyLanguage ? `Moments Timeline (${timelineCount})` : "Spoken Transcript"}
          </span>
        </button>

        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "coaching"}
          className={`presentation-tab-nav-btn ${activeTab === "coaching" ? "is-active" : ""}`}
          onClick={() => setActiveTab("coaching")}
        >
          <Lightbulb size={16} />
          <span>Coaching &amp; Action Plan</span>
        </button>
      </nav>

      {/* 5. Tab Content Panes */}
      <div className="presentation-tab-content-wrapper">
        {/* Render common Overview sections when in overview tab */}
        {activeTab === "overview" && (
          <div className="presentation-tab-panel">
            {/* Executive AI Summary Box */}
            <section className="presentation-card presentation-summary-highlight">
              <div className="presentation-card-title-row">
                <div className="presentation-icon-badge is-primary">
                  <Sparkles size={18} />
                </div>
                <div>
                  <h4>Executive Summary</h4>
                  <p>Synthesized analysis from detected presentation telemetry.</p>
                </div>
              </div>
              <p className="presentation-lead-copy">{report.summary}</p>
            </section>

            {/* Strengths & Improvements Comparison Grid */}
            <div className="presentation-two-col-grid">
              {/* Strengths Card */}
              <section className="presentation-card presentation-strengths-card">
                <div className="presentation-card-title-row">
                  <div className="presentation-icon-badge is-success">
                    <CheckCircle2 size={18} />
                  </div>
                  <div>
                    <h4>Strengths &amp; Highlights ({strengthsList.length})</h4>
                    <p>What worked well during this presentation.</p>
                  </div>
                </div>

                {strengthsList.length > 0 ? (
                  <div className="presentation-findings-flow">
                    {strengthsList.map((item, idx) => (
                      <article className="presentation-finding-item is-strength" key={idx}>
                        <div className="presentation-finding-top">
                          <CheckCircle2 size={14} className="presentation-finding-icon" />
                          <strong>{item.title}</strong>
                        </div>
                        {item.detail && item.detail !== item.title && (
                          <p className="presentation-finding-detail">{item.detail}</p>
                        )}
                        {item.timestamp && (
                          <span className="presentation-timestamp-tag">{item.timestamp}</span>
                        )}
                      </article>
                    ))}
                  </div>
                ) : (
                  <p className="presentation-empty-note">
                    No specific strengths were returned for this recording.
                  </p>
                )}
              </section>

              {/* Areas to Improve Card */}
              <section className="presentation-card presentation-improvements-card">
                <div className="presentation-card-title-row">
                  <div className="presentation-icon-badge is-warning">
                    <AlertTriangle size={18} />
                  </div>
                  <div>
                    <h4>Areas to Refine ({areasList.length})</h4>
                    <p>High-impact opportunities to elevate your talk.</p>
                  </div>
                </div>

                {areasList.length > 0 ? (
                  <div className="presentation-findings-flow">
                    {areasList.map((item, idx) => (
                      <article className="presentation-finding-item is-improvement" key={idx}>
                        <div className="presentation-finding-top">
                          <AlertTriangle size={14} className="presentation-finding-icon" />
                          <strong>{item.title}</strong>
                        </div>
                        {item.detail && item.detail !== item.title && (
                          <p className="presentation-finding-detail">{item.detail}</p>
                        )}
                        {item.timestamp && (
                          <span className="presentation-timestamp-tag">{item.timestamp}</span>
                        )}
                      </article>
                    ))}
                  </div>
                ) : (
                  <p className="presentation-empty-note">
                    No specific improvement areas were returned. Great job!
                  </p>
                )}
              </section>
            </div>
          </div>
        )}

        {/* View-specific Content (Body Language or Content & Slides) */}
        {isBodyLanguage && bodyLanguage ? (
          <BodyLanguageReportView
            report={report as any}
            activeTab={activeTab}
            onSeek={seekTo}
          />
        ) : content ? (
          <ContentReportView
            content={content}
            summary={report.summary}
            activeTab={activeTab}
            onSeek={seekTo}
          />
        ) : null}

        {/* Render Recommendations list in Coaching Tab */}
        {activeTab === "coaching" && recommendationsList.length > 0 && (
          <section className="presentation-card presentation-recommendations-card">
            <div className="presentation-card-title-row">
              <div className="presentation-icon-badge is-primary">
                <Lightbulb size={18} />
              </div>
              <div>
                <h4>Actionable Next Steps for Practice</h4>
                <p>Concrete steps to incorporate into your next rehearsal.</p>
              </div>
            </div>
            <ul className="presentation-checklist">
              {recommendationsList.map((rec, idx) => (
                <li key={idx}>
                  <span className="presentation-check-icon">
                    <Check size={14} />
                  </span>
                  <span>{rec}</span>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>

      {/* 6. Action Bottom Bar */}
      <footer className="presentation-report-footer-banner">
        <div>
          <h4>Ready to put this feedback into practice?</h4>
          <p>Rehearse with targeted adjustments and compare your growth.</p>
        </div>
        <button
          type="button"
          className="presentation-btn-primary"
          onClick={onAnalyzeAnother}
        >
          <span>Analyze Another Presentation</span>
          <ArrowRight size={16} />
        </button>
      </footer>
    </section>
  );
};
