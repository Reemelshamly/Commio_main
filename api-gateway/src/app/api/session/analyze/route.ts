/**
 * POST /api/session/analyze
 *
 * Starts or retrieves TIPS analysis for an interview session.
 *
 * POST (start analysis):
 *   - If session is already "completed" → returns cached analysis immediately
 *   - If session is "processing" → returns { status: "processing" }
 *   - If session is "pending"/"failed" → starts TIPS in the background,
 *     returns { status: "processing" }
 *
 * GET (poll status):
 *   - Returns current session status and analysis if completed
 *
 * The TIPS pipeline is executed via execFile (async-safe, no event-loop blocking).
 * The request handler does not synchronously block — it starts the pipeline
 * as a background Promise and returns immediately.
 */

import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';
import { writeFile, stat, mkdir, readFile } from 'fs/promises';
import { join } from 'path';
import { execFile } from 'child_process';
import { promisify } from 'util';

import type { TipsFinalVerdict, TipsTimelineEntry, TipsData } from '@/lib/tips/types';
import {
  mapTipsToQuestionResults,
  mapTipsToTimelineEvents,
  mapTipsToKpis,
  mapTipsToSummaryResponse,
} from '@/lib/tips/mapper';
import {
  runTipsPipeline,
  loadTipsData,
  copyTipsOutputToSession,
  writeJobDescriptionFile,
  TipsRunnerError,
} from '@/lib/tips-runner/runner';
import { buildCvCoverage } from '@/lib/cv-coverage';
import type { CvCoverage } from '@/lib/cv-coverage/types';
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
} from '@/lib/tips-runner/session-store';
import {
  getRecordingPaths,
  TIPS_DEFAULT_OUTPUT_DIR,
  getSessionOutputDir,
  getSessionResultPath,
  getCvTextPath,
  getLiveTranscriptPath,
  getJdPath,
  DEFAULT_JD_TEXT,
} from '@/lib/tips-runner/paths';
import type {
  AnalysisResult,
  AnalysisResponse,
  StartAnalysisOptions,
} from '@/lib/tips-runner/types';
import { ERROR_CODES } from '@/lib/tips-runner/types';
import type { ErrorCode } from '@/lib/tips-runner/types';

const execFileP = promisify(execFile);

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

// ─── Response helpers ─────────────────────────────────────────────────────

function ok(sessionId: string, data: Partial<AnalysisResponse> = {}): NextResponse {
  return NextResponse.json({ sessionId, ...data }, { status: 200 });
}

function error(code: ErrorCode, message: string, status = 400): NextResponse {
  return NextResponse.json({ error: { code, message } }, { status });
}

// ─── Helpers ────────────────────────────────────────────────────────────────

async function checkRequiredFiles(dir: string, files: string[]): Promise<boolean> {
  for (const file of files) {
    try {
      await stat(join(dir, file));
    } catch {
      return false;
    }
  }
  return true;
}

// ─── Background task tracker ──────────────────────────────────────────────

const runningAnalyses = new Map<string, Promise<void>>();

/**
 * CV coverage artifact name. The recorded pipeline's `matching_cv` progress
 * stage is confirmed by this exact file, so it must stay in sync with the
 * backend stage table.
 */
const CV_COVERAGE_ARTIFACT = 'cv_coverage.json';

// ─── GET — poll session status ────────────────────────────────────────────

