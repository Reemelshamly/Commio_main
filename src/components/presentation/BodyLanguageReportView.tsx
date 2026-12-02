import React, { useEffect, useRef, useState } from "react";
import {
  Activity,
  ChevronDown,
  Compass,
  FileQuestion,
  Play,
  Sparkles,
  UserCheck,
} from "lucide-react";
import type {
  PresentationAnalysisReport,
  PresentationBodyEvidence,
  PresentationBodyCategory,
} from "../../services/presentationAnalysisService";

interface BodyLanguageReportViewProps {
  bodyLanguage: NonNullable<PresentationAnalysisReport["body_language"]>;
  videoFile?: File | null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function getText(value: unknown): string {
  if (typeof value === "string") return value;
  if (!isRecord(value)) return "";
  for (const field of ["description", "text", "summary", "title", "observation"]) {
    if (typeof value[field] === "string" && value[field].trim()) return value[field] as string;
  }
  return "";
}

function getConciseText(text: string, maxLength: number): string {
  const normalized = text.replace(/\s+/g, " ").trim();
  const firstSentence = normalized.split(/(?<=[.!?])\s/)[0] || normalized;
  if (firstSentence.length <= maxLength) return firstSentence;
  const excerpt = firstSentence.slice(0, maxLength - 1);
  const lastSpace = excerpt.lastIndexOf(" ");
  return `${excerpt.slice(0, lastSpace > maxLength / 2 ? lastSpace : excerpt.length).trimEnd()}…`;
}

function ConciseText({ text, maxLength }: { text: string; maxLength: number }) {
  const conciseText = getConciseText(text, maxLength);
  const normalizedText = text.replace(/\s+/g, " ").trim();
  return (
    <div className="presentation-body-concise-copy">
      <p>{conciseText}</p>
      {conciseText !== normalizedText && (
        <details>
          <summary>Read more</summary>
          <p>{text}</p>
        </details>
      )}
    </div>
  );
}

function getTime(value: unknown): number | null {
  if (!isRecord(value)) return null;
  for (const key of ["start_time_s", "start", "time_s", "timestamp", "time", "start_timestamp"]) {
    const raw = value[key];
    if (typeof raw === "number" && Number.isFinite(raw)) return raw;
    if (typeof raw === "string") {
      const match = raw.trim().match(/^(?:(\d+):)?(\d{1,2})(?:\.(\d+))?$/);
      if (match) return Number(match[1] || 0) * 60 + Number(match[2]) + Number(`0.${match[3] || 0}`);
    }
  }
  return null;
}

function getObservationEvidence(value: unknown): PresentationBodyEvidence | null {
  if (!isRecord(value)) return null;
  const start = getTime(value);
  if (start === null) return null;
  const endValue = value.end_time_s ?? value.end ?? value.end_timestamp;
  let end = start;
  if (typeof endValue === "number" && Number.isFinite(endValue)) {
    end = endValue;
  } else if (typeof endValue === "string") {
    const match = endValue.trim().match(/^(?:(\d+):)?(\d{1,2})(?:\.(\d+))?$/);
    if (match) end = Number(match[1] || 0) * 60 + Number(match[2]) + Number(`0.${match[3] || 0}`);
  }
  const text = getText(value);
  return {
    start_time_s: start,
    end_time_s: Math.max(start, end),
    start_timestamp: typeof value.start_timestamp === "string" ? value.start_timestamp : undefined,
    end_timestamp: typeof value.end_timestamp === "string" ? value.end_timestamp : undefined,
    text: text || "Timestamped observation",
    priority: getEvidencePriority(value),
  };
}

function getEvidencePriority(value: unknown): PresentationBodyEvidence["priority"] {
  if (!isRecord(value)) return undefined;
  const priority = String(value.priority || "").toLowerCase();
  switch (priority) {
    case "critical":
    case "high":
    case "medium":
    case "low":
    case "important":
      return priority;
    default:
      break;
  }
  const severity = String(value.severity || "").toLowerCase();
  if (severity === "critical" || severity === "high") return "high";
  if (severity === "medium" || severity === "attention" || severity === "coaching") return "medium";
  if (severity === "low") return "low";
  return undefined;
}

function getPriorityRank(priority: PresentationBodyEvidence["priority"]): number {
  switch (priority) {
    case "critical":
      return 0;
    case "high":
      return 1;
    case "important":
      return 2;
    case "medium":
      return 3;
    case "low":
      return 4;
    default:
      return 5;
  }
}

function getCategoryEvidence(
  category: PresentationBodyCategory,
  observations: unknown[]
): PresentationBodyEvidence[] {
  const candidates = [
    ...(category.evidence || []),
    ...observations.map(getObservationEvidence).filter((item): item is PresentationBodyEvidence => item !== null),
  ];
  const unique = new Map<string, PresentationBodyEvidence>();
  const priorityRank: Record<NonNullable<PresentationBodyEvidence["priority"]>, number> = {
    critical: 0,
    high: 1,
    important: 1,
    medium: 2,
    low: 3,
  };
  for (const item of candidates) {
    const key = `${item.start_time_s.toFixed(3)}-${item.end_time_s.toFixed(3)}`;
    const existing = unique.get(key);
    const itemRank = item.priority ? priorityRank[item.priority] : 4;
    const existingRank = existing?.priority ? priorityRank[existing.priority] : 4;
    if (!existing || itemRank < existingRank) unique.set(key, item);
  }
  return [...unique.values()].sort((first, second) => first.start_time_s - second.start_time_s);
}

function formatTime(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  return `${String(Math.floor(safe / 60)).padStart(2, "0")}:${String(safe % 60).padStart(2, "0")}`;
}

function getEvidenceId(categoryKey: string, evidence: PresentationBodyEvidence): string {
  return `${categoryKey}-${evidence.start_time_s.toFixed(3)}-${evidence.end_time_s.toFixed(3)}`;
}

function categoryDescription(key: string): string {
  switch (key.toLowerCase().replaceAll(" ", "_")) {
    case "posture":
      return "Body alignment and stability";
    case "gestures":
      return "Hand and arm movement";
    case "body_movement":
      return "Movement and steadiness";
    case "head_movement":
      return "Head position and movement";
    default:
      return "Observed body-language evidence";
  }
}

function categoryIcon(key: string) {
  switch (key.toLowerCase().replaceAll(" ", "_")) {
    case "posture":
      return <UserCheck size={18} />;
    case "gestures":
      return <Sparkles size={18} />;
    case "body_movement":
      return <Compass size={18} />;
    default:
      return <Activity size={18} />;
  }
}

function observationKind(value: unknown): "positive" | "negative" | null {
  if (!isRecord(value)) return null;
  const kind = String(value.kind || value.status || value.type || "").toLowerCase();
  if (["strength", "positive", "good"].includes(kind)) return "positive";
  if (["improvement", "negative", "issue", "warning"].includes(kind)) return "negative";
  return null;
}

function getObservations(category: PresentationBodyCategory): unknown[] {
  const metricFindings = Array.isArray(category.metrics.findings) ? category.metrics.findings : [];
  const seen = new Set<string>();
  return [...category.observations, ...metricFindings].filter((observation) => {
    const text = getText(observation).trim().toLowerCase();
    if (!text) return true;
    if (seen.has(text)) return false;
    seen.add(text);
    return true;
  });
}

function getCategoryAssessment(category: PresentationBodyCategory) {
  const observations = getObservations(category);
  const positiveCount = observations.filter((item) => observationKind(item) === "positive").length;
  const negativeCount = observations.filter((item) => observationKind(item) === "negative").length;
  const hasUntyped = observations.length > positiveCount + negativeCount;
  const label = observations.length === 0
    ? category.limitations.length > 0 ? "Not enough data" : "No findings"
    : positiveCount > 0 && negativeCount > 0 ? "Mixed"
    : positiveCount > 0 && !hasUntyped ? "Positive"
    : negativeCount > 0 && !hasUntyped ? "Needs attention"
    : "Observed";
  const tone = positiveCount > 0 && negativeCount > 0
    ? "is-mixed"
    : negativeCount > 0 ? "is-negative" : positiveCount > 0 ? "is-positive" : "is-neutral";

  return { observations, label, tone };
}

const GENERIC_BODY_LANGUAGE_SUMMARY =
  "The analysis identified a few evidence-backed patterns to review across posture, gestures, body movement, and head movement.";

function CategoryDetails({
  categoryKey,
  category,
  activeEvidenceId,
  videoAvailable,
  onPlayEvidence,
}: {
  categoryKey: string;
  category: PresentationBodyCategory;
  activeEvidenceId: string | null;
  videoAvailable: boolean;
  onPlayEvidence: (categoryKey: string, evidence: PresentationBodyEvidence) => void;
}) {
  const { observations, label, tone } = getCategoryAssessment(category);
  const videoEvidence = getCategoryEvidence(category, observations);
  const visibleObservations = observations.slice(0, 3);
  const additionalObservations = observations.slice(3);
  const importantVideoEvidence = videoEvidence
    .filter((item) => getPriorityRank(item.priority) < 4)
    .sort((first, second) => {
      const priorityDifference = getPriorityRank(first.priority) - getPriorityRank(second.priority);
      if (priorityDifference !== 0) return priorityDifference;
      const durationDifference =
        (second.end_time_s - second.start_time_s) - (first.end_time_s - first.start_time_s);
      return durationDifference || first.start_time_s - second.start_time_s;
    })
    .slice(0, 3);

  const renderObservations = (items: unknown[], startIndex = 0) => (
    <ul className="presentation-body-observations">
      {items.map((observation, index) => {
        const text = getText(observation);
        const kind = observationKind(observation);
        if (!text) return null;
        return (
          <li key={`${text}-${startIndex + index}`}>
            <span className={`presentation-observation-indicator ${kind ? `is-${kind}` : ""}`} />
            <ConciseText text={text} maxLength={105} />
          </li>
        );
      })}
    </ul>
  );

  const renderVideoEvidence = (items: PresentationBodyEvidence[], startIndex = 0) => (
    <ul>
      {items.map((item, index) => {
        const range = item.start_timestamp && item.end_timestamp
          ? `${item.start_timestamp} – ${item.end_timestamp}`
          : `${formatTime(item.start_time_s)} – ${formatTime(item.end_time_s)}`;
        return (
          <li key={`${item.start_time_s}-${item.end_time_s}-${startIndex + index}`}>
            <div>
              <span className="presentation-category-evidence-time">{range}</span>
              <ConciseText text={item.text} maxLength={105} />
            </div>
            <button
              type="button"
              disabled={!videoAvailable}
              className={activeEvidenceId === getEvidenceId(categoryKey, item) ? "is-active" : ""}
              title={videoAvailable ? `Play from ${range}` : "The presentation video is unavailable."}
              onClick={() => onPlayEvidence(categoryKey, item)}
            >
              <Play size={12} fill="currentColor" />
              Watch
            </button>
          </li>
        );
      })}
    </ul>
  );

  return (
    <section
      key={categoryKey}
      className={`presentation-body-category-details is-${categoryKey.toLowerCase().replaceAll(" ", "_")}`}
      id="body-language-category-panel"
      role="tabpanel"
      aria-labelledby={`body-language-tab-${categoryKey}`}
      tabIndex={0}
    >
      <header className="presentation-body-category-detail-heading">
        <span className="presentation-body-category-icon">
          {categoryIcon(categoryKey)}
        </span>
        <span className="presentation-body-category-title">
          <strong>{category.name}</strong>
          <small>{categoryDescription(categoryKey)}</small>
        </span>
        <span className={`presentation-body-assessment ${tone}`}>{label}</span>
      </header>
      <div className="presentation-body-category-content">
        <section className="presentation-body-observation-section">
          <h4>
            Key findings
            <span className="presentation-body-count">{observations.length}</span>
          </h4>
          {observations.length > 0 ? (
            <>
              {renderObservations(visibleObservations)}
              {additionalObservations.length > 0 && (
                <details className="presentation-body-more-findings">
                  <summary>Show {additionalObservations.length} more</summary>
                  {renderObservations(additionalObservations, visibleObservations.length)}
                </details>
              )}
            </>
          ) : (
            <p className="presentation-body-no-findings">
              {category.limitations.length > 0
                ? "The analysis could not reliably assess this category."
                : "No observations were detected. This does not by itself indicate a positive or negative performance."}
            </p>
          )}
        </section>
        <section className="presentation-category-video-evidence">
          <h4>Important moments <span>{importantVideoEvidence.length}</span></h4>
          {importantVideoEvidence.length > 0 ? (
            renderVideoEvidence(importantVideoEvidence)
          ) : (
              <p className="presentation-category-no-video-evidence">
                No important or critical moments were flagged in this category.
              </p>
          )}
        </section>
        {category.limitations.length > 0 && (
          <details className="presentation-body-category-limitations">
            <summary>Analysis notes ({category.limitations.length})</summary>
            <ul className="presentation-body-limitations">
              {category.limitations.map((limitation, index) => <li key={`${limitation}-${index}`}>{limitation}</li>)}
            </ul>
          </details>
        )}
      </div>
    </section>
  );
}

export const BodyLanguageReportView: React.FC<BodyLanguageReportViewProps> = ({
  bodyLanguage,
  videoFile,
}) => {
  const summaryText = bodyLanguage.analysis_observation?.trim();
  const showSummary = Boolean(
    summaryText
    && summaryText.replace(/\s+/g, " ").toLowerCase() !== GENERIC_BODY_LANGUAGE_SUMMARY.toLowerCase()
  );
  const [selectedCategoryKey, setSelectedCategoryKey] = useState<string | null>(null);
  const [videoCurrentTime, setVideoCurrentTime] = useState(0);
  const [videoDuration, setVideoDuration] = useState(0);
  const [activeEvidenceId, setActiveEvidenceId] = useState<string | null>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const categoryOrder = ["posture", "gestures", "body_movement", "head_movement"];
  const categories = Object.entries(bodyLanguage.categories || {}).sort(([first], [second]) => {
    const firstIndex = categoryOrder.indexOf(first.toLowerCase().replaceAll(" ", "_"));
    const secondIndex = categoryOrder.indexOf(second.toLowerCase().replaceAll(" ", "_"));
    return (firstIndex < 0 ? categoryOrder.length : firstIndex) - (secondIndex < 0 ? categoryOrder.length : secondIndex);
  });
  const hasCategoryData = categories.length > 0;
  const selectedCategory = categories.find(([key]) => key === selectedCategoryKey) || categories[0];

  useEffect(() => {
    const video = videoRef.current;
    if (!video || !videoFile) return;
    const url = URL.createObjectURL(videoFile);
    video.src = url;
    video.load();
    return () => {
      URL.revokeObjectURL(url);
      video.removeAttribute("src");
      video.load();
    };
  }, [videoFile]);

  const playEvidence = (categoryKey: string, evidence: PresentationBodyEvidence) => {
    setActiveEvidenceId(getEvidenceId(categoryKey, evidence));
    const video = videoRef.current;
    if (!video) return;
    video.currentTime = evidence.start_time_s;
    void video.play().catch(() => {});
  };

  const handleVideoTimeUpdate = () => {
    const video = videoRef.current;
    if (!video || !selectedCategory) return;
    setVideoCurrentTime(video.currentTime);
    const observations = getObservations(selectedCategory[1]);
    const currentEvidence = getCategoryEvidence(selectedCategory[1], observations).find(
      (item) => video.currentTime >= item.start_time_s && video.currentTime <= item.end_time_s
    );
    setActiveEvidenceId(currentEvidence ? getEvidenceId(selectedCategory[0], currentEvidence) : null);
  };

  const handleCategoryKeyDown = (
    event: React.KeyboardEvent<HTMLButtonElement>,
    currentIndex: number
  ) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const direction = event.key === "ArrowRight" ? 1 : -1;
    const nextIndex = (currentIndex + direction + categories.length) % categories.length;
    const nextKey = categories[nextIndex][0];
    setSelectedCategoryKey(nextKey);
    setActiveEvidenceId(null);
    document.getElementById(`body-language-tab-${nextKey}`)?.focus();
  };

