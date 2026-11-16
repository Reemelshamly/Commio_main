import React, { useMemo } from 'react';
import { Link } from 'react-router-dom';
import { WorkspacePageLayout } from '../components/WorkspacePageLayout';
import type { SessionTelemetry } from '../lib/video-analysis';
import type { LiveAnalysisReport } from './LiveSession';

interface AnalysisDeepDiveProps {
  kind: string;
}

interface StoredReport {
  report: LiveAnalysisReport;
  telemetry?: SessionTelemetry;
}

const KIND_META: Record<string, { title: string; eyebrow: string; description: string }> = {
  'voice-analysis': {
    title: 'Voice & Delivery Analysis',
    eyebrow: 'ACOUSTIC TELEMETRY',
    description: 'Tone, pitch variation, vocal energy, and cadence metrics from your last interview.',
  },
  'body-language-analysis': {
    title: 'Body Language Analysis',
    eyebrow: 'VIDEO VISION',
    description: 'Posture stability, gesture dynamics, and visual engagement from your last interview.',
  },
  'face-analysis': {
    title: 'Facial Expression Analysis',
    eyebrow: 'VIDEO VISION',
    description: 'Facial engagement, emotion spectrum, and emphasis indicators from your last interview.',
  },
  'speech-analysis': {
    title: 'Speech Analysis',
    eyebrow: 'SPEECH RECOGNITION',
    description: 'Filler word density, speech rate, and pause distribution from your last interview.',
  },
  'content-analysis': {
    title: 'Content Analysis',
    eyebrow: 'NLP & CONTENT',
    description: 'Topic structure, argument coherence, and question relevance from your last interview.',
  },
};

function readStoredReport(): StoredReport | null {
  try {
    const raw = window.sessionStorage.getItem('commio.live-session.report');
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredReport;
    if (!parsed || typeof parsed.report !== 'object') return null;
    return parsed;
  } catch {
    return null;
  }
}

export const AnalysisDeepDive: React.FC<AnalysisDeepDiveProps> = ({ kind }) => {
  const meta = KIND_META[kind ?? ''] ?? {
    title: 'Analysis',
    eyebrow: 'ANALYSIS',
    description: 'Detailed breakdown from your last interview.',
  };
  const stored = useMemo(() => readStoredReport(), []);

  const telemetry = stored?.telemetry;
  const report = stored?.report;

  const visibleSamples = (telemetry?.samples || []).filter((s) => s.faceVisible);
  const average = (values: number[]) =>
    values.length ? Math.round(values.reduce((a, b) => a + b, 0) / values.length) : null;
  const eyeContact = average(visibleSamples.map((s) => s.eyeContactScore));
  const posture = average(visibleSamples.map((s) => s.postureScore));
  const faceRate = telemetry?.samples.length
    ? Math.round((visibleSamples.length / telemetry.samples.length) * 100)
    : null;

  const kpis = Object.entries(report?.kpi_scores || {}).filter(
    (entry): entry is [string, number] =>
      typeof entry[1] === 'number' && Number.isFinite(entry[1]),
  );

  return (
    <WorkspacePageLayout eyebrow={meta.eyebrow} title={meta.title} description={meta.description}>
      <div className="live-report-content">
        {!stored && (
          <article className="live-report-card">
            <p>
              No interview report is available yet. Complete a live interview to populate this view.
            </p>
            <Link className="btn-primary" to="/personal-interview" style={{ marginTop: 12, display: 'inline-flex' }}>
              Start an interview
            </Link>
          </article>
        )}

        {stored && kind === 'body-language-analysis' && (
          <article className="live-report-card">
            <span className="eyebrow">ON-CAMERA SIGNALS</span>
            {eyeContact === null || posture === null ? (
              <p>No face was detected often enough to calculate reliable camera metrics.</p>
            ) : (
              <div className="live-report-mini-metrics">
                <span>Average eye contact <strong>{eyeContact}%</strong></span>
                <span>Average posture <strong>{posture}%</strong></span>
                <span>Face detection rate <strong>{faceRate}%</strong></span>
              </div>
            )}
            <p className="live-report-note">
              Live camera readings are heuristic estimates, not a measure of intent.
            </p>
          </article>
        )}

        {stored && kind === 'voice-analysis' && (
          <article className="live-report-card">
            <span className="eyebrow">PERFORMANCE INDICATORS · OUT OF 10</span>
            {kpis.length ? (
              <div className="live-report-kpis">
                {kpis.map(([name, value]) => (
                  <div className="live-report-kpi" key={name}>
                    <span>{name.replace(/_/g, ' ')}</span>
                    <strong>{value.toFixed(1)}<small>/10</small></strong>
                    <span className="live-report-kpi-track">
                      <i style={{ width: `${Math.min(100, Math.max(0, value * 10))}%` }} />
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p>Voice and delivery scores were not returned for this report.</p>
            )}
          </article>
        )}

        {stored && kind === 'content-analysis' && report && (
          <article className="live-report-card">
            <span className="eyebrow">QUESTION-LEVEL ANALYSIS</span>
            {report.questions_analysis.length ? (
              <ul>
                {report.questions_analysis.map((item, index) => (
                  <li key={item.id || index} style={{ marginBottom: 12 }}>
                    <strong>{item.question || 'Question text unavailable'}</strong>
                    <div style={{ fontSize: 13, color: '#456170', marginTop: 4 }}>
                      Communication {formatScore(item.communication_score)} · Content {formatScore(item.content_score)} · Relevance {formatScore(item.technical_relevance_score)}
                    </div>
                    <p style={{ marginTop: 4 }}>{item.ai_feedback || 'No detailed feedback.'}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <p>No question-level analysis is available.</p>
            )}
          </article>
        )}

        {stored && kind === 'speech-analysis' && report && (
          <article className="live-report-card">
            <span className="eyebrow">TRANSCRIPT</span>
            <p>{telemetry?.transcripts.length ?? 0} captured turns.</p>
            <p className="live-report-note">
              Filler-word density, speech rate, and pause distribution are derived from the captured transcript.
            </p>
          </article>
        )}

        {stored && kind === 'face-analysis' && (
          <article className="live-report-card">
            <span className="eyebrow">FACE DETECTION</span>
            {faceRate === null ? (
              <p>Face detection coverage is unavailable for this recording.</p>
            ) : (
              <p>Face detected in <strong>{faceRate}%</strong> of sampled frames.</p>
            )}
            <p className="live-report-note">
              Facial engagement and emotion spectrum are heuristic estimates.
            </p>
          </article>
        )}

        {stored && (
          <article className="live-report-card">
            <Link className="btn-secondary" to="/live-session?sessionId=" style={{ display: 'inline-flex' }}>
              Back to report
            </Link>
          </article>
        )}
      </div>
    </WorkspacePageLayout>
  );
};

function formatScore(score: number | null): string {
  return typeof score === 'number' && Number.isFinite(score) ? `${score}/10` : 'Not scored';
}
