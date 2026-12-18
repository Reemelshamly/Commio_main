import React, { useMemo, useState, useEffect, useRef } from "react";
import {
  ArrowRight,
  Check,
  CheckCircle2,
  ClipboardList,
  HeartHandshake,
  Briefcase,
  Target,
  Lightbulb,
  Mic,
  Plus,
  RotateCcw,
  Save,
  Sparkles,
  Timer,
  Square,
  Flame,
  Award,
} from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import { WorkspacePageLayout } from "../components/WorkspacePageLayout";
import type { PostInterviewReportData } from "../components/PostInterviewReport";
import {
  deriveCoachingGoals,
  derivePersonalizedCoachingBrief,
  getPracticeScenario,
  getPersonalizedPracticeScenario,
  readCoachingPlans,
  readCoachingSource,
  saveCoachingPlans,
  type CoachingGoal,
  type CoachingPlan,
  type CoachingSessionRecord,
  type CoachingSource,
} from "../lib/personal-coaching";
import "../styles/personal-coaching.css";

export interface CoachArchetype {
  id: "supportive" | "executive" | "technical";
  name: string;
  roleTitle: string;
  badge: string;
  avatarIcon: "supportive" | "executive" | "technical";
  tagline: string;
  description: string;
  accentColor: string;
  bgLight: string;
  borderColor: string;
  feedbackStyle: string;
}

export const COACH_ARCHETYPES: CoachArchetype[] = [
  {
    id: "supportive",
    name: "Alex",
    roleTitle: "The Supportive Mentor",
    badge: "🤝 Confidence & Foundation",
    avatarIcon: "supportive",
    tagline: "Encouraging, builds confidence, ideal for beginners.",
    description: "Focuses on positive reinforcement, calm pacing, authentic delivery, and reducing interview anxiety with warm, constructive cues.",
    accentColor: "#0da998",
    bgLight: "rgba(13, 169, 152, 0.08)",
    borderColor: "#a6ede2",
    feedbackStyle: "Empathetic, encouraging, grounded",
  },
  {
    id: "executive",
    name: "Marcus",
    roleTitle: "The Executive Interviewer",
    badge: "💼 Business Impact & Brevity",
    avatarIcon: "executive",
    tagline: "Direct, focuses on business impact, metrics, and brevity.",
    description: "Evaluates your answers through the lens of leadership, commercial ROI, concise communication, and commanding presence.",
    accentColor: "#2563eb",
    bgLight: "rgba(37, 99, 235, 0.08)",
    borderColor: "#bfdbfe",
    feedbackStyle: "Direct, metric-driven, bottom-line focused",
  },
  {
    id: "technical",
    name: "Elena",
    roleTitle: "The Technical Specialist",
    badge: "🎯 Depth & Trade-offs",
    avatarIcon: "technical",
    tagline: "Probes for engineering depth, trade-offs, and edge cases.",
    description: "Examines technical accuracy, architectural choices, system trade-offs, and how clearly you defend decisions under scrutiny.",
    accentColor: "#7c3aed",
    bgLight: "rgba(124, 58, 237, 0.08)",
    borderColor: "#ddd6fe",
    feedbackStyle: "Analytical, rigorous, depth-oriented",
  },
];

export interface CoachEvaluation {
  score: number;
  archetypeId: CoachArchetype["id"];
  coachName: string;
  coachTitle: string;
  personaSummary: string;
  strengths: string[];
  improvements: string[];
  modelAnswer: string;
  starStatus: {
    situation: boolean;
    task: boolean;
    action: boolean;
    result: boolean;
  };
  wordCount: number;
  pacingWpm: number;
  durationSeconds: number;
}

