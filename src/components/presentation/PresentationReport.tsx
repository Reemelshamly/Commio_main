import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  ArrowRight,
  Check,
  Copy,
  Edit3,
  Lightbulb,
  Play,
  RefreshCw,
  Sparkles,
  TrendingUp,
} from "lucide-react";
import {
  cleanMojibake,
  type PresentationAnalysisReport,
} from "../../services/presentationAnalysisService";
import { BodyLanguageReportView } from "./BodyLanguageReportView";
import { KeyMomentsView } from "./KeyMomentsView";

export interface PresentationReportProps {
  report: PresentationAnalysisReport;
  videoFile?: File | null;
  slidesPdfFile?: File | null;
  presentationType?: string;
  topic?: string;
  onAnalyzeAnother: () => void;
  onEditContext?: () => void;
}

type TabKey = "overview" | "key-moments" | "body-language" | "coaching";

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
    if (typeof fieldValue === "string" && fieldValue.trim()) return fieldValue;
  }
  return "";
}

function parseTimestamp(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value !== "string") return null;
  const match = value.trim().match(/^(?:(\d+):)?(\d{1,2})(?:\.(\d+))?$/);
  if (!match) return null;
  return Number(match[1] || 0) * 60 + Number(match[2]) + Number(`0.${match[3] || 0}`);
}

function getEvidenceSeconds(item: unknown): number | null {
  if (!isRecord(item)) return null;
  for (const field of ["start_time_s", "start", "time_s", "timestamp", "time"]) {
    const value = parseTimestamp(item[field]);
    if (value !== null) return value;
  }
  return null;
}

function getFieldText(value: unknown, fields: string[]): string {
  if (!isRecord(value)) return "";
  for (const field of fields) {
    if (typeof value[field] === "string" && value[field].trim()) return value[field] as string;
  }
  return "";
}

function formatTime(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  return `${String(Math.floor(safe / 60)).padStart(2, "0")}:${String(safe % 60).padStart(2, "0")}`;
}

function getShortSentence(text: string, maxLength = 140): string {
  const normalized = text.replace(/\s+/g, " ").trim();
  const sentence = normalized.split(/(?<=[.!?])\s+/)[0] || normalized;
  if (sentence.length <= maxLength) return sentence;
  const excerpt = sentence.slice(0, maxLength - 1);
  const lastSpace = excerpt.lastIndexOf(" ");
  return `${excerpt.slice(0, lastSpace > maxLength / 2 ? lastSpace : excerpt.length).trimEnd()}…`;
}