  return (
    <div className="presentation-tab-panel presentation-body-language-panel">
      {showSummary && summaryText && (
        <section className="presentation-body-summary">
          <span className="presentation-body-summary-icon" aria-hidden="true">
            <Sparkles size={17} />
          </span>
          <div>
            <h3>Quick summary</h3>
            <ConciseText text={summaryText} maxLength={160} />
          </div>
        </section>
      )}
      <section className="presentation-body-breakdown">
        <div className="presentation-tab-panel-intro">
          <div>
            <h3>Body language at a glance</h3>
            <p>Choose an area for key findings and video moments.</p>
          </div>
        </div>
        {hasCategoryData ? (
          <div className="presentation-body-review-layout">
            <section className="presentation-body-category-column">
              <div className="presentation-body-category-tabs" role="tablist" aria-label="Body language categories">
                {categories.map(([key, category], index) => {
                  const selected = selectedCategory?.[0] === key;
                  return (
                    <button
                      key={key}
                      type="button"
                      id={`body-language-tab-${key}`}
                      role="tab"
                      aria-controls="body-language-category-panel"
                      aria-selected={selected}
                      tabIndex={selected ? 0 : -1}
                      className={`presentation-body-category-tab is-${key.toLowerCase().replaceAll(" ", "_")} ${selected ? "is-selected" : ""}`}
                      onClick={() => {
                        setSelectedCategoryKey(key);
                        setActiveEvidenceId(null);
                      }}
                      onKeyDown={(event) => handleCategoryKeyDown(event, index)}
                    >
                      <span className="presentation-body-category-tab-icon">{categoryIcon(key)}</span>
                      <span>{category.name}</span>
                    </button>
                  );
                })}
              </div>
              {selectedCategory && (
                <CategoryDetails
                  categoryKey={selectedCategory[0]}
                  category={selectedCategory[1]}
                  activeEvidenceId={activeEvidenceId}
                  videoAvailable={Boolean(videoFile)}
                  onPlayEvidence={playEvidence}
                />
              )}
            </section>
            <aside className="presentation-body-video-column">
              <header>
                <h3>Video review</h3>
                {videoFile && (
                  <span>{formatTime(videoCurrentTime)} / {formatTime(videoDuration)}</span>
                )}
              </header>
              {videoFile ? (
                <video
                  ref={videoRef}
                  controls
                  playsInline
                  onTimeUpdate={handleVideoTimeUpdate}
                  onLoadedMetadata={(event) => {
                    const duration = event.currentTarget.duration;
                    if (Number.isFinite(duration)) setVideoDuration(duration);
                    setVideoCurrentTime(event.currentTarget.currentTime);
                  }}
                  aria-label="Presentation video evidence player"
                />
              ) : (
                <div className="presentation-body-video-unavailable">
                  <Play size={20} />
                  <p>The presentation video is not available in this report.</p>
                </div>
              )}
              <p className="presentation-body-video-hint">
                Choose a time above to watch that moment.
              </p>
            </aside>
          </div>
        ) : (
          <div className="presentation-body-unavailable">
            <FileQuestion size={20} />
            <div>
              <h3>Analysis unavailable</h3>
              <p>No category-level body-language results were returned.</p>
            </div>
          </div>
        )}
      </section>

      {(bodyLanguage.not_assessed.length > 0 || bodyLanguage.limitations.length > 0) && (
        <details className="presentation-body-not-assessed">
          <summary>
            <span>About this analysis</span>
            <ChevronDown size={16} />
          </summary>
          {bodyLanguage.not_assessed.length > 0 && (
            <ul>
              {bodyLanguage.not_assessed.map((item, index) => (
                <li key={`${item.name}-${index}`}><strong>{item.name}:</strong> {item.reason}</li>
              ))}
            </ul>
          )}
          {bodyLanguage.limitations.length > 0 && (
            <ul>{bodyLanguage.limitations.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}</ul>
          )}
        </details>
      )}
    </div>
  );
};
