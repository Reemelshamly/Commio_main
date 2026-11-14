/**
 * TIPS pipeline execution and output loading.
 *
 * The runner is responsible for:
 *   Commio session/input → execute backend_TIPS → locate generated outputs
 *
 * The adapter (src/lib/tips/) is responsible only for:
 *   TIPS data → Commio models
 */

import { readFile, writeFile, mkdir, stat, copyFile } from 'fs/promises';
import { join } from 'path';
import { parseTipsJsonl, buildTipsData } from '@/lib/tips';
import type {
  TipsData,
  TipsRelevanceScore,
  TipsTimelineEntry,
  TipsQAPairsOutput,
  TipsBehaviorMetricsOutput,
} from '@/lib/tips/types';
import {
  TIPS_DEFAULT_OUTPUT_DIR,
  TIPS_SERVER_URL,
  DEFAULT_JD_TEXT,
  getSessionOutputDir,
  getJdPath,
} from './paths';
import { ERROR_CODES } from './types';
import type { ErrorCode } from './types';

export interface RunTipsPipelineOptions {
  videoPath: string;
  candidateAudioPath: string;
  interviewerAudioPath: string;
  jdPath: string;
  /**
   * Live conversation transcript. When present, TIPS takes the interviewer's
   * questions from this file rather than transcribing the interviewer audio,
   * which for a live session is a silent placeholder.
   */
  transcriptPath?: string;
}

export interface ExecResult {
  stdout: string;
  stderr: string;
  code: number | null;
}

export class TipsRunnerError extends Error {
  constructor(
    public code: ErrorCode,
    message: string,
    public details?: string
  ) {
    super(message);
    this.name = 'TipsRunnerError';
  }
}

async function httpPostJson<T>(url: string, body: unknown, timeoutMs = 30 * 60_000): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: controller.signal,
    });
    if (!response.ok) {
      const payload = (await response.json().catch(() => ({}))) as {
        detail?: string;
        error?: string;
      };
      throw new TipsRunnerError(
        ERROR_CODES.TIPS_PROCESS_FAILED,
        payload.detail || payload.error || `TIPS server returned ${response.status}`
      );
    }
    return (await response.json()) as T;
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') {
      throw new TipsRunnerError(ERROR_CODES.TIPS_PROCESS_FAILED, 'TIPS pipeline timed out');
    }
    if (error instanceof TipsRunnerError) throw error;
    const message = error instanceof Error ? error.message : String(error);
    if (message.includes('ECONNREFUSED') || message.includes('fetch failed')) {
      throw new TipsRunnerError(
        ERROR_CODES.TIPS_NOT_AVAILABLE,
        `TIPS server is not reachable at ${TIPS_SERVER_URL}. Start it with: python backend-tips/backend/server.py`,
        message
      );
    }
    throw new TipsRunnerError(
      ERROR_CODES.TIPS_PROCESS_FAILED,
      `TIPS request failed: ${message}`,
      message
    );
  } finally {
    clearTimeout(timer);
  }
}

/**
 * Execute the backend_TIPS pipeline via the persistent FastAPI server.
 *
 * The server loads Whisper once at startup and reuses it across calls.
 *
 * @throws {TipsRunnerError} if the server is unreachable or the pipeline fails.
 */
export async function runTipsPipeline(
  opts: RunTipsPipelineOptions
): Promise<{ stdout: string; stderr: string }> {
  const { videoPath, candidateAudioPath, interviewerAudioPath, jdPath, transcriptPath } = opts;

  for (const [label, p] of [
    ['video', videoPath],
    ['candidate-audio', candidateAudioPath],
    ['interviewer-audio', interviewerAudioPath],
    ['jd', jdPath],
  ] as const) {
    try {
      await stat(p);
    } catch {
      throw new TipsRunnerError(ERROR_CODES.RECORDING_NOT_FOUND, `${label} file not found: ${p}`);
    }
  }

  if (transcriptPath) {
    try {
      await stat(transcriptPath);
    } catch {
      throw new TipsRunnerError(
        ERROR_CODES.RECORDING_NOT_FOUND,
        `transcript file not found: ${transcriptPath}`
      );
    }
  }

  const body = {
    candidate_video_path: videoPath,
    candidate_audio_path: candidateAudioPath,
    interviewer_audio_path: interviewerAudioPath,
    jd_path: jdPath,
    transcript_path: transcriptPath || null,
    output_dir: TIPS_DEFAULT_OUTPUT_DIR,
  };

  const result = await httpPostJson<{ output_dir: string; files: string[] }>(
    `${TIPS_SERVER_URL.replace(/\/$/, '')}/run-pipeline`,
    body,
    Number(process.env.COMMIO_TIPS_TIMEOUT_MS) || 30 * 60_000
  );

  return {
    stdout: `TIPS server wrote output to ${result.output_dir}: ${result.files.join(', ')}`,
    stderr: '',
  };
}

