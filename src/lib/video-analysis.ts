/**
 * Live video telemetry for the interview stage.
 *
 * Everything here runs in the browser on a downscaled frame (about 160x90) a
 * couple of times per second. There is no face-landmark model available, so the
 * signals are geometric heuristics measured off the real pixels:
 *
 *   - head box      : largest connected skin blob, trimmed at the neck
 *   - eye band      : dark-pixel balance left/right of the head centre
 *   - gaze offset   : horizontal displacement of that eye mass inside the head
 *   - presence      : head area relative to the frame
 *   - motion        : mean absolute luma delta between consecutive frames
 *
 * The scores derived from those signals are estimates, not measurements of a
 * person's intent, and the UI labels them as such. They are deliberately
 * smoothed over time: raw per-frame heuristics jitter, and a jittering score
 * reads as a broken feature.
 */

export interface VideoFrameSignals {
  faceVisible: boolean;
  /** Strength of the detection itself, 0..1. Low values mean "do not trust this". */
  faceConfidence: number;
  headCenterX: number;
  headCenterY: number;
  headWidth: number;
  headHeight: number;
  /** 1 = the two eye masses are balanced, 0 = only one side is dark. */
  eyeSymmetry: number;
  /** Horizontal eye offset inside the head, -1..1 (0 = centred gaze). */
  gazeOffsetX: number;
  /** How much dark eye material is present, 0..1. */
  eyeOpenness: number;
  /** Head area as a fraction of the frame. */
  presence: number;
  /** Mean absolute luma delta vs the previous frame, 0..1. */
  motion: number;
  /** Mean luma of the frame, 0..1. */
  luma: number;
}

export interface VideoFrameMetrics {
  postureScore: number;
  eyeContactScore: number;
  confidenceScore: number;
  engagementScore: number;
  faceVisible: boolean;
  /** 0..1 — the live UI hides the numbers entirely below a usable detection. */
  faceConfidence: number;
  /** Mean frame luma, 0..1. Used only for subtle guidance (dim lighting). */
  luma: number;
  timestamp: number;
}

export interface TranscriptSegment {
  text: string;
  timestamp: number;
  speaker: 'candidate' | 'interviewer';
}

export interface TelemetrySample {
  timestamp: number;
  eyeContactScore: number;
  postureScore: number;
  faceVisible: boolean;
  confidenceScore?: number;
  engagementScore?: number;
  faceConfidence?: number;
}

export interface SessionTelemetry {
  samples: TelemetrySample[];
  transcripts: TranscriptSegment[];
  startTime: number;
  recordingStartTime?: number;
  endTime?: number;
}

const GRID_COLS = 20;
const GRID_ROWS = 15;
/** Fraction of a cell that must look like skin for the cell to join the head. */
const MIN_SKIN_RATIO = 0.4;

function clamp(value: number, min: number, max: number): number {
  return value < min ? min : value > max ? max : value;
}

interface LumaFrame {
  luma: Uint8ClampedArray;
  width: number;
  height: number;
}

/**
 * Skin test in YCbCr. The chroma bounds are the classic wide-range skin box and
 * tolerate the lighting and skin-tone variation a webcam produces; the
 * saturation floor keeps grey walls and blown-out windows out of the mask.
 */
function isSkinPixel(r: number, g: number, b: number, luma: number): boolean {
  if (luma < 32) return false;

  const cb = 128 - 0.168736 * r - 0.331264 * g + 0.5 * b;
  const cr = 128 + 0.5 * r - 0.418688 * g - 0.081312 * b;

  const chromaOk = cb >= 77 && cb <= 133 && cr >= 132 && cr <= 180;
  if (!chromaOk) return false;

  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  return max - min >= 12;
}

interface HeadBox {
  x: number;
  y: number;
  width: number;
  height: number;
}

/**
 * Locate the head by finding the densest connected region of skin and trimming
 * it at the neck. Taking the bounding box of every skin pixel — the previous
 * approach — folds walls, desks and hands into the "face", which is why the
 * scores never moved.
 */
