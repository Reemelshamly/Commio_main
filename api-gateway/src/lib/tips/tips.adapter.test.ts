/* eslint-disable no-console */
/**
 *
 * Run with:  npx tsx src/lib/tips/tips.adapter.test.ts
 *
 * Uses the REAL TIPS output files in ../../backend_TIPS/backend/output/
 * and asserts structural + semantic correctness of the adapter output.
 */

import * as fs from 'fs';
import * as path from 'path';
import { parseTipsJsonl, buildTipsData, splitTimeline } from './index';
import {
  mapTipsToQuestionResults,
  mapTipsToTimelineEvents,
  mapTipsToKpis,
  mapTipsToSummaryResponse,
  mapTipsToOverallScore,
} from './mapper';
import type {
  TipsQAPairsOutput,
  TipsBehaviorMetricsOutput,
  TipsRelevanceScore,
  TipsTimelineEntry,
} from './types';

const OUTPUT_DIR = path.resolve(__dirname, '../../../../backend_TIPS/backend/output');

interface TestResult {
  name: string;
  passed: boolean;
  detail?: string;
}

const results: TestResult[] = [];

function assert(condition: boolean, name: string, detail?: string): void {
  results.push({ name, passed: condition, detail });
}

function assertEqual<T>(actual: T, expected: T, name: string, detail?: string): void {
  const passed = actual === expected || JSON.stringify(actual) === JSON.stringify(expected);
  results.push({
    name,
    passed,
    detail: detail || `expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`,
  });
}

// ─── Load real TIPS output ────────────────────────────────────────────────

const qaRaw: TipsQAPairsOutput = JSON.parse(
  fs.readFileSync(path.join(OUTPUT_DIR, 'qa_pairs.json'), 'utf-8')
);
const relevanceRaw = parseTipsJsonl<TipsRelevanceScore>(
  fs.readFileSync(path.join(OUTPUT_DIR, 'relevance_scores.json'), 'utf-8')
);
const timelineRaw = parseTipsJsonl<TipsTimelineEntry>(
  fs.readFileSync(path.join(OUTPUT_DIR, 'candidate_score_timeline.json'), 'utf-8')
);
const behaviorRaw: TipsBehaviorMetricsOutput = JSON.parse(
  fs.readFileSync(path.join(OUTPUT_DIR, 'candidate_behavior_metrics.json'), 'utf-8')
);

const tipsData = buildTipsData({
  qaPairs: qaRaw,
  relevanceScores: relevanceRaw,
  timeline: timelineRaw,
  behaviorMetrics: behaviorRaw,
});

// ─── Run assertions ───────────────────────────────────────────────────────

// 1. QA pairs parsed correctly
assertEqual(tipsData.qaPairs.qa_pairs.length, 17, 'qa_pairs count is 17');
assertEqual(tipsData.qaPairs.qa_pairs[0].question_id, 'Q1', 'first QA is Q1');
assertEqual(tipsData.qaPairs.qa_pairs[16].question_id, 'Q17', 'last QA is Q17');
assert(
  tipsData.qaPairs.qa_pairs[0].answer.segment_ids.length === 0,
  'segment_ids is always empty array'
);

// 2. Relevance scores parsed (JSONL → array)
assertEqual(tipsData.relevanceScores.length, 17, 'relevance_scores count is 17');
assertEqual(tipsData.relevanceScores[0].qa_id, 'Q1', 'first relevance is Q1');
assertEqual(tipsData.relevanceScores[16].qa_id, 'Q17', 'last relevance is Q17');

// 3. Timeline parsed
const { checkpoints, finalVerdict } = splitTimeline(timelineRaw);
assertEqual(checkpoints.length, 17, 'timeline has 17 checkpoint entries');
assert(finalVerdict !== undefined, 'timeline has final verdict');
assertEqual(finalVerdict?.verdict, 'HIRE', 'final verdict is HIRE');
assertEqual(finalVerdict?.confidence, 'MEDIUM', 'final verdict confidence is MEDIUM');

