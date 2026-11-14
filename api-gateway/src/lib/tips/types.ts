/**
 * Type definitions for the backend_TIPS → Commio data adapter layer.
 * These interfaces mirror the real TIPS output schemas found in
 * backend_TIPS/backend/output/.
 */

// ─── qa_pairs.json ──────────────────────────────────────────────────────

export interface TipsAnswer {
  start_time: number;
  end_time: number;
  /** Always an empty array in the real output — must NOT be relied upon. */
  segment_ids: string[];
  text: string;
}

export interface TipsQAPair {
  question_id: string;
  question_text: string;
  question_start_time: number;
  question_end_time: number;
  answer: TipsAnswer;
}

export interface TipsQAPairsOutput {
  dataset_id: string;
  qa_pairs: TipsQAPair[];
}

// ─── relevance_scores.json (JSONL) ──────────────────────────────────────

export interface TipsRelevanceScore {
  qa_id: string;
  question: string;
  answer: string;
  /** 0–1 scale */
  relevance_score: number;
  matched_keywords: string[];
  justification: string;
  grammar_feedback?: {
    summary: string;
    corrections: Array<{
      original: string;
      suggestion: string;
      explanation: string;
    }>;
    polished_answer: string;
  } | null;
}

export type TipsRelevanceScoresOutput = TipsRelevanceScore[];

// ─── candidate_score_timeline.json (JSONL) ────────────────────────────────

export interface TipsCompetencyScores {
  technical_depth: number;
  system_design: number;
  production_experience: number;
  communication_clarity: number;
  problem_solving: number;
}

export interface TipsCheckpointEntry {
  checkpoint: string;
  question: string;
  relevance_score: number;
  matched_keywords: string[];
  competency_scores: TipsCompetencyScores;
  incremental_verdict: string;
  reason: string;
}

export interface TipsFinalVerdict {
  verdict: string;
  confidence: string;
  /** 0–1 scale (preserve TIPS final verdict exactly — do NOT recompute) */
  overall_score: number;
  reason: string;
}

/** Discriminated union: each timeline line is either a checkpoint or the final verdict */
export type TipsTimelineEntry =
  { checkpoint_entry: TipsCheckpointEntry } | { final_verdict: TipsFinalVerdict };

export type TipsTimelineOutput = TipsTimelineEntry[];

// ─── candidate_behavior_metrics.json ──────────────────────────────────────

export interface TipsAudioMetrics {
  pitch_mean: number;
  pitch_variance: number;
  energy_mean: number;
  energy_variance: number;
  /** words per minute (or segment-native unit) */
  speech_rate: number;
  /** 0–1 scale */
  pause_density: number;
  prosodic_variability: number;
}

export interface TipsVideoMetrics {
  /** 0–1 scale (1 = face always visible) */
  face_presence_ratio: number;
  head_motion_mean: number;
  head_motion_variance: number;
  /** 0–1 scale (lower = less stable gaze) */
  gaze_stability: number;
  facial_motion_intensity: number;
  expression_change_rate: number;
}

export interface TipsBehaviorSegment {
  segment_id: string;
  start_time: number;
  end_time: number;
  audio_metrics: TipsAudioMetrics;
  video_metrics: TipsVideoMetrics;
}

export interface TipsBehaviorMetricsOutput {
  dataset_id: string;
  segment_count: number;
  segments: TipsBehaviorSegment[];
  communication_analysis?: TipsCommunicationAnalysis;
  visual_analysis?: TipsVisualAnalysis;
}

export interface TipsCommunicationAnalysis {
  word_count: number;
  duration_seconds: number;
  speech_rate_wpm: number;
  filler_word_count: number;
  filler_rate_per_minute: number;
  pause_count: number;
  pause_seconds: number;
  delivery_score: number;
}

export interface TipsVisualAnalysis {
  face_presence_score: number;
  eye_contact_score: number;
  posture_score: number;
  body_language_score: number;
  gaze_variance: number;
  head_motion_mean: number;
}

// ─── Aggregated container ─────────────────────────────────────────────────

/**
 * Normalised in-memory representation of all four TIPS output files
 * (excluding raw audio features and video frames, which are pre-aggregated).
 */
export interface TipsData {
  qaPairs: TipsQAPairsOutput;
  relevanceScores: TipsRelevanceScoresOutput;
  timeline: TipsTimelineOutput;
  behaviorMetrics: TipsBehaviorMetricsOutput;
}

/** Convenience accessor — extracts only the checkpoint entries (Q1–Qn) */
export type TipsCheckpointView = TipsCheckpointEntry & { source_index: number };