function detectHeadBox(
  data: Uint8ClampedArray,
  luma: Uint8ClampedArray,
  width: number,
  height: number
): { box: HeadBox; confidence: number } | null {
  if (width < 16 || height < 12) return null;

  const skin = new Uint8Array(width * height);
  let skinCount = 0;

  for (let i = 0, p = 0; p < width * height; i += 4, p++) {
    if (isSkinPixel(data[i], data[i + 1], data[i + 2], luma[p])) {
      skin[p] = 1;
      skinCount++;
    }
  }

  if (skinCount < width * height * 0.012) return null;

  // Coarse occupancy grid so the flood fill stays cheap at 160x90.
  const cellW = width / GRID_COLS;
  const cellH = height / GRID_ROWS;
  const cellSkin = new Int32Array(GRID_COLS * GRID_ROWS);
  const cellTotal = new Int32Array(GRID_COLS * GRID_ROWS);

  for (let y = 0; y < height; y++) {
    const gy = Math.min(GRID_ROWS - 1, (y / cellH) | 0);
    for (let x = 0; x < width; x++) {
      const gx = Math.min(GRID_COLS - 1, (x / cellW) | 0);
      const cell = gy * GRID_COLS + gx;
      cellTotal[cell]++;
      if (skin[y * width + x]) cellSkin[cell]++;
    }
  }

  const candidate = new Uint8Array(GRID_COLS * GRID_ROWS);
  for (let cell = 0; cell < candidate.length; cell++) {
    if (cellTotal[cell] === 0) continue;
    const ratio = cellSkin[cell] / cellTotal[cell];
    candidate[cell] = ratio >= MIN_SKIN_RATIO ? 1 : 0;
  }

  // Find the densest connected component, preferring one in the upper frame
  // where a seated candidate's head belongs.
  const seen = new Uint8Array(candidate.length);
  const stack: number[] = [];
  let best: { mass: number; cells: number[] } | null = null;

  for (let start = 0; start < candidate.length; start++) {
    if (!candidate[start] || seen[start]) continue;

    const cells: number[] = [];
    let mass = 0;
    let sumY = 0;

    stack.length = 0;
    stack.push(start);
    seen[start] = 1;

    while (stack.length > 0) {
      const cell = stack.pop() as number;
      cells.push(cell);
      mass += cellSkin[cell];
      sumY += (cell / GRID_COLS) | 0;

      const cx = cell % GRID_COLS;
      const cy = (cell / GRID_COLS) | 0;

      for (let dy = -1; dy <= 1; dy++) {
        for (let dx = -1; dx <= 1; dx++) {
          if (dx === 0 && dy === 0) continue;
          const nx = cx + dx;
          const ny = cy + dy;
          if (nx < 0 || ny < 0 || nx >= GRID_COLS || ny >= GRID_ROWS) continue;
          const next = ny * GRID_COLS + nx;
          if (candidate[next] && !seen[next]) {
            seen[next] = 1;
            stack.push(next);
          }
        }
      }
    }

    if (cells.length < 3) continue;

    // Weight by skin mass and by how high in the frame the blob sits.
    const meanY = sumY / cells.length / GRID_ROWS;
    const score = mass * (1.25 - meanY);

    if (!best || score > best.mass) {
      best = { mass: score, cells };
    }
  }

  if (!best) return null;

  // Region of the winning component, padded by one cell.
  let rx0 = GRID_COLS;
  let rx1 = 0;
  let ry0 = GRID_ROWS;
  let ry1 = 0;
  for (const cell of best.cells) {
    const cx = cell % GRID_COLS;
    const cy = (cell / GRID_COLS) | 0;
    if (cx < rx0) rx0 = cx;
    if (cx > rx1) rx1 = cx;
    if (cy < ry0) ry0 = cy;
    if (cy > ry1) ry1 = cy;
  }
  rx0 = Math.max(0, rx0 - 1);
  ry0 = Math.max(0, ry0 - 1);
  rx1 = Math.min(GRID_COLS - 1, rx1 + 1);
  ry1 = Math.min(GRID_ROWS - 1, ry1 + 1);

  const px0 = Math.max(0, Math.floor(rx0 * cellW));
  const px1 = Math.min(width - 1, Math.ceil((rx1 + 1) * cellW));
  const py0 = Math.max(0, Math.floor(ry0 * cellH));
  const py1 = Math.min(height - 1, Math.ceil((ry1 + 1) * cellH));

  // Row profile across the region: the head ends where the skin narrows into
  // the neck, which is where the width collapses relative to the widest row.
  const rowProfile = new Int32Array(py1 - py0 + 1);
  for (let y = py0; y <= py1; y++) {
    let count = 0;
    for (let x = px0; x <= px1; x++) if (skin[y * width + x]) count++;
    rowProfile[y - py0] = count;
  }

  let headTop = 0;
  while (headTop < rowProfile.length && rowProfile[headTop] < 2) headTop++;
  if (headTop >= rowProfile.length) return null;

  let peak = 0;
  let headBottom = headTop;
  let belowNarrow = 0;
  for (let y = headTop; y < rowProfile.length; y++) {
    const count = rowProfile[y];
    if (count > peak) peak = count;
    if (count < peak * 0.5) {
      belowNarrow++;
      if (belowNarrow >= 2) break;
    } else {
      belowNarrow = 0;
      headBottom = y;
    }
  }

  const headRows = headBottom - headTop + 1;
  if (headRows < 5) return null;

  // Column profile over the head rows only, so the torso below cannot widen it.
  const colProfile = new Int32Array(px1 - px0 + 1);
  for (let y = py0 + headTop; y <= py0 + headBottom; y++) {
    for (let x = px0; x <= px1; x++) if (skin[y * width + x]) colProfile[x - px0]++;
  }
  let colPeak = 0;
  for (const c of colProfile) if (c > colPeak) colPeak = c;

  let headLeft = 0;
  while (headLeft < colProfile.length && colProfile[headLeft] < colPeak * 0.35) headLeft++;
  let headRight = colProfile.length - 1;
  while (headRight > headLeft && colProfile[headRight] < colPeak * 0.35) headRight--;

  const headWidth = headRight - headLeft + 1;
  if (headWidth < 4) return null;

  // A head is taller than it is wide in perspective; clamp runaway width from
  // shoulders that survived the row trim.
  const clampedWidth = Math.min(headWidth, Math.max(4, Math.round(headRows * 1.15)));
  const headLeftCentered = headLeft + (headWidth - clampedWidth) / 2;

  // `headTop` and the column indices below are offsets inside the padded
  // region; fold the region origin back in so the box is in frame coordinates.
  const box: HeadBox = {
    x: px0 + Math.round(headLeftCentered),
    y: py0 + headTop,
    width: clampedWidth,
    height: headRows,
  };

  // Confidence: how much skin actually landed inside the final box.
  let inBox = 0;
  const boxX1 = Math.min(width, box.x + box.width);
  const boxY1 = Math.min(height, box.y + box.height);
  for (let y = box.y; y < boxY1; y++) {
    for (let x = box.x; x < boxX1; x++) if (skin[y * width + x]) inBox++;
  }
  const boxArea = box.width * box.height;
  const fill = boxArea > 0 ? inBox / boxArea : 0;
  const confidence = clamp(0.35 + fill * 0.65, 0, 1);

  return { box, confidence };
}

