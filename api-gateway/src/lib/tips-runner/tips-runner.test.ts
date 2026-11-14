/**
 * Integration tests for the TIPS runner + API endpoint layer.
 *
 * Run with:  npx tsx src/lib/tips-runner/tips-runner.test.ts
 *
 * Tests validate:
 *   - Loading existing TIPS output → adapter → Commio response
 *   - Session state management (idempotency, states)
 *   - Error handling (missing files, malformed JSONL)
 *   - TIPS pipeline execution (if Python + deps are available)
 */

/* eslint-disable no-console */

import * as path from 'path';
import { mkdirSync, writeFileSync, rmSync } from 'fs';

import {
  getSessionState,
  createSession,
  saveSessionState,
  markProcessing,
  markCompleted,
  markFailed,
  isSessionInProgress,
  markSessionInProgress,
  clearSessionInProgress,
  deleteSession,
} from './session-store';
import { loadTipsData, TipsRunnerError } from './runner';
import { parseTipsJsonl } from '@/lib/tips';
import {
  mapTipsToQuestionResults,
  mapTipsToTimelineEvents,
  mapTipsToKpis,
  mapTipsToOverallScore,
  mapTipsToSummaryResponse,
} from '@/lib/tips/mapper';
import type {
  TipsTimelineEntry,
  TipsFinalVerdict,
  TipsCheckpointEntry,
  TipsQAPair,
} from '@/lib/tips/types';
import type { TimelineEvent } from '@/app/interview-session/types';
import { ERROR_CODES } from './types';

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

// ─── Setup: test output directory ─────────────────────────────────────────

const TEST_CACHE_DIR = path.resolve(__dirname, '../../../.tips-cache-test');
const TEST_OUTPUT_DIR = path.resolve(__dirname, '../../../../backend_TIPS/backend/output');

// ─── Test 1: Load existing TIPS output → adapter → Commio response ────────