// 4. Overall score preserved (0.4 → 4/10)
assertEqual(
  mapTipsToOverallScore(tipsData),
  4,
  'overall_score preserved from final verdict (0.4 → 4)'
);

// 5. Question results mapping
const questionResults = mapTipsToQuestionResults(tipsData);
assertEqual(questionResults.length, 17, 'QuestionResults count is 17');
assertEqual(questionResults[0].id, 'Q1', 'first QuestionResult id is Q1');
assertEqual(questionResults[16].id, 'Q17', 'last QuestionResult id is Q17');

// Q1 communication = communication_clarity 0.7 → 7
assertEqual(questionResults[0].communicationScore, 7, 'Q1 communicationScore = 7 (0.7 * 10)');

// Q1 content = technical_depth 0.8 → 8
assertEqual(questionResults[0].contentScore, 8, 'Q1 contentScore = 8 (0.8 * 10)');

// Q1 techRel = relevance_score 0.8 → 8
assertEqual(questionResults[0].technicalRelevanceScore, 8, 'Q1 technicalRelevanceScore = 8');

// Q10 communication = communication_clarity 0.8 → 8
assertEqual(questionResults[9].communicationScore, 8, 'Q10 communicationScore = 8 (0.8 * 10)');

// Q10 techRel = relevance_score 0.8 → 8
assertEqual(questionResults[9].technicalRelevanceScore, 8, 'Q10 technicalRelevanceScore = 8');

// Q2 has relevance_score 0.8 → techRel 8
assertEqual(questionResults[1].technicalRelevanceScore, 8, 'Q2 technicalRelevanceScore = 8');

// Q7 has relevance_score 0.6 → techRel 6
assertEqual(
  questionResults[6].technicalRelevanceScore,
  6,
  'Q7 technicalRelevanceScore = 6 (0.6 * 10)'
);

// Q17 (Closing) category
assertEqual(questionResults[16].category, 'Closing', 'Q17 category = Closing');

// Q1 (Introduction) category
assertEqual(questionResults[0].category, 'Introduction', 'Q1 category = Introduction');

// Q3 (Technical) category
assertEqual(questionResults[2].category, 'Technical', 'Q3 category = Technical');

// Duration check for Q1 (answer 4.31 → 22.06 = ~18s)
assert(
  questionResults[0].durationSeconds >= 17 && questionResults[0].durationSeconds <= 18,
  'Q1 durationSeconds ≈ 18 (answer 4.31→22.06)',
  `got ${questionResults[0].durationSeconds}`
);

// timestampSeconds = Math.round(question_start_time)
assertEqual(questionResults[0].timestampSeconds, 0, 'Q1 timestampSeconds = 0 (start_time 0.0)');

// STAR breakdown present when checkpoint exists
assert(questionResults[0].starBreakdown !== undefined, 'Q1 has starBreakdown (checkpoint exists)');
assert(
  questionResults[0].starBreakdown?.situation === true,
  'Q1 situation=true (prod_exp 0.9 >= 0.5)'
);
assert(
  questionResults[0].starBreakdown?.result === true,
  'Q1 result=true (comm_clarity 0.7 >= 0.5)'
);

// Q17 has low competency scores → starBreakdown may have false values
assert(questionResults[16].starBreakdown !== undefined, 'Q17 has starBreakdown');

// 6. Timeline events
const timelineEvents = mapTipsToTimelineEvents(tipsData);
assert(timelineEvents.length > 0, 'timeline events generated (non-empty)');
assert(
  timelineEvents.some((e) => e.type === 'strong_answer'),
  'has at least one strong_answer event'
);
assert(
  timelineEvents.some((e) => e.questionId === 'Q1'),
  'has event with questionId Q1'
);
assert(
  timelineEvents.some((e) => e.title.includes('Final Verdict')),
  'has final verdict summary event'
);

