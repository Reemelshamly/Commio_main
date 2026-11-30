import React from "react";
import { ArrowRight, Camera, CheckCircle2, Video } from "lucide-react";
import "../../styles/presentation.css";

export const BodyLanguageReport: React.FC = () => {
  return (
    <section className="presentation-report">
      <div className="presentation-report-card">
        <div className="presentation-report-card-heading">
          <div>
            <span className="eyebrow">BODY LANGUAGE ANALYSIS</span>
            <h2>On-Camera Presence</h2>
          </div>
          <div className="presentation-report-card-action">
            <button type="button" className="btn-primary">
              Upload recording <ArrowRight size={16} />
            </button>
          </div>
        </div>
        <p className="presentation-report-copy">
          Upload a presentation recording and Commio will analyze your posture, gestures,
          movement, and head movement to give you actionable coaching feedback.
        </p>
        <div className="presentation-report-grid">
          <article className="presentation-report-metric">
            <span className="presentation-report-metric-icon"><Video size={20} /></span>
            <div>
              <strong>Posture</strong>
              <p>Spine alignment and shoulder stability</p>
            </div>
          </article>
          <article className="presentation-report-metric">
            <span className="presentation-report-metric-icon"><Camera size={20} /></span>
            <div>
              <strong>Gestures</strong>
              <p>Hand movement and purposeful emphasis</p>
            </div>
          </article>
          <article className="presentation-report-metric">
            <span className="presentation-report-metric-icon"><CheckCircle2 size={20} /></span>
            <div>
              <strong>Eye Contact</strong>
              <p>Gaze direction and audience engagement</p>
            </div>
          </article>
        </div>
        <div className="presentation-report-cta">
          <p>Body language signals are estimated from detected frames, not a measure of intent.</p>
        </div>
      </div>
    </section>
  );
};