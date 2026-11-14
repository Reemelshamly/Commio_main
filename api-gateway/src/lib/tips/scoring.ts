/**
 * Pure utility functions for the TIPS → Commio adapter.
 * Handles 0–1 → 0–10 scaling, safe averaging, and behaviour-segment
 * interval matching.
 */

import type { TipsBehaviorSegment } from './types';

/** Convert a 0–1 value to a 0–10 integer scale. */
export function toTenScale(value: number): number {
  return Math.round(value * 10);
}

/** Clamp a number to the [0, 1] range. */
export function clamp01(value: number): number {
  return Math.max(0, Math.min(1, value));
}

/** True-mean of an array of numbers (returns 0 for empty arrays). */
export function average(values: number[]): number {
  if (values.length === 0) return 0;
  return values.reduce((sum, v) => sum + v, 0) / values.length;
}

/** Mean scaled to 0–10 (returns 0 for empty arrays). */
export function averageTenScale(values: number[]): number {
  if (values.length === 0) return 0;
  return Math.round(average(values) * 10);
}

/** Format seconds as MM:SS. */
export function formatTime(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const m = Math.floor(s / 60)
    .toString()
    .padStart(2, '0');
  const sec = (s % 60).toString().padStart(2, '0');
  return `${m}:${sec}`;
}

// ─── Behaviour-segment interval matching ─────────────────────────────────

/**
 * Return behaviour segments whose [start_time, end_time] overlaps with
 * [answerStart, answerEnd) using half-open interval semantics.
 */
export function getBehaviorSegmentsForAnswer(
  segments: TipsBehaviorSegment[],
  answerStart: number,
  answerEnd: number
): TipsBehaviorSegment[] {
  return segments.filter((seg) => seg.start_time < answerEnd && seg.end_time > answerStart);
}

export interface AggregatedBehavior {
  facePresenceRatio: number;
  gazeStability: number;
  speechRate: number;
  pauseDensity: number;
  headMotionMean: number;
  energyMean: number;
  /** Weighted average of face_presence_ratio across the segments (0–1) */
  avgFacePresence: number;
  /** Weighted average of gaze_stability (0–1) */
  avgGazeStability: number;
  /** Simple average of speech_rate */
  avgSpeechRate: number;
  /** Simple average of pause_density (0–1) */
  avgPauseDensity: number;
}

/**
 * Aggregate the audio/video metrics of a set of behaviour segments into
 * summary numbers that the mapper can use for body-language observations
 * and KPI computation.
 */
export function aggregateBehaviorForAnswer(segments: TipsBehaviorSegment[]): AggregatedBehavior {
  if (segments.length === 0) {
    return {
      facePresenceRatio: 0,
      gazeStability: 0,
      speechRate: 0,
      pauseDensity: 0,
      headMotionMean: 0,
      energyMean: 0,
      avgFacePresence: 0,
      avgGazeStability: 0,
      avgSpeechRate: 0,
      avgPauseDensity: 0,
    };
  }

  const totalDuration = segments.reduce((sum, seg) => sum + (seg.end_time - seg.start_time), 0);

  if (totalDuration === 0) {
    const facePresence = average(segments.map((s) => s.video_metrics.face_presence_ratio));
    const gazeStability = average(segments.map((s) => s.video_metrics.gaze_stability));
    const speechRate = average(segments.map((s) => s.audio_metrics.speech_rate));
    const pauseDensity = average(segments.map((s) => s.audio_metrics.pause_density));
    const headMotionMean = average(segments.map((s) => s.video_metrics.head_motion_mean));
    const energyMean = average(segments.map((s) => s.audio_metrics.energy_mean));

    return {
      facePresenceRatio: facePresence,
      gazeStability,
      speechRate: speechRate,
      pauseDensity: pauseDensity,
      headMotionMean,
      energyMean,
      avgFacePresence: facePresence,
      avgGazeStability: gazeStability,
      avgSpeechRate: speechRate,
      avgPauseDensity: pauseDensity,
    };
  }

  // Duration-weighted averages (longer segments carry more weight)
  const weighted = segments.reduce(
    (acc, seg) => {
      const duration = seg.end_time - seg.start_time;
      const weight = duration;
      return {
        facePresence: acc.facePresence + seg.video_metrics.face_presence_ratio * weight,
        gazeStability: acc.gazeStability + seg.video_metrics.gaze_stability * weight,
        speechRate: acc.speechRate + seg.audio_metrics.speech_rate * weight,
        pauseDensity: acc.pauseDensity + seg.audio_metrics.pause_density * weight,
        headMotion: acc.headMotion + seg.video_metrics.head_motion_mean * weight,
        energy: acc.energy + seg.audio_metrics.energy_mean * weight,
      };
    },
    {
      facePresence: 0,
      gazeStability: 0,
      speechRate: 0,
      pauseDensity: 0,
      headMotion: 0,
      energy: 0,
    }
  );

  const facePresenceRatio = weighted.facePresence / totalDuration;
  const gazeStability = weighted.gazeStability / totalDuration;
  const speechRate = weighted.speechRate / totalDuration;
  const pauseDensity = weighted.pauseDensity / totalDuration;
  const headMotionMean = weighted.headMotion / totalDuration;
  const energyMean = weighted.energy / totalDuration;

  return {
    facePresenceRatio,
    gazeStability,
    speechRate,
    pauseDensity,
    headMotionMean,
    energyMean,
    avgFacePresence: facePresenceRatio,
    avgGazeStability: gazeStability,
    avgSpeechRate: speechRate,
    avgPauseDensity: pauseDensity,
  };
}