// 7. KPI scores
const kpis = mapTipsToKpis(tipsData);
assert(
  kpis.communication > 0 && kpis.communication <= 10,
  'KPI communication in [1,10]',
  JSON.stringify(kpis)
);
assert(kpis.body_language > 0 && kpis.body_language <= 10, 'KPI body_language in [1,10]');
assert(kpis.content > 0 && kpis.content <= 10, 'KPI content in [1,10]');
assert(kpis.structure > 0 && kpis.structure <= 10, 'KPI structure in [1,10]');
assert(kpis.presence > 0 && kpis.presence <= 10, 'KPI presence in [1,10]');
assert(
  kpis.technical_relevance > 0 && kpis.technical_relevance <= 10,
  'KPI technical_relevance in [1,10]'
);

// 8. Full summary response
const summary = mapTipsToSummaryResponse(tipsData);
assertEqual(summary.overall_score, 4, 'summary overall_score = 4');
assert(summary.kpi_scores.communication > 0, 'summary has kpi_scores.communication');
assert(summary.summary.includes('HIRE'), 'summary contains HIRE verdict');
assert(summary.strengths.length > 0, 'summary has strengths');
assert(
  summary.questions_analysis !== undefined && summary.questions_analysis.length === 17,
  'summary has 17 questions_analysis'
);

// 9. Interval overlap correctness
import { getBehaviorSegmentsForAnswer } from './scoring';
const q1Segments = getBehaviorSegmentsForAnswer(
  tipsData.behaviorMetrics.segments,
  tipsData.qaPairs.qa_pairs[0].answer.start_time,
  tipsData.qaPairs.qa_pairs[0].answer.end_time
);
assert(q1Segments.length > 0, 'Q1 answer has overlapping behavior segments');
assert(q1Segments[0].start_time >= 0, 'segment start_times are non-negative');

// 10. Relevance score normalization: 0.6 → 6, 0.8 → 8
const q7rel = tipsData.relevanceScores.find((r) => r.qa_id === 'Q7');
assert(
  q7rel !== undefined && q7rel.relevance_score === 0.6,
  'Q7 relevance_score is 0.6 in raw data'
);
const q1rel = tipsData.relevanceScores.find((r) => r.qa_id === 'Q1');
assert(
  q1rel !== undefined && q1rel.relevance_score === 0.8,
  'Q1 relevance_score is 0.8 in raw data'
);

// ─── Report ───────────────────────────────────────────────────────────────

const passed = results.filter((r) => r.passed).length;
const failed = results.filter((r) => !r.passed).length;

console.log('\n========================================');
console.log('  TIPS Adapter Validation Results');
console.log('========================================');
console.log(`Total: ${results.length}  |  Passed: ${passed}  |  Failed: ${failed}`);
console.log('');

if (failed > 0) {
  console.log('--- Failures ---');
  results
    .filter((r) => !r.passed)
    .forEach((r) => {
      console.log(`  ✗ ${r.name}`);
      if (r.detail) console.log(`    ${r.detail}`);
    });
  console.log('');
}

// Print sample output for manual inspection
console.log('--- Sample QuestionResult (Q1) ---');
console.log(JSON.stringify(questionResults[0], null, 2));
console.log('\n--- Sample QuestionResult (Q10 — strongest competencies) ---');
console.log(JSON.stringify(questionResults[9], null, 2));
console.log('\n--- KPI Scores ---');
console.log(JSON.stringify(kpis, null, 2));
console.log('\n--- Timeline Events (first 5) ---');
console.log(JSON.stringify(timelineEvents.slice(0, 5), null, 2));
console.log('\n--- Sample TimelineEvent (strong) ---');
const strong = timelineEvents.find((e) => e.type === 'strong_answer');
if (strong) console.log(JSON.stringify(strong, null, 2));
console.log('\n--- Final Verdict Event ---');
const verdictEvent = timelineEvents.find((e) => e.title.includes('Final Verdict'));
if (verdictEvent) console.log(JSON.stringify(verdictEvent, null, 2));

if (failed > 0) {
  process.exit(1);
}
