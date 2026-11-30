import React, { useMemo, useState } from "react";
import {
  AlertCircle,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  FileText,
  HelpCircle,
  Lightbulb,
  Play,
  Quote,
  Search,
  Sparkles,
  Star,
  Target,
  X,
} from "lucide-react";
import {
  cleanMojibake,
  type ContentSlidesAnalysisReport,
} from "../../services/presentationAnalysisService";

interface ContentReportViewProps {
  content: ContentSlidesAnalysisReport["content_slides"];
  summary: string;
  activeTab: "overview" | "deep-dive" | "timeline" | "coaching";
  onSeek?: (seconds: number) => void;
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

function getRatingLabel(score: number | null): { label: string; colorClass: string } {
  if (score === null) return { label: "Not assessed", colorClass: "is-neutral" };
  if (score >= 4.5) return { label: "Excellent", colorClass: "is-excellent" };
  if (score >= 3.5) return { label: "Good", colorClass: "is-good" };
  if (score >= 2.5) return { label: "Moderate", colorClass: "is-moderate" };
  return { label: "Needs Improvement", colorClass: "is-poor" };
}

export const ContentReportView: React.FC<ContentReportViewProps> = ({
  content: rawContent,
  summary: rawSummary,
  activeTab,
  onSeek,
}) => {
  const content = useMemo(() => cleanMojibake(rawContent), [rawContent]);
  const summary = useMemo(() => cleanMojibake(rawSummary), [rawSummary]);
  const [topicFilter, setTopicFilter] = useState<string>("all");
  const [deepDiveSection, setDeepDiveSection] = useState<"topics" | "criteria">("topics");
  const [transcriptSearch, setTranscriptSearch] = useState("");

  const topicCoverage = content.topic_coverage || [];
  const criteria = content.criteria || [];
  const transcriptSegments = content.transcript_segments || [];

  const coverageScore = content.topic_coverage_score;
  const coverageWidth =
    typeof coverageScore === "number"
      ? `${Math.max(0, Math.min(100, coverageScore))}%`
      : "0%";

  const filteredTopics = useMemo(() => {
    if (topicFilter === "all") return topicCoverage;
    return topicCoverage.filter(
      (topic) => topic.status?.toLowerCase() === topicFilter.toLowerCase()
    );
  }, [topicCoverage, topicFilter]);

  const coveredCount = topicCoverage.filter((t) => t.status?.toLowerCase() === "covered").length;
  const partialCount = topicCoverage.filter((t) => t.status?.toLowerCase() === "partial").length;
  const missedCount = topicCoverage.filter(
    (t) => t.status?.toLowerCase() === "missed" || t.status?.toLowerCase() === "not_covered"
  ).length;

  const filteredTranscript = useMemo(() => {
    if (!transcriptSearch.trim()) return transcriptSegments;
    const query = transcriptSearch.toLowerCase();
    return transcriptSegments.filter((seg) => seg.text.toLowerCase().includes(query));
  }, [transcriptSegments, transcriptSearch]);

  if (activeTab === "deep-dive") {
    return (
      <div className="presentation-tab-panel">
        <div className="presentation-subnav-row">
          <div className="presentation-subnav-toggle">
            <button
              type="button"
              className={`presentation-subnav-btn ${deepDiveSection === "topics" ? "is-active" : ""}`}
              onClick={() => setDeepDiveSection("topics")}
            >
              <FileText size={16} />
              <span>Slide Topics &amp; Coverage ({topicCoverage.length})</span>
            </button>
            <button
              type="button"
              className={`presentation-subnav-btn ${deepDiveSection === "criteria" ? "is-active" : ""}`}
              onClick={() => setDeepDiveSection("criteria")}
            >
              <Target size={16} />
              <span>Evaluation Criteria ({criteria.length})</span>
            </button>
          </div>
        </div>

        {deepDiveSection === "topics" && (
          <div className="presentation-deepdive-block">
            <div className="presentation-filter-bar">
              <span className="presentation-filter-label">Filter by status:</span>
              <div className="presentation-filter-group">
                <button
                  type="button"
                  className={`presentation-filter-pill ${topicFilter === "all" ? "is-active" : ""}`}
                  onClick={() => setTopicFilter("all")}
                >
                  All ({topicCoverage.length})
                </button>
                <button
                  type="button"
                  className={`presentation-filter-pill is-strength ${topicFilter === "covered" ? "is-active" : ""}`}
                  onClick={() => setTopicFilter("covered")}
                >
                  Covered ({coveredCount})
                </button>
                <button
                  type="button"
                  className={`presentation-filter-pill is-improvement ${topicFilter === "partial" ? "is-active" : ""}`}
                  onClick={() => setTopicFilter("partial")}
                >
                  Partial ({partialCount})
                </button>
                <button
                  type="button"
                  className={`presentation-filter-pill is-danger ${topicFilter === "missed" ? "is-active" : ""}`}
                  onClick={() => setTopicFilter("missed")}
                >
                  Missed ({missedCount})
                </button>
              </div>
            </div>

            {filteredTopics.length > 0 ? (
              <div className="presentation-topic-cards-grid">
                {filteredTopics.map((topic) => {
                  const statusKey = topic.status?.toLowerCase() || "unknown";
                  const statusClass =
                    statusKey === "covered"
                      ? "status-covered"
                      : statusKey === "partial"
                      ? "status-partial"
                      : "status-missed";

                  return (
                    <article
                      className={`presentation-card presentation-topic-card ${statusClass}`}
                      key={topic.topic_id}
                    >
                      <div className="presentation-topic-header">
                        <div className="presentation-topic-title-wrap">
                          <h4>{topic.name}</h4>
                          {topic.importance && (
                            <span className="presentation-tag tag-neutral">
                              {formatLabel(topic.importance)} priority
                            </span>
                          )}
                        </div>
                        <span className={`presentation-status-pill ${statusClass}`}>
                          {statusKey === "covered" && <CheckCircle2 size={13} />}
                          {statusKey === "partial" && <AlertCircle size={13} />}
                          {statusKey !== "covered" && statusKey !== "partial" && (
                            <HelpCircle size={13} />
                          )}
                          <span>{formatLabel(topic.status)}</span>
                        </span>
                      </div>

                      <p className="presentation-topic-rationale">{topic.rationale}</p>

                      {topic.pdf_evidence && topic.pdf_evidence.length > 0 && (
                        <div className="presentation-evidence-box is-slides">
                          <div className="presentation-evidence-title">
                            <BookOpen size={14} />
                            <span>Slide Deck Evidence</span>
                          </div>
                          {topic.pdf_evidence.map((ev, idx) => (
                            <div className="presentation-evidence-item" key={`${ev.page}-${idx}`}>
                              <span className="presentation-page-badge">Slide page {ev.page}</span>
                              <p className="presentation-evidence-quote">“{ev.quote}”</p>
                            </div>
                          ))}
                        </div>
                      )}

                      {topic.evidence && topic.evidence.length > 0 && (
                        <div className="presentation-evidence-box is-speech">
                          <div className="presentation-evidence-title">
                            <Quote size={14} />
                            <span>Spoken Audio Evidence</span>
                          </div>
                          {topic.evidence.map((ev, idx) => (
                            <div
                              className="presentation-evidence-item"
                              key={`${ev.segment_id}-${idx}`}
                            >
                              <button
                                type="button"
                                className="presentation-time-btn"
                                title="Seek video to this quote"
                                onClick={() => onSeek?.(ev.start)}
                              >
                                <Play size={10} fill="currentColor" />
                                <span>{formatTime(ev.start)}–{formatTime(ev.end)}</span>
                              </button>
                              <p className="presentation-evidence-quote">“{ev.quote}”</p>
                            </div>
                          ))}
                        </div>
                      )}
                    </article>
                  );
                })}
              </div>
            ) : (
              <div className="presentation-empty-state">
                <FileText size={26} />
                <p>No topics match the selected status filter.</p>
              </div>
            )}
          </div>
        )}

        {deepDiveSection === "criteria" && (
          <div className="presentation-deepdive-block">
            {criteria.length > 0 ? (
              <div className="presentation-criteria-grid">
                {criteria.map((item) => {
                  const rating = getRatingLabel(item.score_1_to_5);
                  const scoreVal = item.score_1_to_5;

                  return (
                    <article className="presentation-card presentation-criterion-card" key={item.criterion_id}>
                      <div className="presentation-criterion-header">
                        <div>
                          <h4>{item.name}</h4>
                        </div>
                        <div className={`presentation-rating-badge ${rating.colorClass}`}>
                          <div className="presentation-stars-row">
                            {[1, 2, 3, 4, 5].map((starIdx) => (
                              <Star
                                key={starIdx}
                                size={12}
                                className={
                                  typeof scoreVal === "number" && scoreVal >= starIdx
                                    ? "is-filled"
                                    : "is-empty"
                                }
                                fill={typeof scoreVal === "number" && scoreVal >= starIdx ? "currentColor" : "none"}
                              />
                            ))}
                          </div>
                          <span className="presentation-rating-text">
                            {scoreVal !== null ? `${scoreVal}/5 · ${rating.label}` : "Not assessed"}
                          </span>
                        </div>
                      </div>

                      <p className="presentation-criterion-rationale">{item.rationale}</p>

                      {item.improvement && (
                        <div className="presentation-improvement-callout">
                          <div className="presentation-callout-icon">
                            <Lightbulb size={16} />
                          </div>
                          <div>
                            <strong>Suggested Improvement</strong>
                            <p>{item.improvement}</p>
                          </div>
                        </div>
                      )}

                      {item.evidence && item.evidence.length > 0 && (
                        <div className="presentation-evidence-box is-speech">
                          <div className="presentation-evidence-title">
                            <Quote size={14} />
                            <span>Relevant Spoken Excerpt</span>
                          </div>
                          {item.evidence.map((ev, idx) => (
                            <div className="presentation-evidence-item" key={`${ev.segment_id}-${idx}`}>
                              <button
                                type="button"
                                className="presentation-time-btn"
                                title="Jump to this speech segment"
                                onClick={() => onSeek?.(ev.start)}
                              >
                                <Play size={10} fill="currentColor" />
                                <span>{formatTime(ev.start)}–{formatTime(ev.end)}</span>
                              </button>
                              <p className="presentation-evidence-quote">“{ev.quote}”</p>
                            </div>
                          ))}
                        </div>
                      )}
                    </article>
                  );
                })}
              </div>
            ) : (
              <div className="presentation-empty-state">
                <FileText size={26} />
                <p>No evaluation criteria were returned for this presentation.</p>
              </div>
            )}
          </div>
        )}
      </div>
    );
  }

  if (activeTab === "timeline") {
    return (
      <div className="presentation-tab-panel">
        <div className="presentation-tab-panel-intro">
          <div>
            <h3>Interactive Spoken Transcript</h3>
            <p>
              Search speech segments and click any timestamp to jump directly to that point in the
              video.
            </p>
          </div>
          <div className="presentation-search-box">
            <Search size={16} className="presentation-search-icon" />
            <input
              type="text"
              placeholder="Search words spoken in the video…"
              value={transcriptSearch}
              onChange={(e) => setTranscriptSearch(e.target.value)}
            />
            {transcriptSearch && (
              <button
                type="button"
                className="presentation-search-clear"
                onClick={() => setTranscriptSearch("")}
              >
                <X size={14} />
              </button>
            )}
          </div>
        </div>

        {filteredTranscript.length > 0 ? (
          <div className="presentation-transcript-flow">
            {filteredTranscript.map((seg) => (
              <div className="presentation-transcript-turn" key={seg.id}>
                <button
                  type="button"
                  className="presentation-time-btn"
                  title="Jump to this timestamp"
                  onClick={() => onSeek?.(seg.start)}
                >
                  <Play size={10} fill="currentColor" />
                  <span>{formatTime(seg.start)}–{formatTime(seg.end)}</span>
                </button>
                <p className="presentation-transcript-text">{seg.text}</p>
              </div>
            ))}
          </div>
        ) : (
          <div className="presentation-empty-state">
            <Search size={26} />
            <p>No speech transcript segments matched "{transcriptSearch}".</p>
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
            <h3>Content Quality &amp; Structure Coaching</h3>
            <p>
              Actionable guidance to ensure clarity, completeness, and persuasive impact in future
              slide presentations.
            </p>
          </div>
        </div>

        <section className="presentation-card presentation-coaching-hero">
          <div className="presentation-card-title-row">
            <div className="presentation-icon-badge is-primary">
              <Sparkles size={18} />
            </div>
            <div>
              <h4>Content Quality Assessment</h4>
              <p>Executive assessment of presentation substance and flow.</p>
            </div>
          </div>
          <p className="presentation-lead-copy">
            {content.quality_summary || content.summary || summary}
          </p>
        </section>

        {content.limitations && content.limitations.length > 0 && (
          <details className="presentation-details-accordion">
            <summary>
              <span>Explore Content &amp; Slide Analysis Limitations ({content.limitations.length})</span>
              <ChevronDown size={16} />
            </summary>
            <div className="presentation-details-content">
              <ul>
                {content.limitations.map((lim, idx) => (
                  <li key={`${lim}-${idx}`}>{lim}</li>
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
              <FileText size={18} />
            </div>
            <div>
              <h4>Content &amp; Slide Quality Overview</h4>
              <p>Summary of message structure, topic alignment, and audience clarity.</p>
            </div>
          </div>
          <p className="presentation-lead-copy">
            {content.quality_summary || content.summary || summary}
          </p>
          {content.topic_coverage_summary && (
            <p className="presentation-secondary-copy">{content.topic_coverage_summary}</p>
          )}
        </section>

        <section className="presentation-card">
          <div className="presentation-card-title-row">
            <div className="presentation-icon-badge is-primary">
              <Target size={18} />
            </div>
            <div>
              <h4>Topic Coverage Health</h4>
              <p>Proportion of planned slide points covered in spoken audio.</p>
            </div>
          </div>
          <div className="presentation-meter-block">
            <div className="presentation-meter-header">
              <span className="presentation-meter-label">Overall Slide Topic Coverage</span>
              <strong className="presentation-meter-val">
                {coverageScore !== null ? `${coverageScore}/100` : "Not scored"}
              </strong>
            </div>
            {coverageScore !== null && (
              <div className="presentation-progress-track">
                <div
                  className="presentation-progress-fill"
                  style={{ width: coverageWidth }}
                />
              </div>
            )}
            <div className="presentation-metric-pills-row">
              <span className="presentation-tag tag-strength">
                <CheckCircle2 size={12} /> {coveredCount} Covered
              </span>
              <span className="presentation-tag tag-improvement">
                <AlertCircle size={12} /> {partialCount} Partial
              </span>
              {missedCount > 0 && (
                <span className="presentation-tag tag-danger">
                  <X size={12} /> {missedCount} Missed
                </span>
              )}
            </div>
          </div>
        </section>
      </div>
    </div>
  );
};