function makeId(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function currentIsoTime(): string {
  return new Date().toISOString();
}

function activityForSkill(skill: string): string {
  const activities: Record<string, string> = {
    "Speaking rate": "Steady-pace answer with deliberate pauses",
    "Filler words": "Spontaneous answer with pause replacement",
    "Answer structure": "Situation, action, and result answer (STAR)",
    "Answer clarity": "Plain-language explanation",
    "Answer specificity": "Evidence-backed example",
    "Eye contact": "Camera-facing answer practice",
    Posture: "Stable posture and presence practice",
    "Facial expression": "Natural expression and emphasis practice",
    Pronunciation: "Clear articulation exercise",
    Conciseness: "One-minute accomplishment summary",
    "Follow-up handling": "Follow-up and pushback response",
    "Confidence & delivery": "Confident role introduction",
  };
  return activities[skill] ?? `Focused ${skill.toLowerCase()} practice`;
}

function evaluateStarElements(text: string) {
  const clean = text.toLowerCase();
  const situation = /(when|at|during|project|team|client|situation|company|system|background|in my previous)/i.test(clean);
  const task = /(task|needed to|had to|responsible|goal|objective|challenge|issue|problem|bottleneck|requirement)/i.test(clean);
  const action = /(i decided|i built|i designed|i led|i created|i implemented|i analyzed|i worked|my approach|i resolved|i optimized|i coordinated|i took the initiative)/i.test(clean);
  const result = /(result|outcome|impact|increased|improved|reduced|percent|%|delivered|saved|achieved|success|metric|revenue|latency)/i.test(clean);
  return { situation, task, action, result };
}

function generateCoachEvaluation(
  text: string,
  skill: string,
  archetype: CoachArchetype,
  durationSeconds: number,
  report?: PostInterviewReportData
): CoachEvaluation {
  const words = text.trim().split(/\s+/).filter(Boolean);
  const wordCount = words.length;
  const effectiveDuration = Math.max(durationSeconds, 8);
  const pacingWpm = Math.round((wordCount / effectiveDuration) * 60) || 120;
  const starStatus = evaluateStarElements(text);

  let coveredCount = 0;
  if (starStatus.situation) coveredCount++;
  if (starStatus.task) coveredCount++;
  if (starStatus.action) coveredCount++;
  if (starStatus.result) coveredCount++;

  let baseScore = 65;
  if (wordCount >= 30) baseScore += 10;
  if (wordCount >= 60) baseScore += 8;
  baseScore += coveredCount * 4;
  if (pacingWpm >= 110 && pacingWpm <= 155) baseScore += 5;
  const score = Math.min(96, Math.max(55, baseScore));

  let personaSummary = "";
  let strengths: string[] = [];
  let improvements: string[] = [];
  let modelAnswer = "";

  if (archetype.id === "supportive") {
    personaSummary = `Warm and grounded delivery! You expressed genuine ownership over the ${skill.toLowerCase()}, and your voice felt calm and authentic. With just a slight polish on the outcome, this will stand out.`;
    strengths = [
      "Natural and engaging conversational tone that builds immediate trust.",
      starStatus.action
        ? "Clear articulation of your personal ownership and steps taken."
        : "Good composure and steady speaking cadence throughout.",
    ];
    improvements = [
      starStatus.result
        ? "Emphasize the positive impact with even more confidence."
        : "Remember to close with the positive result or what you learned from this experience.",
      pacingWpm > 150
        ? "Take a gentle breath between your sentences to let key points land."
        : "Keep practicing aloud to build effortless muscle memory for this story.",
    ];
    modelAnswer = `At my previous company, our team faced a sudden regression right before launch. My task was to stabilize the pipeline. I coordinated a quick triage, implemented targeted test coverage, and we shipped on schedule with zero customer-facing errors.`;
  } else if (archetype.id === "executive") {
    personaSummary = `Direct and substantive opening, but executive interviewers want the bottom-line ROI within the first 20 seconds. Make sure your business impact is quantified.`;
    strengths = [
      pacingWpm <= 145
        ? "Crisp, unhurried cadence with strong executive presence."
        : "Concise sentences without excessive filler words.",
      starStatus.result
        ? "Good attempt at stating the outcome and business value."
        : "Stated the core challenge upfront without wandering backstory.",
    ];
    improvements = [
      starStatus.result
        ? "Quantify your result with specific metrics (e.g. '% efficiency gained', '$ saved', 'time saved')."
        : "Missing bottom-line results. Always end with the quantifiable business metric or strategic outcome.",
      "Lead with the high-level impact before diving into operational details.",
    ];
    modelAnswer = `When our client onboarding experienced a 30% drop-off, I spearheaded a revised checkout flow and automated KYC verification. Within two months, conversion rebounded by 24%, accelerating $450K in ARR.`;
  } else {
    // technical
    personaSummary = `Solid technical framing. You addressed the core problem well; now elevate your answer by explaining the architectural trade-offs and why your chosen solution was superior.`;
    strengths = [
      starStatus.task
        ? "Accurate diagnosis of the technical complexity and problem scope."
        : "Clear technical vocabulary and methodical reasoning.",
      starStatus.action
        ? "Specifically highlighted your individual implementation steps."
        : "Systematic breakdown of the challenge.",
    ];
    improvements = [
      "Explicitly mention at least one trade-off (e.g. latency vs. throughput, caching vs. consistency).",
      starStatus.result
        ? "Tie the technical performance metric back to system reliability."
        : "State the measurable technical metric achieved (e.g. 'reduced P99 latency by 35ms').",
    ];
    modelAnswer = `Faced with intermittent API timeouts during peak traffic, I profiled our database query patterns and identified N+1 query overhead. I introduced a Redis read-through cache and batched queries, decreasing database CPU utilization by 42% and eliminating timeouts.`;
  }

  if (report) {
    const reportFeedback = [
      ...report.improvements,
      ...report.coachingRecommendations,
    ].filter((item) => {
      const normalized = item.toLowerCase();
      const skillTerms = skill.toLowerCase().split(/[\s&]+/).filter((term) => term.length > 3);
      return skillTerms.some((term) => normalized.includes(term));
    });
    if (reportFeedback.length) {
      improvements = [
        `Interview-specific correction: ${reportFeedback[0]}`,
        ...improvements.slice(0, 1),
      ];
    }
  }

  return {
    score,
    archetypeId: archetype.id,
    coachName: archetype.name,
    coachTitle: archetype.roleTitle,
    personaSummary,
    strengths,
    improvements,
    modelAnswer,
    starStatus,
    wordCount,
    pacingWpm,
    durationSeconds,
  };
}

export const Coaching: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const activeTab = (searchParams.get("tab") as "studio" | "plans") ?? "studio";

  // Data loading
  const [source] = useState<CoachingSource | null>(() => {
    try {
      return readCoachingSource();
    } catch {
      return null;
    }
  });

  const [plans, setPlans] = useState<CoachingPlan[]>(() => {
    try {
      return readCoachingPlans();
    } catch {
      return [];
    }
  });

  const recommendedGoals = useMemo(() => {
    return source ? deriveCoachingGoals(source.report) : [];
  }, [source]);

  const personalizedBrief = useMemo(() => {
    return source ? derivePersonalizedCoachingBrief(source.report) : null;
  }, [source]);

  const [selectedGoals, setSelectedGoals] = useState<CoachingGoal[]>(() => {
    const fromReport = recommendedGoals.filter((g) => g.priority !== "Explore");
    if (fromReport.length) return fromReport;
    if (recommendedGoals.length) return recommendedGoals.slice(0, 3);
    return [
      {
        id: "goal-structure",
        skill: "Answer structure",
        currentScore: 72,
        targetScore: 85,
        priority: "High",
        reason: "Practice structuring behavioral answers using the STAR framework.",
      },
      {
        id: "goal-filler",
        skill: "Filler words",
        currentScore: 68,
        targetScore: 85,
        priority: "High",
        reason: "Eliminate filler sounds ('um', 'like') by substituting purposeful pauses.",
      },
      {
        id: "goal-specificity",
        skill: "Answer specificity",
        currentScore: 78,
        targetScore: 88,
        priority: "Medium",
        reason: "Quantify your achievements with concrete metrics and evidence.",
      },
    ];
  });

  // Active Coach Archetype
  const [activeArchetypeId, setActiveArchetypeId] = useState<CoachArchetype["id"]>("supportive");
  const activeArchetype = useMemo(
    () => COACH_ARCHETYPES.find((a) => a.id === activeArchetypeId) ?? COACH_ARCHETYPES[0],
    [activeArchetypeId]
  );

  // Practice Skill & Scenario
  const availableSkills = useMemo(() => {
    const list = selectedGoals.map((g) => g.skill);
    return list.length ? list : ["Answer structure", "Filler words", "Answer specificity", "Speaking rate", "Follow-up handling"];
  }, [selectedGoals]);

  const [selectedSkill, setSelectedSkill] = useState<string>(() => availableSkills[0] || "Answer structure");

  const promptScenario = useMemo(() => {
    return source
      ? getPersonalizedPracticeScenario(selectedSkill, source.report)
      : getPracticeScenario(selectedSkill, "Question Practice", "Intermediate");
  }, [selectedSkill, source]);

  // Practice Response & Audio Recording State
  const [practiceResponse, setPracticeResponse] = useState<string>("");
  const [isRecording, setIsRecording] = useState<boolean>(false);
  const [recordingSeconds, setRecordingSeconds] = useState<number>(0);
  const [isEvaluating, setIsEvaluating] = useState<boolean>(false);
  const [evaluation, setEvaluation] = useState<CoachEvaluation | null>(null);
  const [attemptNumber, setAttemptNumber] = useState<number>(1);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [speechSupported, setSpeechSupported] = useState<boolean>(true);

  // Custom Goal input
  const [customGoalInput, setCustomGoalInput] = useState("");

  const recognitionRef = useRef<any>(null);
  const timerRef = useRef<any>(null);

  // Check speech recognition support
  useEffect(() => {
    const SpeechRecognition =
      (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setSpeechSupported(false);
    }
  }, []);

  // Timer for recording
  useEffect(() => {
    if (isRecording) {
      timerRef.current = setInterval(() => {
        setRecordingSeconds((prev) => prev + 1);
      }, 1000);
    } else {
      if (timerRef.current) clearInterval(timerRef.current);
    }
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [isRecording]);

  // Clean up speech recognition on unmount
  useEffect(() => {
    return () => {
      if (recognitionRef.current) {
        try {
          recognitionRef.current.stop();
        } catch {
          // ignore
        }
      }
    };
  }, []);

  // Real-time STAR detection as candidate types or speaks
  const starStatus = useMemo(() => {
    return evaluateStarElements(practiceResponse);
  }, [practiceResponse]);

  const wordCount = useMemo(() => {
    return practiceResponse.trim().split(/\s+/).filter(Boolean).length;
  }, [practiceResponse]);

  // Start / Stop speech recording
  const toggleRecording = () => {
    if (isRecording) {
      // Stop
      if (recognitionRef.current) {
        try {
          recognitionRef.current.stop();
        } catch {
          // ignore
        }
      }
      setIsRecording(false);
    } else {
      // Start
      const SpeechRecognition =
        (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
      if (SpeechRecognition) {
        try {
          const recognition = new SpeechRecognition();
          recognition.continuous = true;
          recognition.interimResults = true;
          recognition.lang = "en-US";

          recognition.onresult = (event: any) => {
            let fullText = "";
            for (let i = 0; i < event.results.length; i++) {
              fullText += event.results[i][0].transcript + " ";
            }
            setPracticeResponse(fullText.trim());
          };

          recognition.onerror = (err: any) => {
            console.warn("Speech recognition error:", err);
            setIsRecording(false);
          };

          recognition.onend = () => {
            setIsRecording(false);
          };

          recognition.start();
          recognitionRef.current = recognition;
          setIsRecording(true);
          setRecordingSeconds(0);
        } catch (err) {
          console.warn("Speech recognition failed to initialize:", err);
          setIsRecording(true);
          setRecordingSeconds(0);
        }
      } else {
        // Fallback simulated recording
        setIsRecording(true);
        setRecordingSeconds(0);
      }
    }
  };

  // Run AI Coach Evaluation
  const handleGetFeedback = () => {
    if (!practiceResponse.trim()) return;
    if (isRecording) {
      toggleRecording();
    }
    setIsEvaluating(true);
    setTimeout(() => {
      const result = generateCoachEvaluation(
        practiceResponse,
        selectedSkill,
        activeArchetype,
        recordingSeconds,
        source?.report
      );
      setEvaluation(result);
      setIsEvaluating(false);
    }, 450);
  };

  // The "TRY AGAIN" Iterative Loop
  const handleTryAgain = () => {
    setAttemptNumber((prev) => prev + 1);
    setPracticeResponse("");
    setRecordingSeconds(0);
    setEvaluation(null);
    setSavedNotice(null);
  };

  // Save Attempt to Plan
  const handleSaveAttempt = () => {
    if (!evaluation) return;
    const newRecord: CoachingSessionRecord = {
      id: makeId("session"),
      skill: selectedSkill,
      sessionType: "Sparring Drill",
      difficulty: "Intermediate",
      mode: activeArchetype.roleTitle,
      persona: activeArchetype.name,
      completedAt: currentIsoTime(),
    };

    let targetPlan = plans[0];
    let nextPlans: CoachingPlan[];
    if (targetPlan) {
      targetPlan = {
        ...targetPlan,
        sessions: [...targetPlan.sessions, newRecord],
      };
      nextPlans = plans.map((p) => (p.id === targetPlan.id ? targetPlan : p));
    } else {
      targetPlan = {
        id: makeId("plan"),
        name: "My Personal Coaching Plan",
        createdAt: currentIsoTime(),
        sourceInterview: source?.interviewTitle || "AI Coaching Studio",
        goals: selectedGoals,
        sessions: [newRecord],
        requirements: "Practice sessions focused on STAR answer framework.",
      };
      nextPlans = [targetPlan];
    }

    try {
      saveCoachingPlans(nextPlans);
      setPlans(nextPlans);
      setSavedNotice("Session saved to your Coaching Plan!");
      setTimeout(() => setSavedNotice(null), 3000);
    } catch {
      // ignore
    }
  };

  const handleTabChange = (tab: "studio" | "plans") => {
    const params = new URLSearchParams(searchParams);
    params.set("tab", tab);
    setSearchParams(params);
  };

  const formatTimer = (seconds: number) => {
    const mins = Math.floor(seconds / 60);
    const secs = seconds % 60;
    return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  };

  return (
    <WorkspacePageLayout
      eyebrow="PERSONAL DEVELOPMENT"
      title="AI Coaching Studio"
      description="Refine your interview answers with real-time speech feedback, STAR scaffolding, and tailored mentor archetypes."
    >
      <div className="personal-coaching">
        {/* TOP TAB NAVIGATION */}
        <div className="coach-tabs-nav">
          <button
            type="button"
            className={`coach-nav-tab${activeTab === "studio" ? " active" : ""}`}
            onClick={() => handleTabChange("studio")}
          >
            <Sparkles size={16} />
            <span>Interactive Sparring Studio</span>
          </button>
          <button
            type="button"
            className={`coach-nav-tab${activeTab === "plans" ? " active" : ""}`}
            onClick={() => handleTabChange("plans")}
          >
            <ClipboardList size={16} />
            <span>Goals & Saved Plans ({plans.length})</span>
          </button>
        </div>

        {/* TAB 1: SPARRING STUDIO */}
        {activeTab === "studio" && (
          <div className="coaching-studio-wrap">
            {source && personalizedBrief && (
              <section className="personalized-coaching-brief" aria-label="Feedback from your interview">
                <div className="personalized-brief-header">
                  <div>
                    <span className="workspace-eyebrow">YOUR INTERVIEW FEEDBACK</span>
                    <h2>{source.role ? `${source.role} Coaching Priority` : "Personal Coaching Priority"}</h2>
                  </div>
                  {personalizedBrief.overallScore !== null && (
                    <div className="personalized-brief-score">
                      <strong>{personalizedBrief.overallScore}</strong>
                      <span>/100 overall</span>
                    </div>
                  )}
                </div>

                {personalizedBrief.summary && (
                  <p className="personalized-brief-summary">{personalizedBrief.summary}</p>
                )}

                <div className="personalized-brief-grid">
                  <div>
                    <h3>Start with these gaps</h3>
                    <ul>
                      {(personalizedBrief.improvements.length
                        ? personalizedBrief.improvements
                        : personalizedBrief.recommendations
                      ).slice(0, 3).map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>
                  <div>
                    <h3>Coach action plan</h3>
                    <ul>
                      {(personalizedBrief.recommendations.length
                        ? personalizedBrief.recommendations
                        : personalizedBrief.weakQuestions.map((item) => item.feedback)
                      ).slice(0, 3).map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>
                </div>

                {personalizedBrief.weakQuestions.length > 0 && (
                  <div className="personalized-weak-questions">
                    <h3>Answer areas to retrain</h3>
                    {personalizedBrief.weakQuestions.map((item) => (
                      <div key={item.question}>
                        <strong>{item.question}</strong>
                        <span>{item.feedback}</span>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            )}

            {/* 1. THREE COACH ARCHETYPES SELECTOR */}
            <section className="coach-archetypes-section">
              <div className="coach-section-header">
                <div>
                  <h2>Select Your AI Coach Archetype</h2>
                  <p>Choose the personality and evaluation focus for your practice attempts.</p>
                </div>
              </div>

              <div className="archetypes-grid">
                {COACH_ARCHETYPES.map((arch) => {
                  const isSelected = activeArchetypeId === arch.id;
                  return (
                    <div
                      key={arch.id}
                      className={`archetype-card${isSelected ? " selected" : ""}`}
                      onClick={() => {
                        setActiveArchetypeId(arch.id);
                        if (evaluation) {
                          // update feedback with new persona
                          setEvaluation(
                            generateCoachEvaluation(
                              practiceResponse || evaluation.modelAnswer,
                              selectedSkill,
                              arch,
                              recordingSeconds || 25,
                              source?.report
                            )
                          );
                        }
                      }}
                      role="button"
                      tabIndex={0}
                    >
                      <div className="archetype-top">
                        <div className={`archetype-icon-box ${arch.id}`}>
                          {arch.id === "supportive" && <HeartHandshake size={22} />}
                          {arch.id === "executive" && <Briefcase size={22} />}
                          {arch.id === "technical" && <Target size={22} />}
                        </div>
                        <span className="archetype-badge">{arch.badge}</span>
                      </div>

                      <h3 className="archetype-title">
                        {arch.name} · {arch.roleTitle}
                      </h3>
                      <p className="archetype-tagline">{arch.tagline}</p>
                      <p className="archetype-desc">{arch.description}</p>
                    </div>
                  );
                })}
              </div>
            </section>

            {/* 2. PRACTICE SCENARIO & DRILL SETUP */}
            <section className="coach-drill-setup">
              <div className="drill-control-bar">
                <div className="drill-skill-selector">
                  <label htmlFor="drillSkill">Target Skill:</label>
                  <select
                    id="drillSkill"
                    className="drill-select"
                    value={selectedSkill}
                    onChange={(e) => {
                      setSelectedSkill(e.target.value);
                      setPracticeResponse("");
                      setEvaluation(null);
                      setAttemptNumber(1);
                    }}
                  >
                    {availableSkills.map((s) => (
                      <option key={s} value={s}>
                        {s}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="drill-coach-pill">
                  <span>Active Coach:</span>
                  <strong>
                    {activeArchetype.name} ({activeArchetype.roleTitle})
                  </strong>
                </div>

                {attemptNumber > 1 && (
                  <div className="drill-attempt-pill">
                    <Flame size={14} />
                    <span>Attempt #{attemptNumber}</span>
                  </div>
                )}
              </div>

              {/* PRACTICE PROMPT BOX */}
              <div className="drill-prompt-box">
                <span className="drill-prompt-badge">PRACTICE PROMPT</span>
                <h3>{promptScenario}</h3>
                <p className="drill-prompt-hint">
                  {selectedSkill.toLowerCase().includes("structure") ||
                  selectedSkill.toLowerCase().includes("follow")
                    ? "Deliver your answer with clear structure. Set the context, explain your action, and quantify the result."
                    : `Focus on ${selectedSkill.toLowerCase()}. Speak aloud naturally as if directly answering ${activeArchetype.name}.`}
                </p>
              </div>

              {/* 3. STRUCTURED FRAMEWORK SCAFFOLDING (STAR METHOD CHIPS) */}
              <div className="star-scaffolding-bar">
                <div className="star-scaffold-title">
                  <span>STAR Framework</span>
                  <small>Real-time detection as you speak</small>
                </div>

                <div className="star-chips-row">
                  <div
                    className={`star-chip${starStatus.situation ? " completed" : ""}`}
                    title="Situation: Set the scene and background"
                  >
                    <span className="star-letter">S</span>
                    <span className="star-name">Situation</span>
                    {starStatus.situation && <Check size={13} className="star-check" />}
                  </div>

                  <div
                    className={`star-chip${starStatus.task ? " completed" : ""}`}
                    title="Task: The specific challenge or responsibility"
                  >
                    <span className="star-letter">T</span>
                    <span className="star-name">Task</span>
                    {starStatus.task && <Check size={13} className="star-check" />}
                  </div>

                  <div
                    className={`star-chip${starStatus.action ? " completed" : ""}`}
                    title="Action: What YOU specifically did and led"
                  >
                    <span className="star-letter">A</span>
                    <span className="star-name">Action</span>
                    {starStatus.action && <Check size={13} className="star-check" />}
                  </div>

                  <div
                    className={`star-chip${starStatus.result ? " completed" : ""}`}
                    title="Result: Quantifiable metric, outcome, or lesson"
                  >
                    <span className="star-letter">R</span>
                    <span className="star-name">Result</span>
                    {starStatus.result && <Check size={13} className="star-check" />}
                  </div>
                </div>
              </div>

              {/* 4. VOICE RECORDING & TRANSCRIPTION ARENA */}
              <div className="voice-practice-arena">
                <div className="voice-controls-row">
                  <button
                    type="button"
                    className={`voice-mic-btn${isRecording ? " recording" : ""}`}
                    onClick={toggleRecording}
                  >
                    {isRecording ? <Square size={18} /> : <Mic size={18} />}
                    <span>{isRecording ? "Stop Recording" : "Record Voice Answer"}</span>
                  </button>

                  {/* WAVEFORM VISUALIZER */}
                  {isRecording ? (
                    <div className="waveform-box">
                      <div className="wave-bars">
                        <span className="wave-bar" />
                        <span className="wave-bar" />
                        <span className="wave-bar" />
                        <span className="wave-bar" />
                        <span className="wave-bar" />
                        <span className="wave-bar" />
                        <span className="wave-bar" />
                        <span className="wave-bar" />
                      </div>
                      <div className="wave-timer">
                        <span className="wave-recording-dot" />
                        <span>{formatTimer(recordingSeconds)}</span>
                      </div>
                    </div>
                  ) : (
                    <div className="voice-stats-strip">
                      <span className="stat-pill">
                        <Timer size={14} />
                        <span>{formatTimer(recordingSeconds)}</span>
                      </span>
                      <span className="stat-pill">
                        <span>{wordCount} words</span>
                      </span>
                      {wordCount > 15 && (
                        <span className="stat-pill speed">
                          <span>~{Math.round((wordCount / Math.max(recordingSeconds, 1)) * 60) || 120} wpm</span>
                        </span>
                      )}
                    </div>
                  )}

                  {practiceResponse.trim() && (
                    <button
                      type="button"
                      className="clear-text-btn"
                      onClick={() => {
                        setPracticeResponse("");
                        setRecordingSeconds(0);
                      }}
                    >
                      Clear
                    </button>
                  )}
                </div>

                {!speechSupported && (
                  <p className="voice-fallback-note">
                    Browser microphone transcription is not natively supported in this browser. You can type or paste your response directly into the box below.
                  </p>
                )}

                {/* EDITABLE TRANSCRIPTION / TEXTAREA */}
                <div className="transcription-container">
                  <textarea
                    className="transcription-input"
                    rows={6}
                    placeholder="Speak using the microphone button above, or type your answer here..."
                    value={practiceResponse}
                    onChange={(e) => setPracticeResponse(e.target.value)}
                  />
                </div>

                <div className="voice-submit-row">
                  <span className="voice-submit-hint">
                    Ready to evaluate? {activeArchetype.name} will analyze your answer structure and delivery.
                  </span>
                  <button
                    type="button"
                    className="workspace-button workspace-button-primary"
                    disabled={!practiceResponse.trim() || isEvaluating}
                    onClick={handleGetFeedback}
                  >
                    {isEvaluating ? (
                      <span>Analyzing answer…</span>
                    ) : (
                      <>
                        <span>Get Feedback from {activeArchetype.name}</span>
                        <Sparkles size={16} />
                      </>
                    )}
                  </button>
                </div>
              </div>

              {/* 5. INSTANT AI COACH EVALUATION & "TRY AGAIN" LOOP */}
              {evaluation && (
                <section className="coach-evaluation-card" aria-live="polite">
                  <div className="eval-header">
                    <div className="eval-coach-meta">
                      <div className={`eval-coach-avatar ${evaluation.archetypeId}`}>
                        {evaluation.archetypeId === "supportive" && <HeartHandshake size={20} />}
                        {evaluation.archetypeId === "executive" && <Briefcase size={20} />}
                        {evaluation.archetypeId === "technical" && <Target size={20} />}
                      </div>
                      <div>
                        <h3>
                          {evaluation.coachName}&apos;s Feedback · Attempt #{attemptNumber}
                        </h3>
                        <span className="eval-coach-role">{evaluation.coachTitle}</span>
                      </div>
                    </div>

                    <div className="eval-score-badge">
                      <Award size={18} />
                      <strong>{evaluation.score}</strong>
                      <span>/100</span>
                    </div>
                  </div>

                  {/* COACH SUMMARY QUOTE */}
                  <div className="eval-quote-box">
                    <p>&ldquo;{evaluation.personaSummary}&rdquo;</p>
                  </div>

                  {/* STAR COVERAGE SUMMARY */}
                  <div className="eval-star-grid">
                    <div className={`eval-star-stage${evaluation.starStatus.situation ? " ok" : " missing"}`}>
                      <span>[S] Situation</span>
                      <strong>{evaluation.starStatus.situation ? "Covered ✓" : "Needs context"}</strong>
                    </div>
                    <div className={`eval-star-stage${evaluation.starStatus.task ? " ok" : " missing"}`}>
                      <span>[T] Task</span>
                      <strong>{evaluation.starStatus.task ? "Covered ✓" : "Needs objective"}</strong>
                    </div>
                    <div className={`eval-star-stage${evaluation.starStatus.action ? " ok" : " missing"}`}>
                      <span>[A] Action</span>
                      <strong>{evaluation.starStatus.action ? "Covered ✓" : "Specify your action"}</strong>
                    </div>
                    <div className={`eval-star-stage${evaluation.starStatus.result ? " ok" : " missing"}`}>
                      <span>[R] Result</span>
                      <strong>{evaluation.starStatus.result ? "Covered ✓" : "Quantify outcome"}</strong>
                    </div>
                  </div>

                  {/* STRENGTHS & ADJUSTMENTS */}
                  <div className="eval-feedback-grid">
                    <div className="eval-feedback-col strengths">
                      <h4>
                        <CheckCircle2 size={16} /> Strengths
                      </h4>
                      <ul>
                        {evaluation.strengths.map((s, idx) => (
                          <li key={idx}>{s}</li>
                        ))}
                      </ul>
                    </div>

                    <div className="eval-feedback-col adjustments">
                      <h4>
                        <Target size={16} /> Focus for Next Take
                      </h4>
                      <ul>
                        {evaluation.improvements.map((imp, idx) => (
                          <li key={idx}>{imp}</li>
                        ))}
                      </ul>
                    </div>
                  </div>

                  {/* MODEL ANSWER */}
                  <div className="eval-model-answer">
                    <div className="model-answer-head">
                      <Lightbulb size={16} />
                      <strong>How {evaluation.coachName} Would Frame This:</strong>
                    </div>
                    <p>&ldquo;{evaluation.modelAnswer}&rdquo;</p>
                  </div>

                  {/* "TRY AGAIN" ITERATIVE ACTION BAR */}
                  <div className="eval-actions-bar">
                    <button
                      type="button"
                      className="try-again-btn"
                      onClick={handleTryAgain}
                    >
                      <RotateCcw size={16} />
                      <span>Re-record this answer (Take {attemptNumber + 1})</span>
                    </button>

                    <div className="eval-right-actions">
                      <button
                        type="button"
                        className="save-attempt-btn"
                        onClick={handleSaveAttempt}
                      >
                        <Save size={15} />
                        <span>Save to Plan</span>
                      </button>

                      <button
                        type="button"
                        className="next-drill-btn"
                        onClick={() => {
                          const currentIndex = availableSkills.indexOf(selectedSkill);
                          const nextSkill = availableSkills[(currentIndex + 1) % availableSkills.length];
                          setSelectedSkill(nextSkill);
                          handleTryAgain();
                        }}
                      >
                        <span>Next Drill</span>
                        <ArrowRight size={15} />
                      </button>
                    </div>
                  </div>

                  {savedNotice && <div className="eval-saved-toast">{savedNotice}</div>}
                </section>
              )}
            </section>
          </div>
        )}

        {/* TAB 2: PLANS & GOALS */}
        {activeTab === "plans" && (
          <div className="coaching-plans-wrap">
            {/* SOURCE BANNER */}
            {source ? (
              <section className="coaching-hero workspace-coach-hero">
                <div className="coaching-hero-icon">
                  <Sparkles size={25} />
                </div>
                <div className="coaching-hero-copy">
                  <span className="workspace-eyebrow">DERIVED FROM YOUR REPORT</span>
                  <h2>{source.role ? `${source.role} Interview Coaching` : "Personal Coaching Plan"}</h2>
                  <p>
                    Targeted recommendations based on your interview from{" "}
                    <strong>{new Date(source.createdAt).toLocaleDateString()}</strong>.
                  </p>
                </div>
                <div className="coaching-source">
                  <span>Source interview</span>
                  <strong>{source.interviewTitle}</strong>
                </div>
              </section>
            ) : (
              <section className="coaching-hero workspace-coach-hero">
                <div className="coaching-hero-icon">
                  <Target size={25} />
                </div>
                <div className="coaching-hero-copy">
                  <span className="workspace-eyebrow">COACHING DASHBOARD</span>
                  <h2>Build a personalized improvement plan.</h2>
                  <p>
                    Select key goals below, or run a live interview to generate automated baseline recommendations.
                  </p>
                  <Link className="workspace-button workspace-button-primary" to="/personal-interview">
                    Start Mock Interview <ArrowRight size={16} />
                  </Link>
                </div>
              </section>
            )}

            {/* RECOMMENDED GOALS */}
            <section className="workspace-section">
              <div className="workspace-section-heading">
                <div>
                  <h2>Active Coaching Goals</h2>
                  <p>Check the skills you want to prioritize in your AI sparring drills.</p>
                </div>
                <span className="coaching-count">{selectedGoals.length} Active</span>
              </div>

              <div className="coaching-goal-grid">
                {selectedGoals.map((goal) => (
                  <div className="coaching-goal-card selected" key={goal.id}>
                    <span className="coaching-goal-check">
                      <Check size={14} />
                    </span>
                    <span className="coaching-goal-body">
                      <span className="coaching-goal-heading">
                        <strong>{goal.skill}</strong>
                        <span className={`coaching-priority priority-${goal.priority.toLowerCase()}`}>
                          {goal.priority}
                        </span>
                      </span>
                      <span className="coaching-goal-metrics">
                        Current score: <b>{goal.currentScore ?? "—"}%</b> · Target:{" "}
                        <b>{goal.targetScore}%</b>
                      </span>
                      <span className="coaching-goal-reason">{goal.reason}</span>
                      <span className="coaching-goal-activity">
                        <Lightbulb size={13} /> {activityForSkill(goal.skill)}
                      </span>
                    </span>
                  </div>
                ))}
              </div>

              {/* ADD CUSTOM GOAL */}
              <form
                className="coaching-add-goal"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!customGoalInput.trim()) return;
                  const newGoal: CoachingGoal = {
                    id: makeId("goal"),
                    skill: customGoalInput.trim(),
                    currentScore: null,
                    targetScore: 85,
                    priority: "Explore",
                    reason: "Added manually to your coaching curriculum.",
                  };
                  setSelectedGoals((prev) => [...prev, newGoal]);
                  setCustomGoalInput("");
                }}
              >
                <label htmlFor="customGoal">Add a Custom Goal</label>
                <div>
                  <input
                    id="customGoal"
                    value={customGoalInput}
                    onChange={(e) => setCustomGoalInput(e.target.value)}
                    placeholder="e.g. Concise Project Summaries"
                  />
                  <button className="workspace-button workspace-button-secondary" type="submit">
                    <Plus size={15} /> Add Goal
                  </button>
                </div>
              </form>
            </section>

            {/* SAVED PLANS */}
            <section className="workspace-section">
              <div className="workspace-section-heading">
                <div>
                  <h2>Saved Training Plans</h2>
                  <p>Track your drill repetitions and historical coach feedback.</p>
                </div>
              </div>

              {plans.length ? (
                <div className="coaching-plan-grid">
                  {plans.map((plan) => {
                    const progress = Math.min(
                      100,
                      Math.round((plan.sessions.length / Math.max(plan.goals.length, 1)) * 100)
                    );
                    return (
                      <article className="workspace-card coaching-plan-card" key={plan.id}>
                        <div className="coaching-plan-card-top">
                          <span className="workspace-icon">
                            <ClipboardList size={20} />
                          </span>
                          <span className="coaching-plan-status">
                            {plan.sessions.length ? "In progress" : "Ready to practice"}
                          </span>
                        </div>
                        <h3>{plan.name}</h3>
                        <p>
                          From {plan.sourceInterview} · {new Date(plan.createdAt).toLocaleDateString()}
                        </p>
                        <div className="coaching-plan-stats">
                          <span>
                            <b>{plan.goals.length}</b> target skills
                          </span>
                          <span>
                            <b>{plan.sessions.length}</b> completed drills
                          </span>
                        </div>
                        <div className="coaching-progress">
                          <div>
                            <span>Drill Completion</span>
                            <b>{progress}%</b>
                          </div>
                          <span className="coaching-progress-track">
                            <i style={{ width: `${progress}%` }} />
                          </span>
                        </div>
                        <button
                          className="workspace-button workspace-button-primary"
                          type="button"
                          onClick={() => {
                            setSelectedSkill(plan.goals[0]?.skill || "Answer structure");
                            handleTabChange("studio");
                          }}
                        >
                          Launch Studio Drills <ArrowRight size={15} />
                        </button>
                      </article>
                    );
                  })}
                </div>
              ) : (
                <div className="workspace-empty-state">
                  <ClipboardList size={25} />
                  <h3>No saved plans yet</h3>
                  <p>Complete a sparring drill in the studio and save it to begin your training plan.</p>
                </div>
              )}
            </section>
          </div>
        )}
      </div>
    </WorkspacePageLayout>
  );
};
