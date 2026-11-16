/**
 * Conversion of live session telemetry into the transcript the analysis
 * pipeline consumes.
 *
 * A live interview has no interviewer audio track: the interviewer is a remote
 * agent whose speech only exists as text the browser recorded while the call
 * was running. Telemetry timestamps are epoch milliseconds, while TIPS works in
 * seconds from the start of the recording, so every entry is rebased here.
 */

import type { SessionTelemetry, TranscriptSegment } from '@/lib/video-analysis';
import type { LiveTranscriptPayload } from '@/lib/api-client';

/** Floor on a turn's length, so a turn is never zero-length. */
const MIN_SEGMENT_SEC = 0.5;

/** Assumed speaking rate for the final turn, which has no successor to bound it. */
const FALLBACK_SPEECH_RATE_WPS = 2.5;

interface TimedSegment {
  start_sec: number;
  end_sec: number;
  text: string;
}

function round2(value: number): number {
  return Math.round(value * 100) / 100;
}

/**
 * Rebase every segment onto a seconds-from-session-start timebase.
 *
 * A segment runs until the next one starts, because that is the only lower
 * bound the telemetry carries. The last segment has no successor, so it is
 * bounded by the session end when known and by its own length otherwise.
 */
function toTimedSegments(
  segments: TranscriptSegment[],
  sessionStart: number,
  sessionEnd?: number
): TimedSegment[] {
  const ordered = [...segments].sort((a, b) => a.timestamp - b.timestamp);

  return ordered.flatMap((segment, index) => {
    const text = segment.text.trim();
    if (!text) return [];

    const startSec = Math.max(0, (segment.timestamp - sessionStart) / 1000);
    const next = ordered[index + 1];
    const endSec = next
      ? Math.max(startSec + MIN_SEGMENT_SEC, (next.timestamp - sessionStart) / 1000)
      : sessionEnd !== undefined
        ? Math.max(startSec + MIN_SEGMENT_SEC, (sessionEnd - sessionStart) / 1000)
        : startSec + Math.max(MIN_SEGMENT_SEC, text.split(/\s+/).length / FALLBACK_SPEECH_RATE_WPS);

    return [
      {
        start_sec: round2(startSec),
        end_sec: round2(endSec),
        text,
      },
    ];
  });
}

/**
 * Build the live transcript payload.
 *
 * Returns null when the session captured no speech, so callers can fall back to
 * the recording's own audio instead of handing the pipeline an empty transcript
 * that would make it report zero questions.
 */
export function buildLiveTranscriptPayload(
  telemetry: SessionTelemetry | undefined
): LiveTranscriptPayload | null {
  if (!telemetry || telemetry.transcripts.length === 0) return null;

  const sessionStart = telemetry.startTime ?? telemetry.transcripts[0].timestamp;
  const segments = telemetry.transcripts;

  const interviewer = toTimedSegments(
    segments.filter((s) => s.speaker === 'interviewer'),
    sessionStart,
    telemetry.endTime
  );
  const candidate = toTimedSegments(
    segments.filter((s) => s.speaker === 'candidate'),
    sessionStart,
    telemetry.endTime
  );

  if (interviewer.length === 0 && candidate.length === 0) return null;

  return { interviewer, candidate };
}