/** Measure the eye band inside a head box. */
function measureEyes(
  data: Uint8ClampedArray,
  luma: Uint8ClampedArray,
  width: number,
  height: number,
  headX: number,
  headY: number,
  headWidth: number,
  headHeight: number
): { symmetry: number; offsetX: number; openness: number } {
  // Mean luma of the face, used as the adaptive dark threshold so the measure
  // survives dim rooms and bright windows.
  let faceLumaSum = 0;
  let faceLumaCount = 0;
  for (let y = headY; y < headY + headHeight; y++) {
    for (let x = headX; x < headX + headWidth; x++) {
      faceLumaSum += luma[y * width + x];
      faceLumaCount++;
    }
  }
  const faceLuma = faceLumaCount > 0 ? faceLumaSum / faceLumaCount : 128;
  const threshold = clamp(faceLuma * 0.72, 40, 150);

  const bandTop = headY + Math.floor(headHeight * 0.26);
  const bandBottom = headY + Math.floor(headHeight * 0.52);
  const bandLeft = headX + Math.floor(headWidth * 0.15);
  const bandRight = headX + Math.floor(headWidth * 0.85);

  const headCenterX = headX + headWidth / 2;
  let darkLeft = 0;
  let darkRight = 0;
  let darkTotal = 0;
  let darkXSum = 0;
  let bandPixels = 0;

  for (let y = Math.max(0, bandTop); y < Math.min(height, bandBottom); y++) {
    for (let x = Math.max(0, bandLeft); x < Math.min(width, bandRight); x++) {
      const p = y * width + x;
      bandPixels++;
      if (luma[p] >= threshold) continue;
      // Guard against near-black shadow regions being read as eye material.
      const i = p * 4;
      if (data[i] + data[i + 1] + data[i + 2] < 30) continue;
      darkTotal++;
      darkXSum += x;
      if (x < headCenterX) darkLeft++;
      else darkRight++;
    }
  }

  if (darkTotal === 0 || bandPixels === 0) {
    return { symmetry: 0, offsetX: 0, openness: 0 };
  }

  const symmetry = clamp(1 - Math.abs(darkLeft - darkRight) / darkTotal, 0, 1);
  const darkCenterX = darkXSum / darkTotal;
  const offsetX = clamp((darkCenterX - headCenterX) / (headWidth / 2), -1, 1);
  // ~18% dark material across the eye band is a fully open, clearly visible pair.
  const openness = clamp(darkTotal / (bandPixels * 0.18), 0, 1);

  return { symmetry, offsetX, openness };
}