async function testLoadExistingOutput(): Promise<void> {
  console.info('  Loading TIPS output from:', TEST_OUTPUT_DIR);

  const tipsData = await loadTipsData(TEST_OUTPUT_DIR);

  assertEqual(tipsData.qaPairs.qa_pairs.length, 17, 'loadTipsData: 17 QA pairs');
  assertEqual(tipsData.qaPairs.qa_pairs[0].question_id, 'Q1', 'loadTipsData: first QA is Q1');
  assertEqual(tipsData.qaPairs.qa_pairs[16].question_id, 'Q17', 'loadTipsData: last QA is Q17');

  assertEqual(tipsData.relevanceScores.length, 17, 'loadTipsData: 17 relevance scores');
  assertEqual(tipsData.relevanceScores[0].qa_id, 'Q1', 'loadTipsData: first relevance Q1');
  assertEqual(tipsData.relevanceScores[6].relevance_score, 0.6, 'loadTipsData: Q7 relevance 0.6');

  const checkpoints = tipsData.timeline.filter(
    (e: TipsTimelineEntry): e is { checkpoint_entry: TipsCheckpointEntry } =>
      'checkpoint_entry' in e
  );
  const finalVerdict = tipsData.timeline.find((e: TipsTimelineEntry) => 'final_verdict' in e);
  assertEqual(checkpoints.length, 17, 'loadTipsData: 17 checkpoint entries');
  assert(finalVerdict !== undefined, 'loadTipsData: has final verdict');

  assertEqual(tipsData.behaviorMetrics.segments.length, 214, 'loadTipsData: 214 behavior segments');

  const questionResults = mapTipsToQuestionResults(tipsData);
  const grammarTestData = {
    ...tipsData,
    relevanceScores: tipsData.relevanceScores.map((score, index) =>
      index === 0
        ? {
            ...score,
            grammar_feedback: {
              summary: 'The answer is clear; one phrase can be more grammatical.',
              corrections: [
                {
                  original: 'I have work on the project',
                  suggestion: 'I worked on the project',
                  explanation: 'Use the past tense for a completed project.',
                },
              ],
              polished_answer: 'I worked on the project and improved its reliability.',
            },
          }
        : score
    ),
  };
  const questionWithGrammarFeedback = mapTipsToQuestionResults(grammarTestData)[0];
  const timelineEvents = mapTipsToTimelineEvents(tipsData);
  const kpis = mapTipsToKpis(tipsData);
  const overallScore = mapTipsToOverallScore(tipsData);
  const summary = mapTipsToSummaryResponse(tipsData);

  assertEqual(questionResults.length, 17, 'mapTipsToQuestionResults: 17 results');
  assertEqual(questionResults[0].id, 'Q1', 'Q1 id preserved');
  assertEqual(questionResults[16].id, 'Q17', 'Q17 id preserved');
  assertEqual(questionResults[0].category, 'Introduction', 'Q1 category = Introduction');
  assertEqual(questionResults[16].category, 'Closing', 'Q17 category = Closing');
  assertEqual(
    questionWithGrammarFeedback.grammarFeedback?.corrections[0].suggestion,
    'I worked on the project',
    'grammar feedback suggestions map to question results'
  );
  assertEqual(
    questionWithGrammarFeedback.grammarFeedback?.polishedAnswer,
    'I worked on the project and improved its reliability.',
    'polished answer maps to question results'
  );
  assertEqual(questionResults[9].technicalRelevanceScore, 8, 'Q10 tech relevance = 8 (0.8 -> 8)');
  assertEqual(questionResults[6].technicalRelevanceScore, 6, 'Q7 tech relevance = 6 (0.6 -> 6)');
  assertEqual(overallScore, 4, 'overall_score = 4 (0.4 -> 4, preserved)');
  assert(
    summary.questions_analysis !== undefined && summary.questions_analysis.length === 17,
    'summary has 17 questions'
  );

  assert(kpis.communication >= 0 && kpis.communication <= 10, 'KPI communication in [0,10]');
  assert(kpis.body_language >= 0 && kpis.body_language <= 10, 'KPI body_language in [0,10]');
  assert(kpis.content >= 0 && kpis.content <= 10, 'KPI content in [0,10]');
  assert(kpis.structure >= 0 && kpis.structure <= 10, 'KPI structure in [0,10]');
  assert(kpis.presence >= 0 && kpis.presence <= 10, 'KPI presence in [0,10]');
  assert(
    kpis.technical_relevance >= 0 && kpis.technical_relevance <= 10,
    'KPI technical_relevance in [0,10]'
  );

  assert(timelineEvents.length > 0, 'timeline events generated');
  assert(
    timelineEvents.some((e: TimelineEvent) => e.questionId === 'Q1'),
    'timeline has Q1 event'
  );
  assert(
    timelineEvents.some((e: TimelineEvent) => e.title.includes('Final Verdict')),
    'timeline has verdict event'
  );

  // Verify timeline is chronologically ordered (excluding verdict summary at 0:00)
  const nonVerdictEvents = timelineEvents.filter(
    (e: TimelineEvent) => !e.title.includes('Final Verdict')
  );
  let isOrdered = true;
  for (let i = 1; i < nonVerdictEvents.length; i++) {
    if (nonVerdictEvents[i].timestampSeconds < nonVerdictEvents[i - 1].timestampSeconds) {
      isOrdered = false;
      break;
    }
  }
  assert(isOrdered, 'timeline events chronologically ordered');

  // Verify Q1-Q17 preserved in order
  const ids = questionResults.map((q: { id: string }) => q.id);
  const expectedIds = [
    'Q1',
    'Q2',
    'Q3',
    'Q4',
    'Q5',
    'Q6',
    'Q7',
    'Q8',
    'Q9',
    'Q10',
    'Q11',
    'Q12',
    'Q13',
    'Q14',
    'Q15',
    'Q16',
    'Q17',
  ];
  assertEqual(JSON.stringify(ids), JSON.stringify(expectedIds), 'question results in Q1-Q17 order');
}

// ─── Test 2: Session state management ──────────────────────────────────────

