import { NextResponse } from 'next/server';
import { getRecordingPaths } from '@/lib/tips-runner/paths';
import { writeFile, mkdir, stat } from 'fs/promises';
import { join } from 'path';
import { execFile } from 'child_process';
import { promisify } from 'util';

const execFileP = promisify(execFile);

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';
export const maxDuration = 1800;

async function extractCandidateAudio(videoPath: string, audioPath: string): Promise<void> {
  try {
    await execFileP('ffmpeg', [
      '-y',
      '-i',
      videoPath,
      '-vn',
      '-ac',
      '1',
      '-ar',
      '16000',
      '-acodec',
      'pcm_s16le',
      audioPath,
    ]);
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    throw new Error(`Failed to extract candidate audio from recording: ${message}`);
  }
}

async function createSilentInterviewerAudio(audioPath: string): Promise<void> {
  try {
    await execFileP('ffmpeg', [
      '-y',
      '-f',
      'lavfi',
      '-i',
      'anullsrc=channel_layout=mono:sample_rate=16000',
      '-t',
      '1',
      '-acodec',
      'pcm_s16le',
      '-ar',
      '16000',
      '-ac',
      '1',
      audioPath,
    ]);
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    throw new Error(`Failed to prepare interviewer audio: ${message}`);
  }
}

export async function POST(request: Request): Promise<NextResponse> {
  let formData: FormData;
  try {
    formData = await request.formData();
  } catch {
    return NextResponse.json(
      { error: { message: 'Expected a multipart recording upload.' } },
      { status: 400 }
    );
  }

  const file = formData.get('file');
  const sessionId = formData.get('sessionId');
  const jobDescription = formData.get('jobDescription');
  const cvText = formData.get('cvText');
  const transcriptJson = formData.get('transcript');

  if (!(file instanceof File)) {
    return NextResponse.json(
      { error: { message: 'A recording file is required.' } },
      { status: 400 }
    );
  }
  if (typeof sessionId !== 'string' || !sessionId) {
    return NextResponse.json(
      { error: { message: 'A valid sessionId is required.' } },
      { status: 400 }
    );
  }

  const recordings = getRecordingPaths(sessionId);
  const sessionDir = join(recordings.video, '..');

  await mkdir(sessionDir, { recursive: true });

  const recordingPath = recordings.video;
  const candidateAudioPath = recordings.candidateAudio;
  const interviewerAudioPath = recordings.interviewerAudio;

  const arrayBuffer = await file.arrayBuffer();
  await writeFile(recordingPath, Buffer.from(arrayBuffer));

  try {
    await extractCandidateAudio(recordingPath, candidateAudioPath);
    await createSilentInterviewerAudio(interviewerAudioPath);
  } catch (err) {
    const message = err instanceof Error ? err.message : 'Failed to prepare recording audio.';
    return NextResponse.json({ error: { message } }, { status: 500 });
  }

  if (typeof jobDescription === 'string' && jobDescription) {
    const jdPath = join(sessionDir, 'job_description.txt');
    await writeFile(jdPath, jobDescription, 'utf-8');
  }

  if (typeof cvText === 'string' && cvText) {
    const cvPath = join(sessionDir, 'cv_raw.txt');
    await writeFile(cvPath, cvText, 'utf-8');
  }

  if (typeof transcriptJson === 'string' && transcriptJson) {
    const transcriptPath = join(sessionDir, 'live_transcript.json');
    await writeFile(transcriptPath, transcriptJson, 'utf-8');
  }

  const stats = await stat(recordingPath);

  return NextResponse.json({
    sessionId,
    recordingPath,
    candidateAudioPath,
    interviewerAudioPath,
    jdPath: jobDescription ? join(sessionDir, 'job_description.txt') : undefined,
    cvPath: cvText ? join(sessionDir, 'cv_raw.txt') : undefined,
    transcriptPath: transcriptJson ? join(sessionDir, 'live_transcript.json') : undefined,
    fileSize: stats.size,
    duration: '0',
  });
}