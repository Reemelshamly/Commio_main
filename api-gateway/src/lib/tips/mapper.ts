/**
 * Transformation functions that map TIPS output data into Commio domain types.
 *
 * Mapping decisions (driven by schema inspection):
 *  - qa_pairs ↔ relevance_scores ↔ timeline checkpoints are aligned by question_id
 *    (Q1–Q17) and by array index — all are in the same order.
 *  - qa_pairs.answer.segment_ids is ALWAYS [] (verified) — behaviour segments
 *    are matched to answers by time-interval overlap instead.
 *  - relevance_score, competency_scores, and final_verdict.overall_score are
 *    all 0–1 in TIPS → scaled to 0–10 for Commio.
 *  - final_verdict.overall_score is preserved as-is (not recomputed from
 *    component scores).
 */

import type { QuestionResult, TimelineEvent, StarBreakdown } from '@/app/interview-session/types';
import type { BackendSessionSummaryResponse } from '@/lib/api-client';
import type {
  TipsCheckpointEntry,
  TipsCompetencyScores,
  TipsData,
  TipsTimelineEntry,
} from './types';
import {
  aggregateBehaviorForAnswer,
  average,
  averageTenScale,
  formatTime,
  getBehaviorSegmentsForAnswer,
  toTenScale,
} from './scoring';

// ─── Internal helpers ────────────────────────────────────────────────────

function deriveCategory(questionId: string): string {
  const qNum = parseInt(questionId.replace('Q', ''), 10);
  if (qNum === 1) return 'Introduction';
  if (qNum >= 17) return 'Closing';
  return 'Technical';
}

/**
 * Derive a STAR breakdown boolean map from TIPS competency scores.
 * A component is "present" when its score is >= 0.5.
 */
function deriveStarBreakdown(competency: TipsCompetencyScores): StarBreakdown {
  return {
    situation: competency.production_experience >= 0.5,
    task: competency.problem_solving >= 0.5,
    action: competency.technical_depth >= 0.5,
    result: competency.communication_clarity >= 0.5,
  };
}

function generateBodyLanguageObservation(facePresence: number, headMotion: number): string {
  if (facePresence >= 0.85) {
    if (headMotion < 1) {
      return 'Maintained strong camera presence with steady posture throughout the response.';
    }
    return 'Maintained strong eye contact and confident posture throughout the response.';
  }
  if (facePresence >= 0.5) {
    return 'Eye contact was moderate with some natural breaks during complex explanations.';
  }
  return 'Eye contact dipped notably; consider practicing looking at the camera more consistently.';
}

function getCheckpointView(data: TipsData): {
  checkpoints: TipsCheckpointEntry[];
  finalVerdict: TipsTimelineEntry | undefined;
} {
  const checkpoints: TipsCheckpointEntry[] = [];
  let finalVerdict: TipsTimelineEntry | undefined;

  for (const entry of data.timeline) {
    if ('checkpoint_entry' in entry) {
      checkpoints.push(entry.checkpoint_entry);
    } else {
      finalVerdict = entry;
    }
  }

  return { checkpoints, finalVerdict };
}

// ─── Public mappers ──────────────────────────────────────────────────────

/**
 * Transform all TIPS QA pairs into Commio `QuestionResult` objects.
 *
 * Scores are scaled from TIPS 0–1 → Commio 0–10.
 * Communication score ← communication_clarity (competency)
 * Content score      ← technical_depth (competency)
 * Technical relevance ← relevance_score (relevance_scores.json)
 */