async function testSessionState(): Promise<void> {
  const sessionId = 'test-session-' + Date.now();

  const state = await createSession(sessionId, '/fake/path.mp4');
  assertEqual(state.status, 'pending', 'session created as pending');
  assertEqual(state.sessionId, sessionId, 'session has correct ID');

  const retrieved = await getSessionState(sessionId);
  assert(retrieved !== null, 'session retrievable from disk');
  assertEqual(retrieved?.status, 'pending', 'retrieved session is pending');

  assert(!isSessionInProgress(sessionId), 'session not in progress initially');
  markSessionInProgress(sessionId);
  assert(isSessionInProgress(sessionId), 'session marked in-progress');
  clearSessionInProgress(sessionId);
  assert(!isSessionInProgress(sessionId), 'session cleared from in-progress');

  await markProcessing(sessionId);
  const processingState = await getSessionState(sessionId);
  assertEqual(processingState?.status, 'processing', 'session transitioned to processing');

  const fakeResult = { overall_score: 4, test: true };
  await markCompleted(sessionId, '/fake/output', fakeResult);
  const completedState = await getSessionState(sessionId);
  assertEqual(completedState?.status, 'completed', 'session transitioned to completed');
  assert(completedState?.resultPath !== undefined, 'completed session has result path');
  assert(completedState?.completedAt !== undefined, 'completed session has completion timestamp');

  await markFailed(sessionId, 'Test failure', 'Test details');
  const failedState = await getSessionState(sessionId);
  assertEqual(failedState?.status, 'failed', 'session transitioned to failed');
  assertEqual(failedState?.error, 'Test failure', 'failed session has error message');
  assertEqual(failedState?.errorDetails, 'Test details', 'failed session has error details');

  await saveSessionState({
    ...state,
    status: 'completed',
    resultPath: '/fake/result.json',
    completedAt: Date.now(),
  });
  const reRetrieved = await getSessionState(sessionId);
  assertEqual(reRetrieved?.status, 'completed', 'session stays completed on re-fetch');

  await deleteSession(sessionId);
  const deleted = await getSessionState(sessionId);
  assertEqual(deleted, null, 'session deleted from store');
}

// ─── Test 3: Error handling ──────────────────────────────────────────────

async function testErrorHandling(): Promise<void> {
  // Missing output directory
  try {
    await loadTipsData('/nonexistent/path/12345');
    assert(false, 'loadTipsData: throws on missing directory');
  } catch (e) {
    assert(
      e instanceof TipsRunnerError && e.code === ERROR_CODES.TIPS_OUTPUT_MISSING,
      'loadTipsData: throws TIPS_OUTPUT_MISSING on missing file'
    );
  }

  // Missing required output file (partial directory)
  const partialDir = path.join(TEST_CACHE_DIR, 'partial-output');
  mkdirSync(partialDir, { recursive: true });
  writeFileSync(path.join(partialDir, 'qa_pairs.json'), '{}');
  try {
    await loadTipsData(partialDir);
    assert(false, 'loadTipsData: throws on partial output');
  } catch (e) {
    assert(
      e instanceof TipsRunnerError && e.code === ERROR_CODES.TIPS_OUTPUT_MISSING,
      'loadTipsData: throws TIPS_OUTPUT_MISSING on partial output'
    );
  }

  // Malformed JSONL
  const malformedDir = path.join(TEST_CACHE_DIR, 'malformed-output');
  mkdirSync(malformedDir, { recursive: true });
  writeFileSync(path.join(malformedDir, 'qa_pairs.json'), '{}');
  writeFileSync(path.join(malformedDir, 'relevance_scores.json'), '{invalid json}\n{also invalid');
  writeFileSync(path.join(malformedDir, 'candidate_score_timeline.json'), '{"final_verdict":{}}');
  writeFileSync(
    path.join(malformedDir, 'candidate_behavior_metrics.json'),
    '{"dataset_id":"test","segment_count":0,"segments":[]}'
  );
  try {
    await loadTipsData(malformedDir);
    assert(false, 'loadTipsData: throws on malformed JSONL');
  } catch (e) {
    assert(
      e instanceof TipsRunnerError && e.code === ERROR_CODES.TIPS_PARSE_ERROR,
      'loadTipsData: throws TIPS_PARSE_ERROR on malformed JSONL'
    );
  }

  // Session not found
  const missingSession = await getSessionState('does-not-exist-' + Date.now());
  assertEqual(missingSession, null, 'getSessionState: null for non-existent session');

  // Cleanup
  rmSync(partialDir, { recursive: true, force: true });
  rmSync(malformedDir, { recursive: true, force: true });
}

