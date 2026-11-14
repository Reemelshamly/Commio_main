import React from "react";
import { ArrowRight, Check, Clock3, Target } from "lucide-react";
import { Link } from "react-router-dom";
import { WorkspacePageLayout } from "../components/WorkspacePageLayout";

const metrics = [
  { title: "Speaking Pace", value: "142", unit: "WPM", target: "Target: 120-160 WPM", progress: 78 },
  { title: "Filler Words", value: "5", unit: "per minute", target: "Target: under 3%", progress: 83 },
  { title: "Eye Contact", value: "72", unit: "%", target: "Target: 80-90%", progress: 72 },
];

const modules = [
  { title: "Find Your Natural Pace", description: "Learn to speak at the right speed for clarity and confidence.", duration: "3 min", priority: "High" },
  { title: "Eliminate Filler Words", description: 'Replace "um", "uh", and other fillers with powerful pauses.', duration: "4 min", priority: "Medium" },
  { title: "Master Eye Contact", description: "Build natural eye contact and connect with your audience.", duration: "3 min", priority: "Low" },
  { title: "Improve Body Language", description: "Use confident posture and gestures to reinforce your message.", duration: "3 min", priority: "Low" },
];

export const LearningPlan: React.FC = () => (
  <WorkspacePageLayout
    eyebrow="Your learning plan"
    title="Training Plan"
    description="Build your confidence. Improve your delivery. Make every word count."
  >
    <section className="workspace-overview" aria-labelledby="journey-title">
      <div className="workspace-overview-copy">
        <span className="workspace-icon"><Target size={22} /></span>
        <div>
          <h2 id="journey-title">Your communication journey</h2>
          <p>Keep practicing to strengthen your communication skills.</p>
        </div>
      </div>
      <div className="workspace-overview-progress">
        <div className="workspace-progress-heading"><span>Plan progress</span><strong>62%</strong></div>
        <div className="workspace-progress-track" role="progressbar" aria-label="Plan progress" aria-valuenow={62} aria-valuemin={0} aria-valuemax={100}>
          <span style={{ width: "62%" }} />
        </div>
        <span className="workspace-caption">You’re building a steady practice habit</span>
      </div>
    </section>

    <section className="workspace-section" aria-labelledby="plan-progress-title">
      <div className="workspace-section-heading">
        <div>
          <h2 id="plan-progress-title">Your Progress</h2>
          <p>A quick look at the areas you’re currently working on.</p>
        </div>
        <Link className="workspace-text-link" to="/progress">View all progress <ArrowRight size={16} /></Link>
      </div>
      <div className="workspace-metric-grid">
        {metrics.map((metric) => (
          <article className="workspace-card workspace-metric" key={metric.title}>
            <div className="workspace-metric-heading">
              <h3>{metric.title}</h3>
              <span>{metric.progress}%</span>
            </div>
            <p className="workspace-target">{metric.target}</p>
            <div className="workspace-metric-value">{metric.value}<small>{metric.unit}</small></div>
            <div className="workspace-progress-track" role="progressbar" aria-label={`${metric.title} progress`} aria-valuenow={metric.progress} aria-valuemin={0} aria-valuemax={100}>
              <span style={{ width: `${metric.progress}%` }} />
            </div>
            <span className="workspace-caption">toward your target</span>
          </article>
        ))}
      </div>
    </section>

    <section className="workspace-section" aria-labelledby="modules-title">
      <div className="workspace-section-heading">
        <div>
          <h2 id="modules-title">Training Modules</h2>
          <p>Small, focused steps tailored to your current goals.</p>
        </div>
      </div>
      <div className="workspace-module-list">
        {modules.map((module, index) => (
          <article className="workspace-card workspace-module" key={module.title}>
            <span className={`workspace-module-number priority-${module.priority.toLowerCase()}`}>{index + 1}</span>
            <div className="workspace-module-copy">
              <h3>{module.title}</h3>
              <p>{module.description}</p>
              <span className="workspace-caption"><Clock3 size={14} /> {module.duration}</span>
            </div>
            <span className={`workspace-priority priority-${module.priority.toLowerCase()}`}>{module.priority} priority</span>
            <Link className="workspace-button workspace-button-secondary" to="/exercises">Explore exercises</Link>
          </article>
        ))}
      </div>
      <div className="workspace-note"><Check size={16} /> Your plan is designed to grow with each practice session.</div>
    </section>
  </WorkspacePageLayout>
);