export async function GET(request: NextRequest): Promise<NextResponse> {
  const sessionId = request.nextUrl.searchParams.get('sessionId');

  if (!sessionId || sessionId.length < 1) {
    return error(ERROR_CODES.INVALID_REQUEST, 'sessionId parameter is required', 400);
  }

  try {
    const state = await getSessionState(sessionId);

    if (!state) {
      // The report can begin polling while the recording is still uploading.
      // Represent that expected gap as pending instead of surfacing a noisy
      // 404 in the browser console; callers still receive an explicit missing
      // marker and can apply their existing timeout.
      return ok(sessionId, { status: 'pending', sessionMissing: true });
    }

    if (state.status === 'completed' && state.resultPath) {
      try {
        let result = JSON.parse(await readFile(state.resultPath, 'utf-8')) as AnalysisResult;
        const emptyParsedCoverage =
          result.cv_coverage?.available === true && result.cv_coverage.items.length === 0;
        if ((!result.cv_coverage || emptyParsedCoverage) && state.outputDir) {
          await backfillCvCoverage(sessionId, state.outputDir, state.cvPath, state.resultPath);
          result = JSON.parse(await readFile(state.resultPath, 'utf-8')) as AnalysisResult;
        }
        return ok(sessionId, { status: 'completed', analysis: result });
      } catch {
        // Result cache may be stale; reload from TIPS output
      }
    }

    if (state.status === 'failed') {
      return ok(sessionId, {
        status: 'failed',
        error: {
          code: ERROR_CODES.TIPS_PROCESS_FAILED,
          message: state.error || 'Analysis failed.',
        },
      });
    }

    if (state.status === 'processing' && !isSessionInProgress(sessionId)) {
      const message =
        'Analysis was interrupted before it completed. Retry the analysis to continue.';
      await markFailed(sessionId, message);
      return ok(sessionId, {
        status: 'failed',
        error: { code: ERROR_CODES.TIPS_PROCESS_FAILED, message },
      });
    }

    return ok(sessionId, { status: state.status });
  } catch (err) {
    console.error(`[analyze GET] unexpected error for session ${sessionId}:`, err);
    return error(ERROR_CODES.INVALID_REQUEST, 'Failed to retrieve session state', 500);
  }
}

// ─── POST — start or retrieve analysis ────────────────────────────────────

export async function POST(request: NextRequest): Promise<NextResponse> {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return error(ERROR_CODES.INVALID_REQUEST, 'Invalid JSON body', 400);
  }

  const req = body as Record<string, unknown>;
  const sessionId = typeof req.sessionId === 'string' ? req.sessionId : undefined;

  if (!sessionId) {
    return error(ERROR_CODES.INVALID_REQUEST, 'sessionId is required', 400);
  }

  const opts: StartAnalysisOptions = {
    sessionId,
    recordingPath: typeof req.recordingPath === 'string' ? req.recordingPath : undefined,
    candidateAudioPath:
      typeof req.candidateAudioPath === 'string' ? req.candidateAudioPath : undefined,
    interviewerAudioPath:
      typeof req.interviewerAudioPath === 'string' ? req.interviewerAudioPath : undefined,
    jdPath: typeof req.jdPath === 'string' ? req.jdPath : undefined,
    cvPath: typeof req.cvPath === 'string' ? req.cvPath : undefined,
    transcriptPath: typeof req.transcriptPath === 'string' ? req.transcriptPath : undefined,
    outputDir: typeof req.outputDir === 'string' ? req.outputDir : undefined,
  };

  // ── 1. Check existing session state (idempotency) ──
  const existing = await getSessionState(sessionId);

  // Already completed → return cached result
  if (existing?.status === 'completed' && existing.resultPath) {
    try {
      let result = JSON.parse(await readFile(existing.resultPath, 'utf-8')) as AnalysisResult;
      // A session analysed before CV matching existed has a report with no
      // coverage. Filling it in here — rather than re-running TIPS — is what
      // lets an already-stalled recorded session finish.
      const emptyParsedCoverage =
        result.cv_coverage?.available === true && result.cv_coverage.items.length === 0;
      if ((!result.cv_coverage || emptyParsedCoverage) && existing.outputDir) {
        await backfillCvCoverage(
          sessionId,
          existing.outputDir,
          opts.cvPath ?? existing.cvPath,
          existing.resultPath
        );
        result = JSON.parse(await readFile(existing.resultPath, 'utf-8')) as AnalysisResult;
      }
      return ok(sessionId, { status: 'completed', analysis: result });
    } catch {
      // Cache miss — reload from TIPS output dir
    }
  }

  // Already processing (in-memory or file) → don't start again
  // Persisted "processing" can outlive a restarted Next.js dev server. Only
  // the in-memory marker proves that this server process still owns the job.
  if (isSessionInProgress(sessionId)) {
    return ok(sessionId, { status: 'processing' });
  }

  // Create or update session
  if (!existing) {
    await createSession(sessionId, opts.recordingPath);
  } else {
    await saveSessionState({
      ...existing,
      recordingPath: opts.recordingPath || existing.recordingPath,
      candidateAudioPath: opts.candidateAudioPath || existing.candidateAudioPath,
      interviewerAudioPath: opts.interviewerAudioPath || existing.interviewerAudioPath,
      jdPath: opts.jdPath || existing.jdPath,
      cvPath: opts.cvPath || existing.cvPath,
      transcriptPath: opts.transcriptPath || existing.transcriptPath,
    });
  }

  const recordingPaths = getRecordingPaths(sessionId);

  // Only fall back to the live transcript path when the file actually exists.
  // Recorded sessions have real interviewer audio that TIPS can transcribe
  // directly; passing a path to a non-existent live_transcript.json makes
  // main_1.py abort with a file-not-found error before doing any work.
  const liveTranscriptPath = getLiveTranscriptPath(sessionId);
  let resolvedTranscriptPath: string | undefined;
  try {
    await stat(liveTranscriptPath);
    resolvedTranscriptPath = liveTranscriptPath;
  } catch {
    resolvedTranscriptPath = undefined;
  }

  const analysisOpts: StartAnalysisOptions = {
    ...opts,
    recordingPath: opts.recordingPath ?? existing?.recordingPath ?? recordingPaths.video,
    candidateAudioPath:
      opts.candidateAudioPath ?? existing?.candidateAudioPath ?? recordingPaths.candidateAudio,
    interviewerAudioPath:
      opts.interviewerAudioPath ??
      existing?.interviewerAudioPath ??
      recordingPaths.interviewerAudio,
    jdPath: opts.jdPath ?? existing?.jdPath ?? getJdPath(sessionId),
    cvPath: opts.cvPath ?? existing?.cvPath ?? getCvTextPath(sessionId),
    transcriptPath: opts.transcriptPath ?? existing?.transcriptPath ?? resolvedTranscriptPath,
  };

  // ── 2. Start analysis as a background Promise (NOT awaited) ──
  markSessionInProgress(sessionId);

  const analysisPromise = startAnalysis(sessionId, analysisOpts).finally(() => {
    clearSessionInProgress(sessionId);
    runningAnalyses.delete(sessionId);
  });

  runningAnalyses.set(sessionId, analysisPromise);

  return ok(sessionId, { status: 'processing' });
}

