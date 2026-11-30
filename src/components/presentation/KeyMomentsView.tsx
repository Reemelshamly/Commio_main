import React from "react";
import { AlertTriangle, CheckCircle2, Play, Video } from "lucide-react";
import type { PresentationAnalysisReport } from "../../services/presentationAnalysisService";

interface KeyMomentsViewProps {
  report: PresentationAnalysisReport;
  videoFile?: File | null;
  videoRef: React.RefObject<HTMLVideoElement | null>;
  duration: number;
  currentTime: number;
  selectedIndex: number | null;
  onTimeUpdate: (time: number) => void;
  onScrub: (time: number) => void;
  onDurationChange: (duration: number) => void;
  onSeek: (seconds: number, selectedIndex?: number | null) => void;
}

function formatTime(seconds: number | null | undefined): string {
  if (typeof seconds !== "number" || !Number.isFinite(seconds)) return "00:00";
  const safe = Math.max(0, Math.floor(seconds));
  return `${String(Math.floor(safe / 60)).padStart(2, "0")}:${String(safe % 60).padStart(2, "0")}`;
}

function getMomentTitle(text: string): string {
  const firstSentence = text.split(/(?<=[.!?])\s/)[0] || text;
  if (firstSentence.length <= 46) return firstSentence;
  const shortTitle = firstSentence.slice(0, 43);
  const lastSpace = shortTitle.lastIndexOf(" ");
  return `${shortTitle.slice(0, lastSpace > 20 ? lastSpace : shortTitle.length).trimEnd()}…`;
}

export const KeyMomentsView: React.FC<KeyMomentsViewProps> = ({
  report,
  videoFile,
  videoRef,
  duration,
  currentTime,
  selectedIndex,
  onTimeUpdate,
  onScrub,
  onDurationChange,
  onSeek,
}) => {
  const moments = report.activity_timeline || [];
  const timelineDuration = duration || moments.reduce(
    (max, moment) => Math.max(max, moment.end_time_s),
    0
  );
  const currentPercent = timelineDuration > 0
    ? Math.max(0, Math.min(100, (currentTime / timelineDuration) * 100))
    : 0;
  return (
    <div className="presentation-tab-panel key-moments-panel">
      <div className="presentation-video-review-grid">
        <section className="presentation-video-column" aria-label="Presentation video and timeline">
          <div className="presentation-video-frame">
            {videoFile ? (
              <video
                ref={videoRef}
                controls
                preload="metadata"
                className="presentation-dock-video"
                onLoadedMetadata={(event) => onDurationChange(event.currentTarget.duration || 0)}
                onDurationChange={(event) => onDurationChange(event.currentTarget.duration || 0)}
                onTimeUpdate={(event) => onTimeUpdate(event.currentTarget.currentTime || 0)}
              >
                Your browser does not support video playback.
              </video>
            ) : (
              <div className="presentation-video-empty">
                <Video size={28} />
                <span>Video playback is unavailable for this report.</span>
              </div>
            )}
          </div>
          <div className="presentation-video-time-row" aria-live="polite">
            <span>{formatTime(currentTime)}</span>
            <span>{formatTime(timelineDuration)}</span>
          </div>
          <div className="presentation-interactive-timeline">
            <div
              className="presentation-timeline-track"
              style={{ height: "24px" }}
            >
              <div
                className="presentation-timeline-progress"
                style={{ width: `${currentPercent}%` }}
              />
              <span
                className="presentation-timeline-playhead"
                style={{ left: `${currentPercent}%` }}
              />
              <input
                type="range"
                className="presentation-timeline-scrubber"
                min={0}
                max={timelineDuration || 1}
                step={0.1}
                value={Math.min(currentTime, timelineDuration || 1)}
                aria-label="Seek through the presentation video"
                aria-valuetext={`${formatTime(currentTime)} of ${formatTime(timelineDuration)}`}
                disabled={!videoFile || timelineDuration <= 0}
                onChange={(event) => onScrub(event.currentTarget.valueAsNumber)}
              />
              {moments.map((moment, index) => {
                const left = timelineDuration > 0
                  ? Math.max(0, Math.min(100, (moment.start_time_s / timelineDuration) * 100))
                  : 0;
                return (
                  <button
                    type="button"
                    key={`${moment.start_time_s}-${index}`}
                    className={`presentation-timeline-marker is-${moment.kind} ${selectedIndex === index ? "is-selected" : ""}`}
                    style={{ left: `${left}%` }}
                    title={`${moment.timestamp || formatTime(moment.start_time_s)} · ${moment.text}`}
                    aria-label={`Jump to ${moment.timestamp || formatTime(moment.start_time_s)}: ${moment.text}`}
                    aria-pressed={selectedIndex === index}
                    onClick={(event) => {
                      event.stopPropagation();
                      onSeek(moment.start_time_s, index);
                    }}
                  />
                );
              })}
            </div>
          </div>
          <div className="presentation-timeline-legend">
            <span><i className="is-strength" /> Positive moment</span>
            <span><i className="is-improvement" /> Area to refine</span>
          </div>
        </section>

        <section className="presentation-critical-moments" aria-label="Critical moments">
          <div className="presentation-critical-heading">
            <div>
              <h3>Critical Moments</h3>
              <p>What happened, and when? {moments.length} detected {moments.length === 1 ? "moment" : "moments"}.</p>
            </div>
          </div>
          {moments.length > 0 ? (
            <div className="presentation-moment-list">
              {moments.map((moment, index) => (
                <article
                  className={`presentation-moment-row ${moment.kind === "strength" ? "is-strength" : "is-improvement"} ${selectedIndex === index ? "is-selected" : ""}`}
                  key={`${moment.start_time_s}-${moment.end_time_s}-${index}`}
                >
                  <span className="presentation-moment-status" aria-label={moment.kind}>
                    {moment.kind === "strength"
                      ? <CheckCircle2 size={16} />
                      : <AlertTriangle size={16} />}
                  </span>
                  <div className="presentation-moment-copy">
                    <strong>{getMomentTitle(moment.text)}</strong>
                    <span className="presentation-moment-time">
                      {moment.timestamp || `${formatTime(moment.start_time_s)} – ${formatTime(moment.end_time_s)}`}
                    </span>
                    {getMomentTitle(moment.text) !== moment.text && <p>{moment.text}</p>}
                  </div>
                  <button
                    type="button"
                    className="presentation-moment-play"
                    onClick={() => onSeek(moment.start_time_s, index)}
                    aria-label={`Play moment at ${moment.timestamp || formatTime(moment.start_time_s)}`}
                  >
                    <Play size={14} fill="currentColor" />
                    <span>Play moment</span>
                  </button>
                </article>
              ))}
            </div>
          ) : (
            <p className="presentation-moments-empty">
              No critical moments were returned for this recording.
            </p>
          )}
        </section>
      </div>

      {report.content_slides?.transcript_segments && report.content_slides.transcript_segments.length > 0 && (
        <details className="presentation-transcript-details">
          <summary>Spoken transcript ({report.content_slides.transcript_segments.length} segments)</summary>
          <div className="presentation-transcript-flow">
            {report.content_slides.transcript_segments.map((segment) => (
              <div className="presentation-transcript-turn" key={segment.id}>
                <button type="button" className="presentation-time-btn" onClick={() => onSeek(segment.start, null)}>
                  <Play size={10} fill="currentColor" />
                  <span>{formatTime(segment.start)}–{formatTime(segment.end)}</span>
                </button>
                <p className="presentation-transcript-text">{segment.text}</p>
              </div>
            ))}
          </div>
        </details>
      )}

    </div>
  );
};