export function mapTipsToQuestionResults(data: TipsData): QuestionResult[] {
  const { checkpoints } = getCheckpointView(data);

  return data.qaPairs.qa_pairs.map((qa, index) => {
    const checkpoint = checkpoints[index];
    const relevance = data.relevanceScores.find((r) => r.qa_id === qa.question_id);

    const answerSegments = getBehaviorSegmentsForAnswer(
      data.behaviorMetrics.segments,
      qa.answer.start_time,
      qa.answer.end_time
    );
    const agg = aggregateBehaviorForAnswer(answerSegments);

    const commScore = checkpoint
      ? toTenScale(checkpoint.competency_scores.communication_clarity)
      : relevance
        ? toTenScale(relevance.relevance_score)
        : 0;

    const contentScore = checkpoint ? toTenScale(checkpoint.competency_scores.technical_depth) : 0;

    const techRelScore = relevance
      ? toTenScale(relevance.relevance_score)
      : checkpoint
        ? toTenScale(checkpoint.relevance_score)
        : 0;

    const aiFeedback =
      checkpoint?.reason || relevance?.justification || 'No detailed feedback available.';
    const grammarFeedback = relevance?.grammar_feedback;
    const grammarSummary =
      typeof grammarFeedback?.summary === 'string' ? grammarFeedback.summary.trim() : '';
    const grammarCorrections = Array.isArray(grammarFeedback?.corrections)
      ? grammarFeedback.corrections.filter(
          (correction) =>
            correction &&
            typeof correction.original === 'string' &&
            correction.original.trim() &&
            typeof correction.suggestion === 'string' &&
            correction.suggestion.trim() &&
            typeof correction.explanation === 'string' &&
            correction.explanation.trim()
        )
      : [];
    const polishedAnswer =
      typeof grammarFeedback?.polished_answer === 'string'
        ? grammarFeedback.polished_answer.trim()
        : '';

    return {
      id: qa.question_id,
      question: qa.question_text,
      category: deriveCategory(qa.question_id),
      timestampSeconds: Math.round(qa.question_start_time),
      durationSeconds: Math.round(qa.answer.end_time - qa.answer.start_time),
      candidateAnswer: qa.answer.text,
      communicationScore: commScore,
      contentScore,
      technicalRelevanceScore: techRelScore,
      bodyLanguageObservation: generateBodyLanguageObservation(
        agg.avgFacePresence,
        agg.avgGazeStability
      ),
      aiFeedback,
      starBreakdown: checkpoint ? deriveStarBreakdown(checkpoint.competency_scores) : undefined,
      ...(grammarFeedback && (grammarSummary || grammarCorrections.length || polishedAnswer)
        ? {
            grammarFeedback: {
              summary: grammarSummary,
              corrections: grammarCorrections,
              polishedAnswer,
            },
          }
        : {}),
    };
  });
}

/**
 * Transform TIPS checkpoint entries + behaviour metrics into Commio
 * `TimelineEvent` objects.
 *
 * One event per answer (the most notable behavioural issue or strength),
 * plus a summary event from the final verdict.
 */
