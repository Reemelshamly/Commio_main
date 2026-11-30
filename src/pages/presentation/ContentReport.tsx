import React from "react";
import { ArrowRight, FileText, CheckCircle2 } from "lucide-react";
import "../../styles/presentation.css";

export const ContentReport: React.FC = () => {
  return (
    <section className="presentation-report">
      <div className="presentation-report-card">
        <div className="presentation-report-card-heading">
          <div>
            <span className="eyebrow">CONTENT &amp; STRUCTURE</span>
            <h2>Topic Coverage &amp; Slide Alignment</h2>
          </div>
          <div className="presentation-report-card-action">
            <button type="button" className="btn-primary">
              Upload slides <ArrowRight size={16} />
            </button>
          </div>
        </div>
        <p className="presentation-report-copy">
          Provide your slide deck and recording. Commio will score topic coverage,
          slide alignment, and presentation quality to help you refine your message.
        </p>
        <div className="presentation-report-grid">
          <article className="presentation-report-metric">
            <span className="presentation-report-metric-icon"><FileText size={20} /></span>
            <div>
              <strong>Topic Coverage</strong>
              <p>How well you addressed planned points</p>
            </div>
          </article>
          <article className="presentation-report-metric">
            <span className="presentation-report-metric-icon"><CheckCircle2 size={20} /></span>
            <div>
              <strong>Slide Alignment</strong>
              <p>Verbal content vs. visual slides</p>
            </div>
          </article>
        </div>
        <div className="presentation-report-cta">
          <p>Content scores are heuristic estimates based on transcript and slide analysis.</p>
        </div>
      </div>
    </section>
  );
};