/**
 * Copy the 4 TIPS output files needed by the adapter into a
 * session-specific directory. This avoids clobbering the shared
 * backend_TIPS/backend/output/ directory between concurrent sessions.
 */
export async function copyTipsOutputToSession(
  sessionId: string,
  sourceDir: string = TIPS_DEFAULT_OUTPUT_DIR
): Promise<string> {
  const destDir = getSessionOutputDir(sessionId);
  await mkdir(destDir, { recursive: true });

  // Validate required output files exist
  const requiredFiles = [
    'qa_pairs.json',
    'relevance_scores.json',
    'candidate_score_timeline.json',
    'candidate_behavior_metrics.json',
  ];

  for (const file of requiredFiles) {
    try {
      await stat(join(sourceDir, file));
    } catch {
      throw new TipsRunnerError(
        ERROR_CODES.TIPS_OUTPUT_MISSING,
        `Required TIPS output missing: ${file}`
      );
    }
  }

  for (const file of requiredFiles) {
    await copyFile(join(sourceDir, file), join(destDir, file));
  }

  return destDir;
}

/**
 * Load the 4 TIPS output files from a directory and assemble them into
 * a TipsData object for the adapter.
 */
export async function loadTipsData(outputDir: string): Promise<TipsData> {
  // Check if directory and required files exist
  const requiredFiles = [
    'qa_pairs.json',
    'relevance_scores.json',
    'candidate_score_timeline.json',
    'candidate_behavior_metrics.json',
  ];

  try {
    await stat(outputDir);
  } catch {
    throw new TipsRunnerError(
      ERROR_CODES.TIPS_OUTPUT_MISSING,
      `TIPS output directory not found: ${outputDir}`
    );
  }

  for (const file of requiredFiles) {
    try {
      await stat(join(outputDir, file));
    } catch {
      throw new TipsRunnerError(
        ERROR_CODES.TIPS_OUTPUT_MISSING,
        `Required TIPS output missing: ${file}`
      );
    }
  }

  try {
    // qa_pairs.json (standard JSON)
    const qaRaw: TipsQAPairsOutput = JSON.parse(
      await readFile(join(outputDir, 'qa_pairs.json'), 'utf-8')
    );

    // relevance_scores.json (JSONL)
    const relevanceContent = await readFile(join(outputDir, 'relevance_scores.json'), 'utf-8');
    const relevanceScores = parseTipsJsonl<TipsRelevanceScore>(relevanceContent);

    // candidate_score_timeline.json (JSONL)
    const timelineContent = await readFile(
      join(outputDir, 'candidate_score_timeline.json'),
      'utf-8'
    );
    const timeline = parseTipsJsonl<TipsTimelineEntry>(timelineContent);

    // candidate_behavior_metrics.json (standard JSON)
    const behaviorRaw: TipsBehaviorMetricsOutput = JSON.parse(
      await readFile(join(outputDir, 'candidate_behavior_metrics.json'), 'utf-8')
    );

    return buildTipsData({
      qaPairs: qaRaw,
      relevanceScores,
      timeline,
      behaviorMetrics: behaviorRaw,
    });
  } catch (error) {
    if (error instanceof TipsRunnerError) throw error;
    const msg = error instanceof Error ? error.message : String(error);
    throw new TipsRunnerError(
      ERROR_CODES.TIPS_PARSE_ERROR,
      `Failed to parse TIPS output from ${outputDir}: ${msg}`,
      msg
    );
  }
}

/**
 * Write a job-description text file to the session directory.
 * Returns the file path.
 */
export async function writeJobDescriptionFile(sessionId: string, jdText?: string): Promise<string> {
  const jdPath = getJdPath(sessionId);
  await mkdir(join(jdPath, '..'), { recursive: true });
  await writeFile(jdPath, jdText || DEFAULT_JD_TEXT, 'utf-8');
  return jdPath;
}