export function mapTipsToTimelineEvents(data: TipsData): TimelineEvent[] {
  const events: TimelineEvent[] = [];
  const { checkpoints, finalVerdict } = getCheckpointView(data);

  data.qaPairs.qa_pairs.forEach((qa, index) => {
    const segments = getBehaviorSegmentsForAnswer(
      data.behaviorMetrics.segments,
      qa.answer.start_time,
      qa.answer.end_time
    );
    if (segments.length === 0) return;

    const checkpoint = checkpoints[index];
    const relevance = data.relevanceScores.find((r) => r.qa_id === qa.question_id);
    const ts = Math.round(qa.answer.start_time);
    const label = formatTime(ts);

    // Detect eye-contact drops: very low gaze stability across many segments
    const lowGazeCount = segments.filter((s) => s.video_metrics.gaze_stability < 0.001).length;
    const lowFaceCount = segments.filter((s) => s.video_metrics.face_presence_ratio < 0.7).length;
    const highPauseCount = segments.filter((s) => s.audio_metrics.pause_density > 0.5).length;
    const highHeadMotion = segments.filter((s) => s.video_metrics.head_motion_mean > 2).length;

    if (lowGazeCount > 0) {
      events.push({
        id: `tl-eye-${qa.question_id}`,
        timestampSeconds: ts,
        timeLabel: label,
        type: 'eye_contact_drop',
        title: 'Eye Contact Drop',
        description: `Looked away from camera while answering: "${qa.question_text.slice(0, 60)}..."`,
        badgeType: 'warning',
        questionId: qa.question_id,
      });
    } else if (highPauseCount > 0) {
      events.push({
        id: `tl-pause-${qa.question_id}`,
        timestampSeconds: ts,
        timeLabel: label,
        type: 'long_pause',
        title: 'Long Pause',
        description: `Frequent pauses detected during response to Q${index + 1}.`,
        badgeType: 'negative',
        questionId: qa.question_id,
      });
    } else if (lowFaceCount > segments.length * 0.3) {
      events.push({
        id: `tl-face-${qa.question_id}`,
        timestampSeconds: ts,
        timeLabel: label,
        type: 'confidence_dip',
        title: 'Camera Presence Drop',
        description: `Face was out of frame or poorly lit for extended periods.`,
        badgeType: 'warning',
        questionId: qa.question_id,
      });
    } else if (highHeadMotion > 0) {
      events.push({
        id: `tl-motion-${qa.question_id}`,
        timestampSeconds: ts,
        timeLabel: label,
        type: 'pacing_increase',
        title: 'Fidgeting Detected',
        description: `Excessive head movement while elaborating on technical details.`,
        badgeType: 'warning',
        questionId: qa.question_id,
      });
    } else if (relevance && relevance.relevance_score >= 0.8) {
      events.push({
        id: `tl-strong-${qa.question_id}`,
        timestampSeconds: ts,
        timeLabel: label,
        type: 'strong_answer',
        title: 'Strong Answer',
        description: checkpoint
          ? checkpoint.reason.slice(0, 120)
          : 'Highly relevant response with strong technical details.',
        badgeType: 'positive',
        questionId: qa.question_id,
      });
    } else if (relevance && relevance.relevance_score < 0.8) {
      events.push({
        id: `tl-weak-${qa.question_id}`,
        timestampSeconds: ts,
        timeLabel: label,
        type: 'star_issue',
        title: 'Relevance Gap',
        description: `Response lacked key details. Consider addressing: ${relevance.matched_keywords.slice(0, 3).join(', ')}.`,
        badgeType: 'negative',
        questionId: qa.question_id,
      });
    }
  });

  // Final verdict summary event
  if (finalVerdict && 'final_verdict' in finalVerdict) {
    const verdict = finalVerdict.final_verdict;
    events.push({
      id: 'tl-verdict',
      timestampSeconds: 0,
      timeLabel: 'Summary',
      type: 'strong_answer',
      title: `Final Verdict: ${verdict.verdict}`,
      description: verdict.reason,
      badgeType: verdict.verdict === 'HIRE' ? 'positive' : 'info',
    });
  }

  return events;
}

/**
 * Compute the 6 KPI scores expected by `BackendSessionSummaryResponse.kpi_scores`
 * from TIPS competency scores and behaviour metrics.
 *
 * | Commio KPI            | TIPS source                  |
 * | communication         | communication_clarity (ckpt)  |
 * | body_language         | face_presence_ratio (behav.)  |
 * | content               | technical_depth (ckpt)         |
 * | structure             | system_design (ckpt)          |
 * | presence              | production_experience (ckpt)  |
 * | technical_relevance   | relevance_score (ckpt)        |
 */
