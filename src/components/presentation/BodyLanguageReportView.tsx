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
  };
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
  for (const item of candidates) {
    const key = `${item.start_time_s.toFixed(3)}-${item.end_time_s.toFixed(3)}`;
    if (!unique.has(key)) unique.set(key, item);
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
  const observationCount = `${observations.length} ${observations.length === 1 ? "observation" : "observations"}`;
  const label = observations.length === 0
    ? category.limitations.length > 0 ? "Insufficient evidence" : "No findings detected"
    : positiveCount > 0 && negativeCount > 0 ? `Mixed evidence · ${observationCount}`
    : positiveCount > 0 && !hasUntyped ? `Positive evidence · ${observationCount}`
    : negativeCount > 0 && !hasUntyped ? `Negative findings · ${observationCount}`
    : observationCount;
  const tone = negativeCount > 0 ? "is-negative" : positiveCount > 0 ? "is-positive" : "is-neutral";

  return { observations, label, tone };
}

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

  return (
    <section
      className={`presentation-body-category-details is-${categoryKey.toLowerCase().replaceAll(" ", "_")}`}
      id="body-language-category-panel"
      role="tabpanel"
      aria-labelledby={`body-language-tab-${categoryKey}`}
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
          <h4>Observed patterns</h4>
          {observations.length > 0 ? (
            <ul className="presentation-body-observations">
              {observations.map((observation, index) => {
                const text = getText(observation);
                const kind = observationKind(observation);
                if (!text) return null;
                return (
                  <li key={`${text}-${index}`}>
                    <span className={`presentation-observation-indicator ${kind ? `is-${kind}` : ""}`} />
                    <span>{text}</span>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="presentation-body-no-findings">
              {category.limitations.length > 0
                ? "The analysis could not reliably assess this category."
                : "No observations were detected. This does not by itself indicate a positive or negative performance."}
            </p>
          )}
        </section>
        <section className="presentation-category-video-evidence">
          <h4>Video evidence <span>{videoEvidence.length}</span></h4>
          {videoEvidence.length > 0 ? (
            <ul>
              {videoEvidence.map((item, index) => {
                const range = item.start_timestamp && item.end_timestamp
                  ? `${item.start_timestamp} – ${item.end_timestamp}`
                  : `${formatTime(item.start_time_s)} – ${formatTime(item.end_time_s)}`;
                return (
                  <li key={`${item.start_time_s}-${item.end_time_s}-${index}`}>
                    <div>
                      <span className="presentation-category-evidence-time">{range}</span>
                      <p>{item.text}</p>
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
          ) : (
              <p className="presentation-category-no-video-evidence">
                No timestamped video evidence is available for this category.
              </p>
          )}
        </section>
        {category.limitations.length > 0 && (
          <ul className="presentation-body-limitations">
            {category.limitations.map((limitation, index) => <li key={`${limitation}-${index}`}>{limitation}</li>)}
          </ul>
        )}
      </div>
    </section>
  );
}

export const BodyLanguageReportView: React.FC<BodyLanguageReportViewProps> = ({
  bodyLanguage,
  videoFile,
}) => {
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
      <section className="presentation-body-breakdown">
        <div className="presentation-tab-panel-intro">
          <div>
            <h3>Performance by Category</h3>
            <p>Select a category to review its observations and video evidence.</p>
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
                <h3>Presentation video</h3>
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
                Choose a timestamped item to play that moment here.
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
            <span>Evidence limitations and unassessed areas</span>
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