// ─── Background analysis ──────────────────────────────────────────────────

/**
 * Match the session CV against the candidate's answers and persist it.
 *
 * The artifact is written even when there is nothing to match (no CV, no
 * answers, or a matcher failure): the recorded progress chain advances on the
 * file's existence, so a missing CV must not leave the session parked on the
 * CV-matching stage forever. It also must not fail the whole analysis — a
 * missing CV is a fact about the session, not a pipeline error.
 */
async function writeCvCoverage(
  sessionId: string,
  outputDir: string,
  cvPath: string | undefined,
  tipsData: TipsData
): Promise<CvCoverage> {
  let cvText: string | undefined;
  if (cvPath) {
    cvText = await readFile(cvPath, 'utf-8').catch(() => undefined);
  }

  let coverage: CvCoverage;
  try {
    coverage = buildCvCoverage(sessionId, cvText, tipsData.qaPairs.qa_pairs);
  } catch (err) {
    console.error(`[analyze] CV coverage failed for session ${sessionId}:`, err);
    coverage = buildCvCoverage(sessionId, null, []);
  }

  try {
    await mkdir(outputDir, { recursive: true });
    await writeFile(
      join(outputDir, CV_COVERAGE_ARTIFACT),
      JSON.stringify(coverage, null, 2),
      'utf-8'
    );
  } catch (err) {
    console.error(`[analyze] Could not write CV coverage for session ${sessionId}:`, err);
  }
  return coverage;
}

/**
 * Add or repair CV coverage on an analysis that already completed.
 *
 * Runs the matcher against the already-written TIPS output and patches the
 * cached report. Failures are logged and swallowed: coverage is missing data,
 * not a reason to fail a session that already produced a report.
 */
