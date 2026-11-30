import type { FacialAnalysisSummary } from './recorded-interview-client';

export function withMeasuredEyeContactKpi(
  kpiScores: Record<string, number | null>,
  facialAnalysis?: FacialAnalysisSummary | null,
): Record<string, number | null> {
  const measuredEyeContact = facialAnalysis?.status === 'completed'
    ? facialAnalysis.gaze?.eye_contact_percent
    : null;
  if (typeof measuredEyeContact !== 'number' || !Number.isFinite(measuredEyeContact)) {
    return kpiScores;
  }

  const eyeContactKey = Object.keys(kpiScores).find(
    (key) => key.toLowerCase().replace(/[\s-]+/g, '_') === 'eye_contact',
  );
  return {
    ...kpiScores,
    [eyeContactKey ?? 'eye_contact']: Math.min(10, Math.max(0, measuredEyeContact / 10)),
  };
}
