import React, { useState } from "react";
import { ArrowDownRight, ArrowRight, ArrowUpRight, CalendarDays, CheckCircle2, Target, TrendingUp } from "lucide-react";
import { Link } from "react-router-dom";
import { WorkspacePageLayout } from "../components/WorkspacePageLayout";

const periods = ["7 days", "30 days", "90 days"] as const;
type Period = (typeof periods)[number];

const snapshots: Record<Period, { sessions: string; minutes: string; score: string; pace: number[]; labels: string[] }> = {
  "7 days": { sessions: "4", minutes: "28", score: "78", pace: [36, 47, 43, 58, 54, 70, 78], labels: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] },
  "30 days": { sessions: "16", minutes: "112", score: "78", pace: [35, 47, 62, 78], labels: ["Week 1", "Week 2", "Week 3", "Week 4"] },
  "90 days": { sessions: "42", minutes: "306", score: "78", pace: [28, 53, 78], labels: ["Month 1", "Month 2", "Month 3"] },
};

export const Progress: React.FC = () => {
  const [period, setPeriod] = useState<Period>("7 days");
  const snapshot = snapshots[period];

  return (
    <WorkspacePageLayout
      eyebrow="Your performance"
      title="Progress"
      description="See how your communication skills are developing over time."
    >
      <section className="workspace-section" aria-label="Progress summary">
        <div className="workspace-progress-toolbar">
          <div className="workspace-periods" role="group" aria-label="Progress time range">
            {periods.map((item) => (
              <button className={`workspace-filter${period === item ? " selected" : ""}`} type="button" key={item} aria-pressed={period === item} onClick={() => setPeriod(item)}>{item}</button>
            ))}
          </div>
          <span className="workspace-caption"><CalendarDays size={15} /> Preview data · practice history is not connected</span>
        </div>

        <div className="workspace-summary-grid">
          <article className="workspace-card workspace-summary-card">
            <span className="workspace-icon"><TrendingUp size={20} /></span>
            <span className="workspace-caption">Communication score</span>
            <strong>{snapshot.score}<small>/100</small></strong>
            <span className="workspace-positive"><ArrowUpRight size={15} /> 8 points this month</span>
          </article>
          <article className="workspace-card workspace-summary-card">
            <span className="workspace-icon"><CheckCircle2 size={20} /></span>
            <span className="workspace-caption">Practice sessions</span>
            <strong>{snapshot.sessions}</strong>
            <span className="workspace-caption">in the last {period}</span>
          </article>
          <article className="workspace-card workspace-summary-card">
            <span className="workspace-icon"><Target size={20} /></span>
            <span className="workspace-caption">Practice time</span>
            <strong>{snapshot.minutes}<small> min</small></strong>
            <span className="workspace-caption">time spent building your skills</span>
          </article>
        </div>
      </section>

      <section className="workspace-card workspace-chart-card" aria-labelledby="trend-title">
        <div className="workspace-section-heading">
          <div>
            <h2 id="trend-title">Communication score trend</h2>
            <p>Your overall score is moving in the right direction.</p>
          </div>
          <span className="workspace-chart-legend"><i /> Overall score</span>
        </div>
        <div className="workspace-chart" role="img" aria-label={`Communication score trend over ${period}`}>
          <div className="workspace-chart-y-labels"><span>100</span><span>75</span><span>50</span><span>25</span><span>0</span></div>
          <div className="workspace-chart-plot">
            {[0, 1, 2, 3, 4].map((line) => <i className="workspace-chart-gridline" key={line} style={{ top: `${line * 25}%` }} />)}
            <svg viewBox="0 0 700 180" preserveAspectRatio="none" aria-hidden="true">
              <defs><linearGradient id="progressFill" x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stopColor="#10c796" stopOpacity=".24" /><stop offset="100%" stopColor="#10c796" stopOpacity="0" /></linearGradient></defs>
              <polygon points={`0,${180 - snapshot.pace[0] * 1.6} ${snapshot.pace.map((value, index) => `${index * (700 / (snapshot.pace.length - 1))},${180 - value * 1.6}`).join(" ")} 700,180 0,180`} fill="url(#progressFill)" />
              <polyline points={snapshot.pace.map((value, index) => `${index * (700 / (snapshot.pace.length - 1))},${180 - value * 1.6}`).join(" ")} fill="none" stroke="#0bb796" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
              {snapshot.pace.map((value, index) => <circle key={`${snapshot.labels[index]}-${value}`} cx={index * (700 / (snapshot.pace.length - 1))} cy={180 - value * 1.6} r="4" fill="#fff" stroke="#0bb796" strokeWidth="3" />)}
            </svg>
            <div className="workspace-chart-x-labels">{snapshot.labels.map((label) => <span key={label}>{label}</span>)}</div>
          </div>
        </div>
      </section>

      <section className="workspace-section" aria-labelledby="skills-title">
        <div className="workspace-section-heading">
          <div><h2 id="skills-title">Skills in focus</h2><p>Keep building on the areas in your learning plan.</p></div>
          <Link className="workspace-text-link" to="/plan">Open learning plan <ArrowRight size={16} /></Link>
        </div>
        <div className="workspace-skill-list">
          <article className="workspace-card workspace-skill-row"><div><h3>Speaking pace</h3><p>142 WPM · within your target range</p></div><span className="workspace-positive"><ArrowUpRight size={15} /> Improving</span><div className="workspace-progress-track"><span style={{ width: "78%" }} /></div></article>
          <article className="workspace-card workspace-skill-row"><div><h3>Filler words</h3><p>5 per minute · target is under 3%</p></div><span className="workspace-attention"><ArrowDownRight size={15} /> Focus area</span><div className="workspace-progress-track"><span style={{ width: "54%" }} /></div></article>
          <article className="workspace-card workspace-skill-row"><div><h3>Eye contact</h3><p>72% · approaching your 80-90% target</p></div><span className="workspace-positive"><ArrowUpRight size={15} /> Improving</span><div className="workspace-progress-track"><span style={{ width: "72%" }} /></div></article>
        </div>
      </section>
    </WorkspacePageLayout>
  );
};
