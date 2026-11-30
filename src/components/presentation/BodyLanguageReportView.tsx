import React, { useState } from "react";
import {
  Activity,
  AlertTriangle,
  Award,
  CheckCircle2,
  ChevronDown,
  Compass,
  FileQuestion,
  Info,
  Play,
  RotateCcw,
  Sparkles,
  TrendingUp,
  UserCheck,
} from "lucide-react";
import type {
  BodyLanguageAnalysisReport,
  PresentationBodyCategory,
} from "../../services/presentationAnalysisService";

interface BodyLanguageReportViewProps {
  report: BodyLanguageAnalysisReport;
  activeTab: "overview" | "deep-dive" | "timeline" | "coaching";
  onSeek?: (seconds: number) => void;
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

function formatTime(seconds: number | null | undefined): string {
  if (typeof seconds !== "number" || !Number.isFinite(seconds)) return "--:--";
  const minutes = Math.floor(seconds / 60);
  const remainingSeconds = Math.floor(seconds % 60);
  return `${String(minutes).padStart(2, "0")}:${String(remainingSeconds).padStart(2, "0")}`;
}

function formatLabel(value: string): string {
  return value
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function getCategoryIcon(key: string) {
  switch (key.toLowerCase()) {
    case "posture":
      return <UserCheck size={20} />;
    case "gestures":
      return <Sparkles size={20} />;
    case "body_movement":
      return <Compass size={20} />;
    case "head_movement":
      return <Activity size={20} />;
    default:
      return <TrendingUp size={20} />;
  }
}

function getCategoryDescription(key: string): string {
  switch (key.toLowerCase()) {
    case "posture":
      return "Spine alignment, shoulder levelness, and upright stability.";
    case "gestures":
      return "Hand movement expressiveness, purposeful gesturing, and rest positioning.";
    case "body_movement":
      return "Stage presence, spatial steadiness, and purposeful weight distribution.";
    case "head_movement":
      return "Natural head tilt, engagement rhythm, and directional focus.";
    default:
      return "Physical delivery and presence metrics.";
  }
}

function getScalarMetrics(metrics: Record<string, unknown>) {
  return Object.entries(metrics).filter(
    ([, value]) =>
      typeof value === "string" ||
      typeof value === "number" ||
      typeof value === "boolean"
  );
}

function CategoryCard({
  categoryKey,
  category,
}: {
  categoryKey: string;
  category: PresentationBodyCategory;
}) {
  const [showNotes, setShowNotes] = useState(false);
  const observations = [
    ...category.observations,
    ...(Array.isArray(category.metrics.findings) ? category.metrics.findings : []),
  ];
  const metrics = getScalarMetrics(category.metrics);

  return (
    <article className="presentation-card presentation-category-card">
      <div className="presentation-category-header">
        <div className="presentation-category-icon-wrap">
          {getCategoryIcon(categoryKey)}
        </div>
        <div className="presentation-category-heading-copy">
          <div className="presentation-category-title-row">
            <h4>{category.name}</h4>
          </div>
          <p className="presentation-category-sub">{getCategoryDescription(categoryKey)}</p>
        </div>
      </div>

      {metrics.length > 0 && (
        <div className="presentation-metrics-grid">
          {metrics.map(([key, value]) => {
            const isPercent =
              typeof value === "number" &&
              (key.toLowerCase().includes("pct") ||
                key.toLowerCase().includes("percent") ||
                key.toLowerCase().includes("ratio"));
            const numericVal = typeof value === "number" ? value : null;

            return (
              <div className="presentation-metric-tile" key={key}>
                <span className="presentation-metric-tile-label">{formatLabel(key)}</span>
                <div className="presentation-metric-tile-val-row">
                  <strong className="presentation-metric-tile-value">
                    {isPercent && numericVal !== null
                      ? `${numericVal.toFixed(1)}%`
                      : String(value)}
                  </strong>
                  {isPercent && numericVal !== null && (
                    <div className="presentation-metric-mini-bar">
                      <div
                        className="presentation-metric-mini-fill"
                        style={{ width: `${Math.max(0, Math.min(100, numericVal))}%` }}
                      />
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <div className="presentation-observations-wrap">
        <h5 className="presentation-subheading">Key Observations</h5>
        {observations.length > 0 ? (
          <ul className="presentation-bullet-list">
            {observations.map((item, idx) => {
              const text = getText(item, ["description", "text", "summary", "title"]);
              return text ? (
                <li key={`${text}-${idx}`}>
                  <span className="presentation-bullet-dot" />
                  <span>{text}</span>
                </li>
              ) : null;
            })}
          </ul>
        ) : (
          <p className="presentation-empty-note">
            No specific observations were flagged for this area.
          </p>
        )}
      </div>

      {category.limitations.length > 0 && (
        <div className="presentation-category-notes-section">
          <button
            type="button"
            className="presentation-notes-toggle"
            onClick={() => setShowNotes(!showNotes)}
            aria-expanded={showNotes}
          >
            <span>Analysis Notes &amp; Limitations ({category.limitations.length})</span>
            <ChevronDown size={14} className={showNotes ? "is-flipped" : ""} />
          </button>
          {showNotes && (
            <ul className="presentation-notes-list">
              {category.limitations.map((lim, idx) => (
                <li key={`${lim}-${idx}`}>{String(lim)}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </article>
  );
}

export const BodyLanguageReportView: React.FC<BodyLanguageReportViewProps> = ({
  report,
  activeTab,
  onSeek,
}) => {
  const bodyLanguage = report.body_language;
  const categories = Object.entries(bodyLanguage?.categories || {});
  const timeline = report.activity_timeline || [];
  const [timelineFilter, setTimelineFilter] = useState<"all" | "strength" | "improvement">("all");

  const filteredTimeline = timeline.filter((item) => {
    if (timelineFilter === "all") return true;
    return item.kind === timelineFilter;
  });

  const strengthsCount = timeline.filter((t) => t.kind === "strength").length;
  const improvementsCount = timeline.filter((t) => t.kind === "improvement").length;

  if (activeTab === "deep-dive") {
    return (
      <div className="presentation-tab-panel">
        <div className="presentation-tab-panel-intro">
          <div>
            <h3>Delivery &amp; Physical Presence Breakdown</h3>
            <p>
              Detailed evaluation across posture, gestures, body movement, and head engagement
              calculated from detected keypoints.
            </p>
          </div>
        </div>

        <div className="presentation-categories-grid">
          {categories.map(([key, category]) => (
            <CategoryCard key={key} categoryKey={key} category={category} />
          ))}
        </div>
      </div>
    );
  }

  if (activeTab === "timeline") {
    return (
      <div className="presentation-tab-panel">
        <div className="presentation-tab-panel-intro">
          <div>
            <h3>Delivery Moments Timeline</h3>
            <p>
              Chronological moments detected during your presentation. Click any timestamp to
              seek and review that exact section.
            </p>
          </div>
          <div className="presentation-filter-group">
            <button
              type="button"
              className={`presentation-filter-pill ${timelineFilter === "all" ? "is-active" : ""}`}
              onClick={() => setTimelineFilter("all")}
            >
              All Moments ({timeline.length})
            </button>
            <button
              type="button"
              className={`presentation-filter-pill is-strength ${timelineFilter === "strength" ? "is-active" : ""}`}
              onClick={() => setTimelineFilter("strength")}
            >
              Strengths ({strengthsCount})
            </button>
            <button
              type="button"
              className={`presentation-filter-pill is-improvement ${timelineFilter === "improvement" ? "is-active" : ""}`}
              onClick={() => setTimelineFilter("improvement")}
            >
              Areas to Improve ({improvementsCount})
            </button>
          </div>
        </div>

        {filteredTimeline.length > 0 ? (
          <div className="presentation-modern-timeline">
            {filteredTimeline.map((item, index) => {
              const isStrength = item.kind === "strength";
              return (
                <article
                  key={`${item.start_time_s}-${index}`}
                  className={`presentation-timeline-card ${isStrength ? "is-strength" : "is-improvement"}`}
                >
                  <div className="presentation-timeline-stamp-col">
                    <button
                      type="button"
                      className="presentation-time-btn"
                      title="Jump to this moment in video"
                      onClick={() => onSeek?.(item.start_time_s)}
                    >
                      <Play size={11} fill="currentColor" />
                      <span>{item.timestamp || `${formatTime(item.start_time_s)}–${formatTime(item.end_time_s)}`}</span>
                    </button>
                    <span className="presentation-timeline-dur">
                      {Math.max(1, Math.round(item.end_time_s - item.start_time_s))}s duration
                    </span>
                  </div>

                  <div className="presentation-timeline-indicator">
                    <div className="presentation-timeline-node" />
                    <div className="presentation-timeline-line" />
                  </div>

                  <div className="presentation-timeline-body">
                    <div className="presentation-timeline-header-row">
                      <span className={`presentation-tag ${isStrength ? "tag-strength" : "tag-improvement"}`}>
                        {isStrength ? (
                          <>
                            <CheckCircle2 size={12} /> Strength
                          </>
                        ) : (
                          <>
                            <AlertTriangle size={12} /> Area to Refine
                          </>
                        )}
                      </span>
                    </div>
                    <p className="presentation-timeline-text">{item.text}</p>
                  </div>
                </article>
              );
            })}
          </div>
        ) : (
          <div className="presentation-empty-state">
            <Info size={28} />
            <p>No timeline moments matched the selected filter.</p>
          </div>
        )}
      </div>
    );
  }

  if (activeTab === "coaching") {
    return (
      <div className="presentation-tab-panel">
        <div className="presentation-tab-panel-intro">
          <div>
            <h3>Coaching Plan &amp; Physical Delivery Guide</h3>
            <p>
              Targeted focus areas to refine your non-verbal communication for your next presentation.
            </p>
          </div>
        </div>

        {bodyLanguage.priority_issues && bodyLanguage.priority_issues.length > 0 && (
          <section className="presentation-card presentation-priority-card">
            <div className="presentation-card-title-row">
              <div className="presentation-icon-badge is-warning">
                <AlertTriangle size={18} />
              </div>
              <div>
                <h4>Key Patterns to Review</h4>
                <p>Specific physical delivery habits identified across your talk.</p>
              </div>
            </div>
            <ul className="presentation-checklist">
              {bodyLanguage.priority_issues.map((issue, idx) => {
                const text = getText(issue, ["description", "text", "summary", "title", "code"]);
                return text ? (
                  <li key={`${text}-${idx}`}>
                    <span className="presentation-check-icon is-warning">
                      <RotateCcw size={14} />
                    </span>
                    <span>{text}</span>
                  </li>
                ) : null;
              })}
            </ul>
          </section>
        )}

        {bodyLanguage.not_assessed && bodyLanguage.not_assessed.length > 0 && (
          <section className="presentation-card presentation-info-card">
            <div className="presentation-card-title-row">
              <div className="presentation-icon-badge is-info">
                <FileQuestion size={18} />
              </div>
              <div>
                <h4>Not Measured in Current Pipeline</h4>
                <p>
                  To ensure scientific accuracy, signals that could not be reliably estimated are
                  transparently marked.
                </p>
              </div>
            </div>
            <div className="presentation-not-assessed-grid">
              {bodyLanguage.not_assessed.map((item, idx) => (
                <div className="presentation-not-assessed-tile" key={`${item.name}-${idx}`}>
                  <strong>{item.name}</strong>
                  <p>{item.reason}</p>
                </div>
              ))}
            </div>
          </section>
        )}

        {bodyLanguage.limitations && bodyLanguage.limitations.length > 0 && (
          <details className="presentation-details-accordion">
            <summary>
              <span>Explore analysis methodology &amp; limitations ({bodyLanguage.limitations.length})</span>
              <ChevronDown size={16} />
            </summary>
            <div className="presentation-details-content">
              <ul>
                {bodyLanguage.limitations.map((lim, idx) => (
                  <li key={`${lim}-${idx}`}>{String(lim)}</li>
                ))}
              </ul>
            </div>
          </details>
        )}
      </div>
    );
  }

  // Default: Overview tab
  return (
    <div className="presentation-tab-panel">
      <div className="presentation-overview-grid">
        <section className="presentation-card presentation-overview-summary">
          <div className="presentation-card-title-row">
            <div className="presentation-icon-badge is-primary">
              <Activity size={18} />
            </div>
            <div>
              <h4>Body Language Performance Summary</h4>
              <p>Key delivery findings and stage presence takeaways.</p>
            </div>
          </div>
          <p className="presentation-lead-copy">
            {bodyLanguage.analysis_observation || report.summary || "Body language analysis completed."}
          </p>
        </section>

        <section className="presentation-card">
          <div className="presentation-card-title-row">
            <div className="presentation-icon-badge is-primary">
              <Award size={18} />
            </div>
            <div>
              <h4>Category Quick Snapshot</h4>
              <p>Delivery health across measured modules.</p>
            </div>
          </div>
          <div className="presentation-snapshot-list">
            {categories.map(([key, category]) => {
              const obsCount = category.observations?.length || 0;
              return (
                <div className="presentation-snapshot-row" key={key}>
                  <div className="presentation-snapshot-name">
                    {getCategoryIcon(key)}
                    <span>{category.name}</span>
                  </div>
                  <span className="presentation-tag tag-neutral">
                    {obsCount} observation{obsCount === 1 ? "" : "s"}
                  </span>
                </div>
              );
            })}
          </div>
        </section>
      </div>
    </div>
  );
};
