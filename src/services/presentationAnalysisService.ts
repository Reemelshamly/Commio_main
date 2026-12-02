export type PresentationAnalysisType = "body_language" | "content_slides" | "both";

export interface PresentationBodyEvidence {
  start_time_s: number;
  end_time_s: number;
  start_timestamp?: string;
  end_timestamp?: string;
  text: string;
  priority?: "critical" | "high" | "medium" | "low" | "important";
}

export interface PresentationBodyCategory {
  name: string;
  observations: unknown[];
  evidence?: PresentationBodyEvidence[];
  metrics: Record<string, unknown>;
  limitations: string[];
}

export interface BodyLanguageAnalysisReport {
  summary: string;
  score: number | null;
  score_note?: string | null;
  activity_timeline?: Array<{
    start_time_s: number;
    end_time_s: number;
    timestamp: string;
    kind: "strength" | "improvement";
    text: string;
  }>;
  body_language: {
    analysis_observation?: string;
    categories: Record<string, PresentationBodyCategory>;
    priority_issues: unknown[];
    not_assessed: Array<{ name: string; reason: string }>;
    limitations: string[];
  };
}

export interface ContentSlidesAnalysisReport {
  summary: string;
  score: number | null;
  score_status?: string;
  content_slides: {
    summary: string;
    quality_summary: string;
    topic_coverage_score: number | null;
    topic_coverage_summary?: string;
    score: number | null;
    criteria_coverage_percent: number;
    topic_coverage: Array<{
      topic_id: string;
      name: string;
      status: string;
      rationale: string;
      importance?: string;
      pdf_evidence?: Array<{ page: number; quote: string }>;
      evidence: Array<{ segment_id: string; start: number; end: number; quote: string }>;
    }>;
    criteria: Array<{
      criterion_id: string;
      name: string;
      score_1_to_5: number | null;
      rationale: string;
      improvement?: string;
      evidence: Array<{ segment_id: string; start: number; end: number; quote: string }>;
    }>;
    transcript_segments: Array<{ id: string; start: number; end: number; text: string }>;
    limitations: string[];
  };
}

export interface PresentationAnalysisReport {
  analysis_type: PresentationAnalysisType;
  summary: string;
  score: number | null;
  score_note?: string | null;
  score_status?: string;
  strengths: unknown[];
  areas_to_improve: unknown[];
  recommendations: unknown[];
  body_language?: BodyLanguageAnalysisReport["body_language"];
  content_slides?: ContentSlidesAnalysisReport["content_slides"];
  activity_timeline?: Array<{
    start_time_s: number;
    end_time_s: number;
    timestamp: string;
    kind: "strength" | "improvement";
    text: string;
  }>;
}

interface AnalyzePresentationOptions {
  analysisType: PresentationAnalysisType;
  videoFile: File;
  slidesPdfFile?: File;
  presentationType?: string;
  topic?: string;
  audience?: string;
  objectives?: string;
  referenceMaterial?: string;
  isDryRun?: boolean;
}

export function cleanMojibake<T>(value: T): T {
  if (typeof value === "string") {
    return value
      .replaceAll("â€˜", "‘")
      .replaceAll("â€™", "’")
      .replaceAll("â€œ", "“")
      .replaceAll("â€", "”")
      .replaceAll("â€“", "–")
      .replaceAll("â€”", "—")
      .replaceAll("â€‘", "‑")
      .replaceAll("â€¦", "…")
      .replaceAll("â€¢", "•")
      .replaceAll("Â ", " ")
      .replaceAll("Â", "") as unknown as T;
  }
  if (Array.isArray(value)) {
    return value.map((item) => cleanMojibake(item)) as unknown as T;
  }
  if (value !== null && typeof value === "object") {
    const cleaned: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value)) {
      cleaned[k] = cleanMojibake(v);
    }
    return cleaned as T;
  }
  return value;
}

export async function analyzePresentation(
  options: AnalyzePresentationOptions
): Promise<PresentationAnalysisReport> {
  const formData = new FormData();
  formData.append("analysisType", options.analysisType);
  formData.append("video", options.videoFile);
  if (options.slidesPdfFile) formData.append("slidesPdf", options.slidesPdfFile);
  if (options.presentationType) formData.append("presentationType", options.presentationType);
  if (options.topic) formData.append("topic", options.topic);
  if (options.audience) formData.append("audience", options.audience);
  if (options.objectives) formData.append("objectives", options.objectives);
  if (options.referenceMaterial) formData.append("referenceMaterial", options.referenceMaterial);
  formData.append("isDryRun", options.isDryRun ? "true" : "false");

  const res = await fetch("/api/presentation/analyze", {
    method: "POST",
    body: formData,
  });

  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data?.error?.message || data?.message || "Presentation analysis could not be completed.");
  }

  const raw = (await res.json()) as PresentationAnalysisReport;
  return cleanMojibake(raw);
}