/** Raw, unsmoothed per-frame signals. */
export function readFrameSignals(imageData: ImageData): VideoFrameSignals {
  const { data, width, height } = imageData;

  const luma = new Uint8ClampedArray(width * height);
  let lumaSum = 0;
  for (let i = 0, p = 0; p < width * height; i += 4, p++) {
    const value = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
    luma[p] = value;
    lumaSum += value;
  }
  const meanLuma = lumaSum / (width * height);

  const empty: VideoFrameSignals = {
    faceVisible: false,
    faceConfidence: 0,
    headCenterX: 0.5,
    headCenterY: 0.42,
    headWidth: 0,
    headHeight: 0,
    eyeSymmetry: 0,
    gazeOffsetX: 0,
    eyeOpenness: 0,
    presence: 0,
    motion: 0,
    luma: meanLuma / 255,
  };

  const detected = detectHeadBox(data, luma, width, height);
  if (!detected) return empty;

  const { box, confidence } = detected;
  const headCenterX = (box.x + box.width / 2) / width;
  const headCenterY = (box.y + box.height / 2) / height;

  const eyes = measureEyes(data, luma, width, height, box.x, box.y, box.width, box.height);

  return {
    faceVisible: true,
    faceConfidence: confidence,
    headCenterX,
    headCenterY,
    headWidth: box.width / width,
    headHeight: box.height / height,
    eyeSymmetry: eyes.symmetry,
    gazeOffsetX: eyes.offsetX,
    eyeOpenness: eyes.openness,
    presence: (box.width * box.height) / (width * height),
    motion: 0,
    luma: meanLuma / 255,
  };
}