export function mapTipsToKpis(data: TipsData): BackendSessionSummaryResponse['kpi_scores'] {
  const { checkpoints } = getCheckpointView(data);

  const commScores = checkpoints.map((c) => c.competency_scores.communication_clarity);
  const techDepth = checkpoints.map((c) => c.competency_scores.technical_depth);
  const sysDesign = checkpoints.map((c) => c.competency_scores.system_design);
  const prodExp = checkpoints.map((c) => c.competency_scores.production_experience);
  const relScores = checkpoints.map((c) => c.relevance_score);

  const allSeg = data.behaviorMetrics.segments;
  const facePresence = allSeg.map((s) => s.video_metrics.face_presence_ratio);
  const semanticCommunication = average(commScores);
  const deliveryScore = data.behaviorMetrics.communication_analysis?.delivery_score ?? 0;
  const visual = data.behaviorMetrics.visual_analysis;
  const communication = data.behaviorMetrics.communication_analysis
    ? Math.round((semanticCommunication * 0.6 + deliveryScore * 0.4) * 10)
    : averageTenScale(commScores);

  return {
    communication,
    body_language: visual
      ? toTenScale(visual.body_language_score)
      : toTenScale(clampFacePresence(average(facePresence))),
    content: averageTenScale(techDepth),
    structure: averageTenScale(sysDesign),
    presence: averageTenScale(prodExp),
    technical_relevance: averageTenScale(relScores),
    eye_contact: visual ? toTenScale(visual.eye_contact_score) : undefined,
  };
}

function clampFacePresence(value: number): number {
  return Math.max(0, Math.min(1, value));
}

/**
 * Extract the final-verdict overall score, scaled to 0–10.
 * Per design, this value is NOT recomputed from component scores.
 */
export function mapTipsToOverallScore(data: TipsData): number {
  const { finalVerdict } = getCheckpointView(data);
  if (finalVerdict && 'final_verdict' in finalVerdict) {
    return toTenScale(finalVerdict.final_verdict.overall_score);
  }
  // Fallback: use KPI average * 0.1 (TIPS internal weighting)
  const kpis = mapTipsToKpis(data);
  return Math.round(
    ((kpis.communication +
      kpis.body_language +
      kpis.content +
      kpis.structure +
      kpis.presence +
      kpis.technical_relevance) /
      6 /
      10) *
      10
  );
}

/**
 * Build a full `BackendSessionSummaryResponse`-compatible summary from
 * TIPS data.  This does NOT call an external API — it is a deterministic
 * adapter suitable for offline / batch imports.
 */
export function mapTipsToSummaryResponse(data: TipsData): BackendSessionSummaryResponse {
  const kpiScores = mapTipsToKpis(data);
  const { checkpoints, finalVerdict } = getCheckpointView(data);
  const finalEntry =
    finalVerdict && 'final_verdict' in finalVerdict ? finalVerdict.final_verdict : undefined;

  const strengths: string[] = [];
  const improvements: string[] = [];
  const coaching: string[] = [];

  // Derive strengths / improvements from competency averages
  const avgComm = average(checkpoints.map((c) => c.competency_scores.communication_clarity));
  const avgTech = average(checkpoints.map((c) => c.competency_scores.technical_depth));
  const avgRelevance = average(checkpoints.map((c) => c.relevance_score));

  if (avgComm >= 0.5) strengths.push('Strong communication clarity and vocal delivery.');
  if (avgTech >= 0.4) strengths.push('Solid technical depth across core ML concepts.');
  if (avgRelevance >= 0.6) strengths.push('High relevance alignment with role requirements.');

  if (avgComm < 0.7) {
    improvements.push('Work on clarifying technical explanations for broader audiences.');
  }
  if (avgTech < 0.6) {
    improvements.push('Deepen technical expertise in system design and production patterns.');
  }
  if (avgRelevance < 0.7) {
    improvements.push('Better align answers with role-specific keywords and frameworks.');
  }

  if (avgComm < 0.7)
    coaching.push('Practice explaining complex technical topics in 90 seconds or less.');
  if (avgTech < 0.6) coaching.push('Study production-grade deployment patterns and failure modes.');
  coaching.push('Review transcript segments alongside the recording to refine answer structure.');

  return {
    overall_score: mapTipsToOverallScore(data),
    kpi_scores: kpiScores,
    summary: finalEntry
      ? `Verdict: ${finalEntry.verdict} (${finalEntry.confidence} confidence). ${finalEntry.reason}`
      : 'No final verdict available.',
    strengths,
    improvements,
    coaching_recommendations: coaching,
    questions_analysis: mapTipsToQuestionResults(data),
  };
}

export type { TipsCheckpointEntry, TipsCompetencyScores, TipsData, TipsTimelineEntry };
