import React, { useMemo, useState } from "react";
import { ArrowRight, AudioLines, BookOpen, Check, Clock3, Eye, FileText, MessageSquare, Mic, Search, UserRound } from "lucide-react";
import { Link } from "react-router-dom";
import { WorkspacePageLayout } from "../components/WorkspacePageLayout";

const categories = ["All", "Voice", "Speech", "Presence", "Content"] as const;
type ExerciseCategory = (typeof categories)[number];

const exercises: Array<{ title: string; category: Exclude<ExerciseCategory, "All">; description: string; duration: string; icon: React.ReactNode }> = [
  { title: "Pace Control", category: "Voice", description: "Practice a calm, consistent speaking pace with short timed phrases.", duration: "3 min", icon: <AudioLines size={20} /> },
  { title: "Pause with Purpose", category: "Speech", description: "Use intentional pauses to make your key points easier to follow.", duration: "4 min", icon: <MessageSquare size={20} /> },
  { title: "Steady Eye Contact", category: "Presence", description: "Build a natural rhythm of looking up and connecting with your audience.", duration: "3 min", icon: <Eye size={20} /> },
  { title: "Structure Your Story", category: "Content", description: "Shape an answer with a clear beginning, key point, and takeaway.", duration: "5 min", icon: <FileText size={20} /> },
  { title: "Voice Warm-up", category: "Voice", description: "Warm up your voice and add energy before a presentation or interview.", duration: "2 min", icon: <Mic size={20} /> },
  { title: "Confident Introduction", category: "Presence", description: "Introduce yourself with open posture and a clear, confident first line.", duration: "4 min", icon: <UserRound size={20} /> },
];

export const Exercises: React.FC = () => {
  const [category, setCategory] = useState<ExerciseCategory>("All");
  const [query, setQuery] = useState("");
  const [activeExercise, setActiveExercise] = useState<string | null>(null);
  const [completed, setCompleted] = useState<string[]>([]);

  const visibleExercises = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    return exercises.filter((exercise) => (
      (category === "All" || exercise.category === category)
      && (!normalizedQuery || `${exercise.title} ${exercise.category} ${exercise.description}`.toLowerCase().includes(normalizedQuery))
    ));
  }, [category, query]);

  const selectedExercise = exercises.find((exercise) => exercise.title === activeExercise);

  const markCompleted = () => {
    if (!activeExercise || completed.includes(activeExercise)) return;
    setCompleted((previous) => [...previous, activeExercise]);
    setActiveExercise(null);
  };

  return (
    <WorkspacePageLayout
      eyebrow="Communication practice"
      title="Exercises"
      description="Practice focused skills and build stronger communication habits."
    >
      <section className="workspace-hero">
        <div>
          <span className="workspace-eyebrow">Build your skills</span>
          <h2>Build Your Communication Skills</h2>
          <p>Short, focused exercises to help you speak with more confidence, clarity, and genuine human impact.</p>
          <Link className="workspace-button workspace-button-primary" to="/plan">See your learning plan <ArrowRight size={16} /></Link>
        </div>
        <div className="workspace-hero-art" aria-hidden="true">
          <span><MessageSquare size={34} /></span>
          <span><MessageSquare size={26} /></span>
          <i />
        </div>
      </section>

      <section className="workspace-section" aria-labelledby="exercise-list-title">
        <div className="workspace-section-heading workspace-exercises-heading">
          <div>
            <h2 id="exercise-list-title">Explore All Exercises</h2>
            <p>Choose a skill and practice at your own pace.</p>
          </div>
          <label className="workspace-search">
            <Search size={17} />
            <span className="sr-only">Search exercises</span>
            <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search exercises or skills..." />
          </label>
        </div>

        <div className="workspace-filter-list" aria-label="Filter exercises">
          {categories.map((item) => (
            <button
              className={`workspace-filter${category === item ? " selected" : ""}`}
              key={item}
              type="button"
              aria-pressed={category === item}
              onClick={() => setCategory(item)}
            >
              {item === "All" ? <BookOpen size={15} /> : null}{item}
            </button>
          ))}
        </div>

        {visibleExercises.length > 0 ? (
          <div className="workspace-exercise-grid">
            {visibleExercises.map((exercise) => {
              const isCompleted = completed.includes(exercise.title);
              return (
                <article className="workspace-card workspace-exercise-card" key={exercise.title}>
                  <div className="workspace-exercise-top">
                    <span className="workspace-icon">{exercise.icon}</span>
                    <span className="workspace-category">{exercise.category}</span>
                  </div>
                  <h3>{exercise.title}</h3>
                  <p>{exercise.description}</p>
                  <div className="workspace-exercise-footer">
                    <span className="workspace-caption"><Clock3 size={14} /> {exercise.duration}</span>
                    <button className={`workspace-button ${isCompleted ? "workspace-button-done" : "workspace-button-secondary"}`} type="button" onClick={() => setActiveExercise(exercise.title)}>
                      {isCompleted ? <><Check size={15} /> Review</> : "Start practice"}
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        ) : (
          <div className="workspace-empty-state">
            <Search size={22} />
            <h3>No exercises found</h3>
            <p>Try another search or choose a different skill category.</p>
          </div>
        )}
      </section>

      {selectedExercise && (
        <div className="workspace-modal-backdrop" onClick={() => setActiveExercise(null)}>
          <section className="workspace-modal" role="dialog" aria-modal="true" aria-labelledby="practice-dialog-title" onClick={(event) => event.stopPropagation()}>
            <button className="workspace-modal-close" type="button" aria-label="Close practice" onClick={() => setActiveExercise(null)}>×</button>
            <span className="workspace-icon">{selectedExercise.icon}</span>
            <span className="workspace-category">{selectedExercise.category} · {selectedExercise.duration}</span>
            <h2 id="practice-dialog-title">{selectedExercise.title}</h2>
            <p>{selectedExercise.description}</p>
            <div className="workspace-practice-prompt">
              <strong>Your practice prompt</strong>
              <span>Take a moment to try this skill in your own words. When you’re finished, mark the exercise complete.</span>
            </div>
            <div className="workspace-modal-actions">
              <button className="workspace-button workspace-button-secondary" type="button" onClick={() => setActiveExercise(null)}>Close</button>
              <button className="workspace-button workspace-button-primary" type="button" onClick={markCompleted}>Mark complete <Check size={16} /></button>
            </div>
          </section>
        </div>
      )}
    </WorkspacePageLayout>
  );
};