function scoreFrom(
  signals: VideoFrameSignals,
  motion: number
): Omit<VideoFrameMetrics, 'timestamp'> {
  if (!signals.faceVisible) {
    return {
      postureScore: 0,
      eyeContactScore: 0,
      confidenceScore: 0,
      engagementScore: 0,
      faceVisible: false,
      faceConfidence: 0,
      luma: signals.luma,
    };
  }

  // Eye contact: balanced eye mass, gaze centred inside the head, eyes open.
  // Without visible eye material the score is heavily discounted, so a face
  // turned away or eyes closed can never read as strong eye contact.
  const gazeAlignment = 1 - clamp(Math.abs(signals.gazeOffsetX) / 0.6, 0, 1);
  const eyeRaw =
    100 * (0.4 * signals.eyeSymmetry + 0.35 * gazeAlignment + 0.25 * signals.eyeOpenness);
  const eyeContactScore = clamp(
    eyeRaw * (0.35 + 0.65 * signals.eyeOpenness) * (0.5 + 0.5 * signals.faceConfidence),
    0,
    100
  );

  // Posture: presence, how well-framed the head is, and stillness.
  //
  // Framing is applied as a multiplier rather than an additive term. A candidate
  // whose head sits at the edge of the frame is not "posture 70" — the composite
  // is scaled down so an additive weight cannot mask a genuinely bad frame.
  const presence = clamp(signals.presence / 0.09, 0, 1);
  const centeringX = 1 - clamp(Math.abs(signals.headCenterX - 0.5) / 0.3, 0, 1);
  const centeringY = 1 - clamp(Math.abs(signals.headCenterY - 0.42) / 0.32, 0, 1);
  const headScale = clamp(signals.headHeight / 0.34, 0, 1);
  const stillness = 1 - clamp(motion / 0.25, 0, 1);

  const framing = 0.5 * centeringX + 0.5 * centeringY;
  const base = 100 * (0.34 * presence + 0.16 * headScale + 0.5 * stillness);
  const postureScore = clamp(base * (0.4 + 0.6 * framing), 0, 100);

  // Engagement rewards visible, animated, centred presence and penalises
  // fidgeting as well as a motionless frame.
  const motionBalance = 1 - clamp(Math.abs(motion - 0.05) / 0.14, 0, 1);
  const agitation = 1 - clamp(motion / 0.35, 0, 1);
  const engagementScore = clamp(
    100 *
      (0.32 * presence + 0.3 * (eyeContactScore / 100) + 0.2 * motionBalance + 0.18 * agitation),
    0,
    100
  );

  const confidenceScore = clamp(
    0.5 * postureScore + 0.35 * eyeContactScore + 0.15 * stillness * 100,
    0,
    100
  );

  return {
    postureScore: Math.round(postureScore),
    eyeContactScore: Math.round(eyeContactScore),
    confidenceScore: Math.round(confidenceScore),
    engagementScore: Math.round(engagementScore),
    faceVisible: true,
    faceConfidence: Number(signals.faceConfidence.toFixed(2)),
    luma: signals.luma,
  };
}

/** Below this detection confidence a frame is treated as "no face found". */
const MIN_FACE_CONFIDENCE = 0.3;
/** Frames required before a smoothed face reading is reported as detected. */
const WARMUP_FRAMES = 3;
const SMOOTHING_ALPHA = 0.3;
const SMOOTHING_ALPHA_LOST = 0.55;

/**
 * Stateful wrapper around the per-frame heuristics.
 *
 * Holds the previous frame for the motion measure and applies an exponential
 * moving average to every score. One instance per mounted camera feed.
 */
export class LiveFrameAnalyzer {
  private previous: LumaFrame | null = null;
  private smoothed: Omit<VideoFrameMetrics, 'timestamp'> | null = null;
  private lastGazeOffset = 0;
  private warmupFrames = 0;

  reset(): void {
    this.previous = null;
    this.smoothed = null;
    this.lastGazeOffset = 0;
    this.warmupFrames = 0;
  }