async function backfillCvCoverage(
  sessionId: string,
  outputDir: string,
  cvPath: string | undefined,
  resultPath: string
): Promise<void> {
  try {
    const tipsData = await loadTipsData(outputDir);
    const coverage = await writeCvCoverage(sessionId, outputDir, cvPath, tipsData);
    const result = JSON.parse(await readFile(resultPath, 'utf-8')) as AnalysisResult;
    if (
      result.cv_coverage &&
      (!result.cv_coverage.available || result.cv_coverage.items.length > 0)
    ) {
      return;
    }
    await writeFile(
      resultPath,
      JSON.stringify({ ...result, cv_coverage: coverage }, null, 2),
      'utf-8'
    );
    console.info(`[analyze] Backfilled CV coverage for session ${sessionId}`);
  } catch (err) {
    console.error(`[analyze] CV coverage backfill failed for session ${sessionId}:`, err);
  }
}

async function startAnalysis(sessionId: string, opts: StartAnalysisOptions): Promise<void> {
  try {
    await markProcessing(sessionId);

    // ── Locate or run TIPS ──
    let outputDir: string;
    // Prefer the transcript saved with the session over one passed this call:
    // the upload route writes it, and a report must analyse the conversation
    // that was actually recorded rather than an empty one.
    let transcriptPath = opts.transcriptPath ?? (await getSessionState(sessionId))?.transcriptPath;

    // Guard against a stale or non-existent transcript path. A recorded session
    // has real interviewer audio that TIPS can transcribe directly; if the
    // resolved transcript file is missing, fall back to that path instead of
    // passing a broken --transcript that makes main_1.py abort immediately.
    if (transcriptPath) {
      try {
        await stat(transcriptPath);
      } catch {
        console.warn(
          `[analyze] Transcript file not found at ${transcriptPath}, falling back to the interviewer audio track`
        );
        transcriptPath = undefined;
      }
    }
    const cvPath = opts.cvPath ?? (await getSessionState(sessionId))?.cvPath;

    if (opts.outputDir) {
      outputDir = opts.outputDir;
    } else if (opts.recordingPath && opts.candidateAudioPath && opts.jdPath) {
      // Ensure interviewer audio exists
      let interviewerAudio = opts.interviewerAudioPath;
      if (!interviewerAudio) {
        interviewerAudio = await createSilentAudio(getRecordingPaths(sessionId).interviewerAudio);
      }

      // Ensure JD file exists
      let jdPath = opts.jdPath;
      if (!jdPath) {
        jdPath = await writeJobDescriptionFile(sessionId, DEFAULT_JD_TEXT);
      }

      // Only this session's own output counts as a cache hit. TIPS writes into
      // one shared output directory, so treating that directory as the cache
      // handed every new session the previous candidate's questions, scores,
      // and verdict.
      const requiredOutputFiles = [
        'qa_pairs.json',
        'relevance_scores.json',
        'candidate_score_timeline.json',
        'candidate_behavior_metrics.json',
      ];
      const sessionOutputDir = getSessionOutputDir(sessionId);
      const hasExistingOutput = await checkRequiredFiles(sessionOutputDir, requiredOutputFiles);

      if (hasExistingOutput) {
        console.info(
          '[analyze] Session %s already has TIPS output, skipping the re-run',
          sessionId
        );
        outputDir = sessionOutputDir;
      } else {
        // Run the full TIPS pipeline
        await runTipsPipeline({
          videoPath: opts.recordingPath,
          candidateAudioPath: opts.candidateAudioPath,
          interviewerAudioPath: interviewerAudio,
          jdPath,
          transcriptPath,
        });

        outputDir = await copyTipsOutputToSession(sessionId);
        await mkdir(outputDir, { recursive: true });
      }
    } else {
      // Try default TIPS output directory
      try {
        await stat(TIPS_DEFAULT_OUTPUT_DIR);
        outputDir = await copyTipsOutputToSession(sessionId);
        await mkdir(outputDir, { recursive: true });
      } catch {
        throw new TipsRunnerError(
          ERROR_CODES.TIPS_OUTPUT_MISSING,
          'No recording provided and no existing TIPS output found. Upload a recording first or provide outputDir.'
        );
      }
    }

    // ── Load TIPS data ──
    const tipsData = await loadTipsData(outputDir);

    // ── Match the CV against what the candidate actually said ──
    // TIPS never receives the CV, so this is the only place that knows which CV
    // items were discussed. It is written as its own artifact: the recorded
    // progress stage for CV matching reads exactly this file.
    const cvCoverage = await writeCvCoverage(sessionId, outputDir, cvPath, tipsData);

    const finalVerdictEntry = tipsData.timeline.find(
      (e: TipsTimelineEntry): e is { final_verdict: TipsFinalVerdict } => 'final_verdict' in e
    );
    const tipsVerdict = finalVerdictEntry?.final_verdict;

    // ── Run adapter (TIPS data → Commio models) ──
    const summaryResponse = mapTipsToSummaryResponse(tipsData);

    const analysis: AnalysisResult = {
      // No overall score: a single number hides the evidence behind it, and
      // the report shows the verdict, the per-question scores, the KPIs, and
      // which CV items were discussed instead.
      tips_verdict: tipsVerdict
        ? {
            verdict: tipsVerdict.verdict,
            confidence: tipsVerdict.confidence,
            reason: tipsVerdict.reason,
          }
        : {
            verdict: 'UNKNOWN',
            confidence: 'UNKNOWN',
            reason: 'No final verdict found.',
          },
      kpi_scores: mapTipsToKpis(tipsData),
      question_results: mapTipsToQuestionResults(tipsData),
      timeline_events: mapTipsToTimelineEvents(tipsData),
      summary: summaryResponse.summary,
      strengths: summaryResponse.strengths,
      improvements: summaryResponse.improvements,
      coaching_recommendations: summaryResponse.coaching_recommendations,
      cv_coverage: cvCoverage,
    };

    // Persist result
    const resultPath = getSessionResultPath(sessionId);
    await mkdir(join(resultPath, '..'), { recursive: true });
    await writeFile(resultPath, JSON.stringify(analysis, null, 2), 'utf-8');

    await markCompleted(sessionId, outputDir, analysis);
    console.info(`[analyze] Session ${sessionId} analysis completed`);
  } catch (err) {
    const tipsError =
      err instanceof TipsRunnerError
        ? err
        : new TipsRunnerError(
            ERROR_CODES.TIPS_PROCESS_FAILED,
            'Unexpected error during TIPS analysis',
            err instanceof Error ? err.message : String(err)
          );

    console.error(`[analyze] Session ${sessionId} failed:`, tipsError.message, tipsError.details);
    await markFailed(sessionId, tipsError.message, tipsError.details);
  }
}