export const PresentationReport: React.FC<PresentationReportProps> = ({
  report: rawReport,
  videoFile,
  presentationType = "General speech",
  topic,
  onAnalyzeAnother,
  onEditContext,
}) => {
  const report = useMemo(() => cleanMojibake(rawReport), [rawReport]);
  const [activeTab, setActiveTab] = useState<TabKey>("overview");
  const [copiedSummary, setCopiedSummary] = useState(false);
  const [videoDuration, setVideoDuration] = useState(0);
  const [videoCurrentTime, setVideoCurrentTime] = useState(0);
  const [selectedMomentIndex, setSelectedMomentIndex] = useState<number | null>(null);
  const videoRef = useRef<HTMLVideoElement>(null);

  const isBodyLanguage = report.analysis_type === "body_language";
  const moments = report.activity_timeline || [];
  const strengths = (report.strengths || []).map((item) => ({
    title: getText(item, ["title", "text", "name"]) || "Key strength",
    detail: getText(item, ["description", "recommendation", "rationale"]),
    seconds: getEvidenceSeconds(item),
  }));
  const areasToImprove = (report.areas_to_improve || []).map((item) => ({
    title: getText(item, ["title", "text", "name"]) || "Area to refine",
    detail: getText(item, ["description", "detail", "recommendation", "rationale", "improvement"]),
    why: getFieldText(item, ["why_it_matters", "why", "rationale", "impact"]),
    action: getFieldText(item, ["action", "what_to_practice", "practice"]),
    exercise: getFieldText(item, ["exercise", "suggested_exercise"]),
    seconds: getEvidenceSeconds(item),
  }));
  const recommendations = (report.recommendations || []).map((item) => ({
    title: typeof item === "string" ? item : getText(item, ["title", "area", "recommendation", "description", "text", "improvement", "rationale"]),
    detail: getFieldText(item, ["description", "what_to_change", "change"]),
    why: getFieldText(item, ["why_it_matters", "why", "rationale", "impact"]),
    action: getFieldText(item, ["action", "what_to_practice", "practice"]),
    exercise: getFieldText(item, ["exercise", "suggested_exercise"]),
    seconds: getEvidenceSeconds(item),
  })).filter((item) => item.title);
  const coachingItems = areasToImprove.map((item, index) => {
    const recommendation = recommendations[index];
    const practiceSteps = [
      item.action || recommendation?.action || recommendation?.title,
      item.exercise || recommendation?.exercise,
    ].filter((step, stepIndex, steps): step is string =>
      Boolean(step) && steps.indexOf(step) === stepIndex
    ).slice(0, 2);
    return {
      ...item,
      why: getShortSentence(
        item.why || item.detail || recommendation?.why || recommendation?.detail
          || "This focus was flagged in your analysis."
      ),
      practice: practiceSteps.length > 0
        ? practiceSteps
        : ["Choose one small adjustment related to this focus and try it in your next rehearsal."],
    };
  });
  const additionalPriorityIssues = (report.body_language?.priority_issues || [])
    .map((issue) => getText(issue, ["description", "text", "summary", "title", "code"]))
    .filter((text) =>
      text
      && ![...coachingItems, ...recommendations]
        .some((item) => item.title.toLowerCase() === text.toLowerCase())
    );
  coachingItems.push(
    ...additionalPriorityIssues.map((title) => ({
      title,
      detail: "",
      why: "This behavior was flagged as a priority in your body-language analysis.",
      action: "",
      practice: ["Choose one adjustment related to this focus and apply it in your next rehearsal."],
      exercise: "",
      seconds: null,
    })),
  );
  const coachingFocusAreas = coachingItems.slice(0, 2);
  const focusItem = coachingFocusAreas[0];
  const overviewHighlights = [...areasToImprove, ...strengths]
    .filter((item) => item.title !== focusItem?.title)
    .slice(0, 2);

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

  const seekTo = (seconds: number, selectedIndex: number | null = null) => {
    setActiveTab("key-moments");
    setSelectedMomentIndex(selectedIndex);
    const video = videoRef.current;
    if (!video || !Number.isFinite(seconds)) return;
    video.currentTime = Math.max(0, seconds);
    void video.play().catch(() => {});
  };

  const handleVideoTimeUpdate = (time: number) => {
    setVideoCurrentTime(time);
    const matching = moments
      .map((moment, index) => ({ moment, index }))
      .filter(({ moment }) => time >= moment.start_time_s && time <= moment.end_time_s)
      .sort((a, b) => Math.abs(time - a.moment.start_time_s) - Math.abs(time - b.moment.start_time_s))[0];
    setSelectedMomentIndex(matching?.index ?? null);
  };

  const handleTimelineScrub = (seconds: number) => {
    const video = videoRef.current;
    if (!video || !Number.isFinite(seconds)) return;
    video.currentTime = Math.max(0, Math.min(seconds, videoDuration || seconds));
    handleVideoTimeUpdate(video.currentTime);
  };

  const handleCopySummary = async () => {
    const score = report.score !== null ? `${report.score}/100` : "Not scored";
    try {
      await navigator.clipboard.writeText(
        `Commio Presentation Analysis Report\nType: ${report.analysis_type}\nOverall Score: ${score}\nSummary: ${report.summary}`
      );
      setCopiedSummary(true);
      setTimeout(() => setCopiedSummary(false), 2200);
    } catch {
      setCopiedSummary(false);
    }
  };

  const openTab = (tab: TabKey) => setActiveTab(tab);

  return (
    <section className="presentation-report-container" aria-label="Presentation Analysis Report">
      <header className="presentation-report-hero-header">
        <div className="presentation-report-hero-copy">
          <div className="presentation-eyebrow-row">
            <span className="presentation-eyebrow">
              <Sparkles size={13} />
              COMMIO · PRESENTATION COACH RESULTS
            </span>
            <span className="presentation-status-tag">Analysis complete</span>
          </div>
          <h2>{topic || (isBodyLanguage ? "Body Language & Delivery Report" : "Content Structure & Slide Report")}</h2>
          <div className="presentation-context-tags">
            <span className="presentation-tag tag-primary">
              <Activity size={13} />
              {isBodyLanguage ? "Body language analysis" : report.analysis_type === "both" ? "Full presentation analysis" : "Content & slides analysis"}
            </span>
            <span className="presentation-tag tag-neutral">{presentationType}</span>
          </div>
        </div>
        <div className="presentation-report-hero-actions">
          <button type="button" className="presentation-btn-secondary" onClick={handleCopySummary}>
            {copiedSummary ? <Check size={15} /> : <Copy size={15} />}
            <span>{copiedSummary ? "Copied" : "Copy Summary"}</span>
          </button>
          {onEditContext && (
            <button type="button" className="presentation-btn-secondary" onClick={onEditContext}>
              <Edit3 size={15} />
              <span>Edit Inputs</span>
            </button>
          )}
          <button type="button" className="presentation-btn-primary" onClick={onAnalyzeAnother}>
            <RefreshCw size={15} />
            <span>New Analysis</span>
          </button>
        </div>
      </header>

      <nav className="presentation-tabs-nav" role="tablist" aria-label="Report sections">
        {(["overview", "key-moments", "body-language", "coaching"] as const).map((key) => {
          const icon = key === "overview" ? <TrendingUp size={16} />
            : key === "key-moments" ? <Play size={16} />
            : key === "body-language" ? <Activity size={16} />
            : <Lightbulb size={16} />;
          const label = key === "key-moments" ? "Key Moments"
            : key === "body-language" ? "Body Language"
            : key === "coaching" ? "Coaching Plan"
            : "Overview";
          return (
            <button
              type="button"
              role="tab"
              key={key}
              id={`presentation-tab-${key}`}
              aria-controls={`presentation-panel-${key}`}
              aria-selected={activeTab === key}
              className={`presentation-tab-nav-btn ${activeTab === key ? "is-active" : ""}`}
              onClick={() => openTab(key)}
            >
              {icon}
              <span>{label}</span>
            </button>
          );
        })}
      </nav>

      <div className="presentation-tab-content-wrapper">
        {activeTab === "overview" && (
          <div className="presentation-tab-panel" id="presentation-panel-overview" role="tabpanel" aria-labelledby="presentation-tab-overview">
            <section className="presentation-overview-hero">
              <div className="presentation-overview-score">
                <span>Overall score</span>
                <strong>{report.score !== null ? `${report.score}/100` : "Not scored"}</strong>
                {report.score_status && <small>{report.score_status}</small>}
              </div>
              <div className="presentation-overview-summary-copy">
                <span>Presentation summary</span>
                <p>{report.summary || "No overall summary was returned for this analysis."}</p>
              </div>
            </section>
            <section className="presentation-overview-highlights">
              <h3>Key findings</h3>
              {overviewHighlights.length > 0 ? (
                <ul>
                  {overviewHighlights.map((item, index) => (
                    <li key={`${item.title}-${index}`}>
                      <span className={areasToImprove.some((area) => area.title === item.title) ? "is-improvement" : "is-strength"} />
                      <strong>{item.title}</strong>
                      {item.seconds !== null && (
                        <button type="button" onClick={() => seekTo(item.seconds!)}>
                          {formatTime(item.seconds)}
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              ) : (
                <p>No specific findings were returned.</p>
              )}
            </section>
            {focusItem && (
              <section className="presentation-overview-focus">
                <div>
                  <span>Focus next</span>
                  <h3>{focusItem.title}</h3>
                  {focusItem.action && <p>{focusItem.action}</p>}
                </div>
                <button type="button" onClick={() => openTab("coaching")}>
                  Open Coaching Plan <ArrowRight size={15} />
                </button>
              </section>
            )}
            {report.content_slides && (
              <details className="presentation-content-overview">
                <summary>
                  Content analysis
                  <span>
                    {report.content_slides.topic_coverage.length} topics · {report.content_slides.criteria.length} criteria
                  </span>
                </summary>
                {report.content_slides.topic_coverage.length > 0 && (
                  <div>
                    <h4>Topic coverage</h4>
                    <ul>
                      {report.content_slides.topic_coverage.map((topicResult) => (
                        <li key={topicResult.topic_id}>
                          <strong>{topicResult.name}</strong>
                          <span>{topicResult.status}</span>
                          <p>{topicResult.rationale}</p>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {report.content_slides.criteria.length > 0 && (
                  <div>
                    <h4>Evaluation criteria</h4>
                    <ul>
                      {report.content_slides.criteria.map((criterion) => (
                        <li key={criterion.criterion_id}>
                          <strong>{criterion.name}</strong>
                          <span>{criterion.score_1_to_5 === null ? "Not assessed" : `${criterion.score_1_to_5}/5`}</span>
                          <p>{criterion.rationale}</p>
                          {criterion.evidence.map((evidence, index) => (
                            <button type="button" key={`${evidence.segment_id}-${index}`} onClick={() => seekTo(evidence.start)}>
                              Review evidence at {formatTime(evidence.start)}
                            </button>
                          ))}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </details>
            )}
            <nav className="presentation-overview-links" aria-label="Explore report">
              <span>Explore report</span>
              <button type="button" onClick={() => openTab("key-moments")}>Review key moments <ArrowRight size={15} /></button>
              <button type="button" onClick={() => openTab("body-language")}>View body language <ArrowRight size={15} /></button>
              <button type="button" onClick={() => openTab("coaching")}>Open coaching plan <ArrowRight size={15} /></button>
            </nav>
          </div>
        )}

        <div
          id="presentation-panel-key-moments"
          role="tabpanel"
          aria-labelledby="presentation-tab-key-moments"
          hidden={activeTab !== "key-moments"}
        >
          <KeyMomentsView
            report={report}
            videoFile={videoFile}
            videoRef={videoRef}
            duration={videoDuration}
            currentTime={videoCurrentTime}
            selectedIndex={selectedMomentIndex}
            onTimeUpdate={handleVideoTimeUpdate}
            onScrub={handleTimelineScrub}
            onDurationChange={setVideoDuration}
            onSeek={seekTo}
          />
        </div>

        {activeTab === "body-language" && (
          <div id="presentation-panel-body-language" role="tabpanel" aria-labelledby="presentation-tab-body-language">
            {report.body_language ? (
              <BodyLanguageReportView
                bodyLanguage={report.body_language}
                videoFile={videoFile}
              />
            ) : (
              <section className="presentation-body-unavailable">
                <Activity size={20} />
                <div>
                  <h3>Body language was not included</h3>
                  <p>This analysis did not return body-language measurements.</p>
                </div>
              </section>
            )}
          </div>
        )}

        {activeTab === "coaching" && (
          <div className="presentation-tab-panel" id="presentation-panel-coaching" role="tabpanel" aria-labelledby="presentation-tab-coaching">
            <div className="presentation-tab-panel-intro">
              <div>
                <h3>Coaching Plan</h3>
                <p>
                  {coachingFocusAreas.length > 1
                    ? "Start with the primary focus, then work on one supporting area."
                    : "Start with your primary focus and use the practice steps in your next rehearsal."}
                </p>
              </div>
            </div>
            {coachingFocusAreas.length > 0 ? (
              <ol className="presentation-coaching-list" aria-label="Top coaching focus areas">
                {coachingFocusAreas.map((item, index) => (
                  <li
                    className={`presentation-coaching-item ${index === 0 ? "is-primary" : ""}`}
                    key={`${item.title}-${index}`}
                  >
                    <div className="presentation-coaching-item-topline">
                      <span className="presentation-coaching-step-number" aria-hidden="true">
                        {String(index + 1).padStart(2, "0")}
                      </span>
                      <span className={`presentation-coaching-priority ${index === 0 ? "is-first" : ""}`}>
                        {index === 0 ? "Primary focus" : "Supporting focus"}
                      </span>
                    </div>
                    <section className="presentation-coaching-question">
                      <span>What to improve</span>
                      <h4>{item.title}</h4>
                    </section>
                    <section className="presentation-coaching-why">
                      <span>Why it matters</span>
                      <p>{item.why}</p>
                    </section>
                    <section className="presentation-coaching-action">
                      <span>What to practice</span>
                      <ol className="presentation-coaching-practice-list">
                        {item.practice.map((step, stepIndex) => (
                          <li key={`${step}-${stepIndex}`}>{step}</li>
                        ))}
                      </ol>
                    </section>
                    {item.seconds !== null && (
                      <button
                        type="button"
                        className="presentation-coaching-evidence"
                        onClick={() => seekTo(item.seconds!)}
                      >
                        Watch example at {formatTime(item.seconds)} <ArrowRight size={14} />
                      </button>
                    )}
                  </li>
                ))}
              </ol>
            ) : (
              <section className="presentation-coaching-empty">
                <Lightbulb size={20} aria-hidden="true" />
                <div>
                  <h4>No practice steps yet</h4>
                  <p>No specific coaching recommendations were returned for this analysis.</p>
                </div>
              </section>
            )}
          </div>
        )}
      </div>

      <footer className="presentation-report-footer-banner">
        <div>
          <h4>Ready to reassess your progress?</h4>
          <p>Practice these focus areas, record a new take, and run another analysis to review the change.</p>
        </div>
        <button type="button" className="presentation-btn-primary" onClick={onAnalyzeAnother}>
          <span>Set Up Reassessment</span>
          <ArrowRight size={16} />
        </button>
      </footer>
    </section>
  );
};
