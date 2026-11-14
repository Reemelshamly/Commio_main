/**
 * Type definitions for CV ↔ transcript coverage matching.
 *
 * Coverage answers one question the JD-side pipeline cannot: of the experience,
 * projects, and skills a candidate put on paper, which ones did they actually
 * talk about? Matching runs against the candidate's answers, never the
 * interviewer's questions, so an item only counts as discussed when the
 * candidate brought it up.
 */

export type CvItemKind =
  'experience' | 'project' | 'skill' | 'education' | 'certification' | 'achievement';

/** One CV line item before it is matched against the interview answers. */
export interface CvSourceItem {
  id: string;
  kind: CvItemKind;
  /** Short human label for the item (project name, employer, skill, …). */
  label: string;
  /** The full CV line the item was derived from. */
  detail: string;
}

export interface CvCoverageItem extends CvSourceItem {
  covered: boolean;
  /**
   * True when the item is written entirely in vocabulary every CV and every
   * interview in the field shares ("Machine Learning Fundamentals"). Such an
   * item cannot be judged either way and is reported as unjudged rather than
   * guessed at.
   */
  generic: boolean;
  /** 0–1 confidence that this item was discussed. */
  score: number;
  matched_terms: string[];
  /** The answer that discussed it, if any. */
  question_id: string | null;
  question: string | null;
  answer_start: number | null;
  answer_end: number | null;
  answer_excerpt: string | null;
}

export interface CvCoverageBreakdown {
  total: number;
  discussed: number;
}

export interface CvCoverage {
  session_id: string;
  /** False when the session has no CV text to match against. */
  available: boolean;
  reason?: string;
  coverage_ratio: number;
  items: CvCoverageItem[];
  summary: {
    /** Items with distinctive vocabulary — the ones coverage is measured over. */
    total: number;
    discussed: number;
    not_discussed: number;
    /** Items written only in shared field vocabulary, excluded from both counts. */
    not_judged: number;
    by_kind: Partial<Record<CvItemKind, CvCoverageBreakdown>>;
  };
}