  update(imageData: ImageData, timestamp: number = Date.now()): VideoFrameMetrics {
    const { data, width, height } = imageData;
    const signals = readFrameSignals(imageData);

    // Motion: mean absolute luma delta against the previous frame.
    let motion = 0;
    const currentLuma = new Uint8ClampedArray(width * height);
    for (let i = 0, p = 0; p < width * height; i += 4, p++) {
      const value = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
      currentLuma[p] = value;
    }

    if (this.previous && this.previous.width === width && this.previous.height === height) {
      let delta = 0;
      for (let p = 0; p < currentLuma.length; p++) {
        delta += Math.abs(currentLuma[p] - this.previous.luma[p]);
      }
      motion = delta / currentLuma.length / 255;
    }

    this.previous = { luma: currentLuma, width, height };

    // A momentary detection blip should not reset the display, but sustained
    // loss should pull the scores down quickly.
    const reliable = signals.faceVisible && signals.faceConfidence >= MIN_FACE_CONFIDENCE;
    const raw = scoreFrom(reliable ? signals : { ...signals, faceVisible: false }, motion);

    if (!this.smoothed) {
      this.smoothed = raw;
      this.warmupFrames = 1;
    } else {
      const alpha =
        raw.faceVisible || !this.smoothed.faceVisible ? SMOOTHING_ALPHA : SMOOTHING_ALPHA_LOST;
      const blend = (next: number, prev: number) => prev + (next - prev) * alpha;

      this.smoothed = {
        postureScore: blend(raw.postureScore, this.smoothed.postureScore),
        eyeContactScore: blend(raw.eyeContactScore, this.smoothed.eyeContactScore),
        confidenceScore: blend(raw.confidenceScore, this.smoothed.confidenceScore),
        engagementScore: blend(raw.engagementScore, this.smoothed.engagementScore),
        faceVisible: raw.faceVisible || this.smoothed.faceVisible,
        faceConfidence: blend(raw.faceConfidence, this.smoothed.faceConfidence),
        luma: blend(raw.luma, this.smoothed.luma),
      };
      this.warmupFrames++;
    }

    if (reliable) this.lastGazeOffset = signals.gazeOffsetX;

    return {
      postureScore: Math.round(this.smoothed.postureScore),
      eyeContactScore: Math.round(this.smoothed.eyeContactScore),
      confidenceScore: Math.round(this.smoothed.confidenceScore),
      engagementScore: Math.round(this.smoothed.engagementScore),
      // Only report a face once the smoothed state has had a few frames to
      // agree, so the UI does not flash "detected" on a single noisy frame.
      faceVisible: this.smoothed.faceVisible && this.warmupFrames >= WARMUP_FRAMES,
      faceConfidence: this.smoothed.faceConfidence,
      luma: this.smoothed.luma,
      timestamp,
    };
  }

  getGazeOffset(): number {
    return this.lastGazeOffset;
  }
}

/**
 * Stateless per-frame entry point kept for callers that want a raw reading.
 * Prefer {@link LiveFrameAnalyzer}, whose output is smoothed.
 */
export function analyzeVideoFrame(
  imageData: ImageData,
  timestamp: number = Date.now()
): VideoFrameMetrics {
  const signals = readFrameSignals(imageData);
  const metrics = scoreFrom(
    signals.faceVisible && signals.faceConfidence >= MIN_FACE_CONFIDENCE
      ? signals
      : { ...signals, faceVisible: false },
    0
  );
  return { ...metrics, timestamp };
}

export class VideoTelemetryStore {
  private samples: TelemetrySample[] = [];
  private transcripts: TranscriptSegment[] = [];
  private startTime: number | null = null;
  private endTime: number | null = null;
  private lastSampleTime: number = 0;

  start(): void {
    this.startTime = Date.now();
    this.endTime = null;
    this.samples = [];
    this.transcripts = [];
    this.lastSampleTime = 0;
  }

  stop(): void {
    this.endTime = Date.now();
  }

