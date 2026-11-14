import type { Job } from './types';

function normalize(text: string): string {
  return text
    .toLowerCase()
    .replace(/[^\w\s+#./-]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function tokenize(text: string): string[] {
  return normalize(text).split(/\s+/).filter(Boolean);
}

function termFreq(tokens: string[]): Map<string, number> {
  const map = new Map<string, number>();
  for (const t of tokens) {
    map.set(t, (map.get(t) || 0) + 1);
  }
  return map;
}

function cosineSimilarity(a: Map<string, number>, b: Map<string, number>): number {
  let dot = 0;
  let normA = 0;
  let normB = 0;
  for (const [term, count] of a) {
    normA += count * count;
    const bCount = b.get(term) || 0;
    dot += count * bCount;
  }
  for (const [, count] of b) {
    normB += count * count;
  }
  if (normA === 0 || normB === 0) return 0;
  return dot / (Math.sqrt(normA) * Math.sqrt(normB));
}

function coverageRatio(requirements: string[], cvText: string): number {
  const cvTokens = new Set(tokenize(cvText));
  let covered = 0;
  for (const req of requirements) {
    const terms = tokenize(req).filter((t) => t.length > 2);
    const matches = terms.filter((t) => cvTokens.has(t));
    if (terms.length > 0 && matches.length >= Math.max(1, Math.floor(terms.length / 2))) {
      covered += 1;
    }
  }
  return requirements.length === 0 ? 0 : covered / requirements.length;
}

interface AiScorerConfig {
  PASS_THRESHOLD: number;
  REVIEW_THRESHOLD: number;
}

const DEFAULT_CONFIG: AiScorerConfig = {
  PASS_THRESHOLD: 70,
  REVIEW_THRESHOLD: 50,
};

export interface CvFilterInput {
  cvText: string;
  cvFileName?: string;
}

export interface CvFilterOutputs {
  compatibilityScore: number;
  strengths: string[];
  gaps: string[];
  recommendation: 'pass' | 'review' | 'reject';
}

export function scoreCvCompatibility(
  input: CvFilterInput,
  job: Job,
  config: AiScorerConfig = DEFAULT_CONFIG
): CvFilterOutputs {
  const cvTokens = termFreq(tokenize(input.cvText || ''));
  const jdTokens = termFreq(tokenize(job.description));
  const requirements = job.requirements || [];

  const tfidfSim = cosineSimilarity(cvTokens, jdTokens);
  const reqCoverage = coverageRatio(requirements, input.cvText || '');

  let compatibilityScore = Math.round(
    tfidfSim * 55 + reqCoverage * 35 + Math.min(cvTokens.size / 200, 1) * 10
  );
  compatibilityScore = Math.max(0, Math.min(100, compatibilityScore));

  const strengths: string[] = [];
  const gaps: string[] = [];

  if (tfidfSim >= 0.4) {
    strengths.push('Strong semantic overlap with the job description');
  } else if (tfidfSim >= 0.2) {
    strengths.push('Partial alignment with the job description');
  } else {
    gaps.push('Limited overlap with the job description');
  }

  if (reqCoverage >= 0.75) {
    strengths.push('Candidate meets the majority of stated requirements');
  } else if (reqCoverage >= 0.4) {
    gaps.push('Several key requirements are missing from the CV');
  } else {
    gaps.push('Candidate does not satisfy core requirements');
  }

  if (job.evaluationCriteria?.length) {
    const topCriterion = job.evaluationCriteria[0];
    if (tfidfSim >= 0.3 && reqCoverage >= 0.5) {
      strengths.push(`Demonstrates background relevant to "${topCriterion.name}"`);
    } else {
      gaps.push(`Insufficient evidence for "${topCriterion.name}" criterion`);
    }
  }

  const recommendation: 'pass' | 'review' | 'reject' =
    compatibilityScore >= config.PASS_THRESHOLD
      ? 'pass'
      : compatibilityScore >= config.REVIEW_THRESHOLD
        ? 'review'
        : 'reject';

  return { compatibilityScore, strengths, gaps, recommendation };
}

export function filterApplications(
  cvInputs: CvFilterInput[],
  job: Job,
  config: AiScorerConfig = DEFAULT_CONFIG
): CvFilterOutputs[] {
  return cvInputs.map((input) => scoreCvCompatibility(input, job, config));
}

export function rankForInterview(
  results: { id: string; cvFilterResult: CvFilterOutputs }[],
  poolSize: number
): string[] {
  return [...results]
    .filter((r) => r.cvFilterResult.recommendation !== 'reject')
    .sort((a, b) => b.cvFilterResult.compatibilityScore - a.cvFilterResult.compatibilityScore)
    .slice(0, poolSize)
    .map((r) => r.id);
}