// ─── Test 4: JSONL parsing edge cases ──────────────────────────────────────

function testJsonlParsing(): void {
  // Empty file
  assertEqual(parseTipsJsonl(''), [], 'parseTipsJsonl: empty string -> empty array');

  // Whitespace-only lines
  assertEqual(
    parseTipsJsonl('\n  \n\n'),
    [],
    'parseTipsJsonl: whitespace-only lines -> empty array'
  );

  // Multiple JSONL objects
  const lines = [
    JSON.stringify({ qa_id: 'Q1', relevance_score: 0.8 }),
    JSON.stringify({ qa_id: 'Q2', relevance_score: 0.6 }),
  ];
  const parsed = parseTipsJsonl(lines.join('\n'));
  assertEqual(parsed.length, 2, 'parseTipsJsonl: 2 lines -> 2 items');
  assertEqual((parsed[0] as { qa_id: string }).qa_id, 'Q1', 'parseTipsJsonl: first item parsed');

  // Timeline with mixed checkpoint + verdict
  const timeline = parseTipsJsonl<TipsTimelineEntry>(
    [
      JSON.stringify({
        checkpoint_entry: {
          checkpoint: 'Q1',
          question: 'test',
          relevance_score: 0.8,
          matched_keywords: [],
          competency_scores: {} as Record<string, unknown>,
          incremental_verdict: 'ok',
          reason: 'fine',
        },
      }),
      JSON.stringify({
        final_verdict: {
          verdict: 'HIRE',
          confidence: 'MEDIUM',
          overall_score: 0.4,
          reason: 'good',
        },
      }),
    ].join('\n')
  );

  assertEqual(timeline.length, 2, 'parseTipsJsonl: timeline has 2 entries');
  assert('checkpoint_entry' in timeline[0], 'timeline[0] is checkpoint_entry');
  assert('final_verdict' in timeline[1], 'timeline[1] is final_verdict');
}

// ─── Test 5: Full adapter pipeline with existing output ──────────────────

async function testFullAdapterPipeline(): Promise<void> {
  const tipsData = await loadTipsData(TEST_OUTPUT_DIR);
  const summary = mapTipsToSummaryResponse(tipsData);

  assert(summary.overall_score !== undefined, 'summary has overall_score');
  assert(summary.kpi_scores !== undefined, 'summary has kpi_scores');
  assert(summary.kpi_scores.communication > 0, 'summary kpi_scores.communication > 0');
  assert(summary.summary.length > 0, 'summary has non-empty summary text');
  assert(summary.strengths.length > 0, 'summary has strengths');
  assert(summary.improvements.length > 0, 'summary has improvements');
  assert(summary.coaching_recommendations.length > 0, 'summary has coaching recommendations');
  assert(
    summary.questions_analysis !== undefined && summary.questions_analysis.length === 17,
    'summary has 17 questions_analysis'
  );

  const finalVerdictEntry = tipsData.timeline.find(
    (e: TipsTimelineEntry): e is { final_verdict: TipsFinalVerdict } => 'final_verdict' in e
  );
  assert(finalVerdictEntry !== undefined, 'TIPS data has final verdict');
  assertEqual(finalVerdictEntry?.final_verdict.verdict, 'HIRE', 'TIPS verdict preserved as HIRE');
  assertEqual(
    finalVerdictEntry?.final_verdict.confidence,
    'MEDIUM',
    'TIPS confidence preserved as MEDIUM'
  );
  assertEqual(
    finalVerdictEntry?.final_verdict.overall_score,
    0.4,
    'TIPS overall_score preserved as 0.4 (raw)'
  );
  assertEqual(summary.overall_score, 4, 'Commio overall_score = 4 (0.4 * 10)');
}