  addSample(metrics: VideoFrameMetrics): void {
    const now = Date.now();
    if (this.lastSampleTime !== 0 && now - this.lastSampleTime < 500) return;
    this.lastSampleTime = now;
    this.samples.push({
      timestamp: metrics.timestamp,
      eyeContactScore: metrics.eyeContactScore,
      postureScore: metrics.postureScore,
      faceVisible: metrics.faceVisible,
      confidenceScore: metrics.confidenceScore,
      engagementScore: metrics.engagementScore,
      faceConfidence: metrics.faceConfidence,
    });
  }

  addTranscriptSegment(text: string, speaker: 'candidate' | 'interviewer'): void {
    this.transcripts.push({
      text,
      timestamp: Date.now(),
      speaker,
    });
  }

  getMetrics(): SessionTelemetry {
    return {
      samples: [...this.samples],
      transcripts: [...this.transcripts],
      startTime: this.startTime ?? Date.now(),
      endTime: this.endTime ?? undefined,
    };
  }

  getAggregates(): {
    avgEyeContact: number;
    avgPosture: number;
    avgConfidence: number;
    avgEngagement: number;
    avgFaceVisible: number;
    faceDetectionRate: number;
    eyeContactTrend: 'improving' | 'declining' | 'stable';
    duration: number;
  } {
    if (this.samples.length === 0) {
      return {
        avgEyeContact: 0,
        avgPosture: 0,
        avgConfidence: 0,
        avgEngagement: 0,
        avgFaceVisible: 0,
        faceDetectionRate: 0,
        eyeContactTrend: 'stable',
        duration: 0,
      };
    }

    const faceVisibleCount = this.samples.filter((s) => s.faceVisible).length;
    const validSamples = this.samples.filter((s) => s.faceVisible);

    if (validSamples.length === 0) {
      return {
        avgEyeContact: 0,
        avgPosture: 0,
        avgConfidence: 0,
        avgEngagement: 0,
        avgFaceVisible: 0,
        faceDetectionRate: 0,
        eyeContactTrend: 'stable',
        duration: this.endTime && this.startTime ? this.endTime - this.startTime : 0,
      };
    }

    const average = (pick: (s: TelemetrySample) => number | undefined) =>
      Math.round(validSamples.reduce((sum, s) => sum + (pick(s) ?? 0), 0) / validSamples.length);

    const avgEyeContact = average((s) => s.eyeContactScore);
    const quarterPoint = Math.max(1, Math.floor(validSamples.length / 4));
    const firstAvg =
      validSamples.slice(0, quarterPoint).reduce((sum, s) => sum + s.eyeContactScore, 0) /
      quarterPoint;
    const lastAvg =
      validSamples.slice(-quarterPoint).reduce((sum, s) => sum + s.eyeContactScore, 0) /
      quarterPoint;

    const diff = lastAvg - firstAvg;
    const eyeContactTrend: 'improving' | 'declining' | 'stable' =
      diff > 5 ? 'improving' : diff < -5 ? 'declining' : 'stable';

    return {
      avgEyeContact,
      avgPosture: average((s) => s.postureScore),
      avgConfidence: average((s) => s.confidenceScore),
      avgEngagement: average((s) => s.engagementScore),
      avgFaceVisible: 100,
      faceDetectionRate: Math.round((faceVisibleCount / this.samples.length) * 100),
      eyeContactTrend,
      duration: this.endTime && this.startTime ? this.endTime - this.startTime : 0,
    };
  }
}

let telemetryStoreInstance: VideoTelemetryStore | null = null;

export function getTelemetryStore(): VideoTelemetryStore {
  if (!telemetryStoreInstance) {
    telemetryStoreInstance = new VideoTelemetryStore();
  }
  return telemetryStoreInstance;
}

export function resetTelemetryStore(): void {
  telemetryStoreInstance = null;
}

export function sampleFrameImageData(
  ctx: CanvasRenderingContext2D,
  video: HTMLVideoElement,
  width: number = 160,
  height: number = 90
): ImageData | null {
  if (video.readyState < 2 || video.paused || video.ended) return null;
  ctx.clearRect(0, 0, width, height);
  ctx.drawImage(video, 0, 0, width, height);
  return ctx.getImageData(0, 0, width, height);
}
