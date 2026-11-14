/**
 * Barrel exports for the backend_TIPS → Commio adapter layer.
 */

export * from './types';
export * from './scoring';
export * from './mapper';

import type { TipsData } from './types';
import type { TipsCheckpointEntry, TipsFinalVerdict, TipsRelevanceScore } from './types';

/**
 * Parse a JSON Lines string (one JSON object per line) into an array.
 * TIPS writes `relevance_scores.json` and `candidate_score_timeline.json`
 * in JSONL format — each line is a separate JSON object.
 */
export function parseTipsJsonl<T>(content: string): T[] {
  return content
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line.length > 0)
    .map((line) => JSON.parse(line) as T);
}

/**
 * Split the JSONL timeline array into checkpoint entries and the final verdict.
 */
export function splitTimeline(timeline: TipsData['timeline']): {
  checkpoints: TipsCheckpointEntry[];
  finalVerdict: TipsFinalVerdict | undefined;
} {
  const checkpoints: TipsCheckpointEntry[] = [];
  let finalVerdict: TipsFinalVerdict | undefined;

  for (const entry of timeline) {
    if ('checkpoint_entry' in entry) {
      checkpoints.push(entry.checkpoint_entry);
    } else if ('final_verdict' in entry) {
      finalVerdict = entry.final_verdict;
    }
  }

  return { checkpoints, finalVerdict };
}

/**
 * Look up a relevance score entry by question ID (e.g. "Q1").
 */
export function findRelevanceScore(
  relevanceScores: TipsRelevanceScore[],
  questionId: string
): TipsRelevanceScore | undefined {
  return relevanceScores.find((r) => r.qa_id === questionId);
}

/**
 * Convenience: build a TipsData object from 4 already-parsed JSON values.
 * This is the primary entry point for consumers that already have the
 * raw objects in memory (e.g. loaded via fetch + JSON.parse).
 */
export function buildTipsData(parts: {
  qaPairs: TipsData['qaPairs'];
  relevanceScores: TipsData['relevanceScores'];
  timeline: TipsData['timeline'];
  behaviorMetrics: TipsData['behaviorMetrics'];
}): TipsData {
  return parts;
}