// ─── Test 6: Verify TIPS data integrity ────────────────────────────────────

async function testTIPSDataIntegrity(): Promise<void> {
  const tipsData = await loadTipsData(TEST_OUTPUT_DIR);

  const qaPairs = tipsData.qaPairs.qa_pairs;
  const relevanceScores = tipsData.relevanceScores;
  const checkpoints = tipsData.timeline
    .filter(
      (e: TipsTimelineEntry): e is { checkpoint_entry: TipsCheckpointEntry } =>
        'checkpoint_entry' in e
    )
    .map((e) => e.checkpoint_entry);

  assertEqual(qaPairs.length, 17, 'data integrity: 17 QA pairs');
  assertEqual(relevanceScores.length, 17, 'data integrity: 17 relevance scores');
  assertEqual(checkpoints.length, 17, 'data integrity: 17 checkpoints');

  for (let i = 0; i < 17; i++) {
    const qid = qaPairs[i].question_id;
    assertEqual(relevanceScores[i].qa_id, qid, `data integrity: relevance[${i}].qa_id = ${qid}`);
    assertEqual(
      checkpoints[i].checkpoint,
      qid,
      `data integrity: checkpoint[${i}].checkpoint = ${qid}`
    );

    assertEqual(
      relevanceScores[i].relevance_score,
      checkpoints[i].relevance_score,
      `data integrity: relevance_score matches for ${qid}`
    );
  }

  const allEmpty = qaPairs.every((qa: TipsQAPair) => qa.answer.segment_ids.length === 0);
  assert(allEmpty, 'data integrity: all answer.segment_ids are empty arrays');

  assertEqual(
    tipsData.behaviorMetrics.segment_count,
    tipsData.behaviorMetrics.segments.length,
    'data integrity: segment_count matches actual segments length'
  );
}

// ─── Main ──────────────────────────────────────────────────────────────────

async function main(): Promise<void> {
  mkdirSync(TEST_CACHE_DIR, { recursive: true });
  mkdirSync(path.join(TEST_CACHE_DIR, 'sessions'), { recursive: true });
  mkdirSync(path.join(TEST_CACHE_DIR, 'results'), { recursive: true });

  console.log('\n========================================');
  console.log('  TIPS Runner Integration Tests');
  console.log('========================================\n');

  console.log('Running: Load existing TIPS output -> adapter -> Commio response');
  await testLoadExistingOutput();

  console.log('\nRunning: Session state management');
  await testSessionState();

  console.log('\nRunning: Error handling');
  await testErrorHandling();

  console.log('\nRunning: JSONL parsing edge cases');
  testJsonlParsing();

  console.log('\nRunning: Full adapter pipeline');
  await testFullAdapterPipeline();

  console.log('\nRunning: TIPS data integrity');
  await testTIPSDataIntegrity();

  const passed = results.filter((r) => r.passed).length;
  const failed = results.filter((r) => !r.passed).length;

  console.log('\n========================================');
  console.log(`  Results: ${passed} passed, ${failed} failed, ${results.length} total`);
  console.log('========================================');

  if (failed > 0) {
    console.log('\n--- Failures ---');
    results
      .filter((r) => !r.passed)
      .forEach((r) => {
        process.stderr.write(`  X ${r.name}`);
        if (r.detail) process.stderr.write(`\n    ${r.detail}`);
        process.stderr.write('\n');
      });
    process.exit(1);
  } else {
    console.log('\nAll tests passed!\n');
  }

  rmSync(TEST_CACHE_DIR, { recursive: true, force: true });
}

main().catch((err) => {
  console.error('Test runner error:', err);
  process.exit(1);
});