// ─── Utility: silent audio + minimal WAV ──────────────────────────────────

async function createSilentAudio(outputPath: string, durationSec = 1): Promise<string> {
  await mkdir(join(outputPath, '..'), { recursive: true });

  try {
    await execFileP('ffmpeg', [
      '-y',
      '-f',
      'lavfi',
      '-i',
      'anullsrc=channel_layout=mono:sample_rate=16000',
      '-t',
      String(durationSec),
      '-acodec',
      'pcm_s16le',
      '-ar',
      '16000',
      '-ac',
      '1',
      outputPath,
    ]);
    return outputPath;
  } catch {
    console.warn('[analyze] ffmpeg unavailable, writing minimal WAV');
    await writeMinimalWav(outputPath, durationSec);
    return outputPath;
  }
}

async function writeMinimalWav(outputPath: string, durationSec: number): Promise<void> {
  const sampleRate = 16000;
  const numSamples = sampleRate * durationSec;
  const dataSize = numSamples * 2;
  const buffer = Buffer.alloc(44 + dataSize);

  buffer.write('RIFF', 0);
  buffer.writeUInt32LE(36 + dataSize, 4);
  buffer.write('WAVE', 8);
  buffer.write('fmt ', 12);
  buffer.writeUInt32LE(16, 16);
  buffer.writeUInt16LE(1, 20);
  buffer.writeUInt16LE(1, 22);
  buffer.writeUInt32LE(sampleRate, 24);
  buffer.writeUInt32LE(sampleRate * 2, 28);
  buffer.writeUInt16LE(2, 32);
  buffer.writeUInt16LE(16, 34);
  buffer.write('data', 36);
  buffer.writeUInt32LE(dataSize, 40);

  await writeFile(outputPath, buffer);
}
