import type { PostInterviewReportData } from "../components/PostInterviewReport";

export const COACHING_SOURCE_KEY = "commio.personal-coaching.source";
const COACHING_PLANS_KEY = "commio.personal-coaching.plans";
const CUSTOM_PERSONAS_KEY = "commio.personal-coaching.personas";

export type CoachingGoal = {
  id: string;
  skill: string;
  currentScore: number | null;
  targetScore: number;
  priority: "High" | "Medium" | "Explore";
  reason: string;
};

export type CoachingSessionRecord = {
  id: string;
  skill: string;
  sessionType: string;
  difficulty: string;
  mode: string;
  persona: string;
  completedAt: string;
};

export type CoachingPlan = {
  id: string;
  name: string;
  createdAt: string;
  sourceInterview: string;
  goals: CoachingGoal[];
  sessions: CoachingSessionRecord[];
  requirements: string;
};

export type CoachingSource = {
  report: PostInterviewReportData;
  interviewTitle: string;
  role: string;
  company: string;
  createdAt: string;
};

export type PersonalizedCoachingBrief = {
  overallScore: number | null;
  summary: string;
  strengths: string[];
  improvements: string[];
  recommendations: string[];
  weakQuestions: Array<{
    question: string;
    feedback: string;
  }>;
};

export type CoachingPersona = {
  id: string;
  name: string;
  personality: string;
  strictness: string;
  communicationStyle: string;
  difficulty: string;
  pushbackLevel: string;
  questionStyle: string;
  responseBehavior: string;
};

export function readCoachingSource(): CoachingSource | null {
  const raw =
    window.sessionStorage.getItem(COACHING_SOURCE_KEY) ||
    window.sessionStorage.getItem("commio.coaching.source");
  if (!raw) return null;
  try {
    const source = JSON.parse(raw) as CoachingSource;
    if (!source || !source.report || !Array.isArray(source.report.questions)) {
      throw new Error("The interview report is incomplete.");
    }
    return source;
  } catch (error) {
    throw new Error(
      error instanceof Error
        ? `Unable to read the interview report: ${error.message}`
        : "Unable to read the interview report.",
    );
  }
}

export function readCoachingPlans(): CoachingPlan[] {
  const raw = window.localStorage.getItem(COACHING_PLANS_KEY);
  if (!raw) return [];
  try {
    const plans = JSON.parse(raw) as CoachingPlan[];
    if (!Array.isArray(plans)) throw new Error("Saved plans are not a list.");
    return plans;
  } catch (error) {
    throw new Error(
      error instanceof Error
        ? `Unable to read saved coaching plans: ${error.message}`
        : "Unable to read saved coaching plans.",
    );
  }
}

export function saveCoachingPlans(plans: CoachingPlan[]): void {
  window.localStorage.setItem(COACHING_PLANS_KEY, JSON.stringify(plans));
}

export function readCustomPersonas(): CoachingPersona[] {
  const raw = window.localStorage.getItem(CUSTOM_PERSONAS_KEY);
  if (!raw) return [];
  try {
    const personas = JSON.parse(raw) as CoachingPersona[];
    if (!Array.isArray(personas)) throw new Error("Saved personas are not a list.");
    return personas;
  } catch (error) {
    throw new Error(
      error instanceof Error
        ? `Unable to read saved AI personas: ${error.message}`
        : "Unable to read saved AI personas.",
    );
  }
}

export function saveCustomPersonas(personas: CoachingPersona[]): void {
  window.localStorage.setItem(CUSTOM_PERSONAS_KEY, JSON.stringify(personas));
}

function normalizeScore(score: number | null | undefined): number | null {
  if (typeof score !== "number" || !Number.isFinite(score)) return null;
  return Math.max(0, Math.min(100, Math.round(score <= 10 ? score * 10 : score)));
}

function scoreForSkill(skill: string, scores: Record<string, number | null>): number | null {
  const normalizedSkill = skill.toLowerCase();
  const aliases: Record<string, string[]> = {
    "speaking rate": ["pace", "rate", "speaking"],
    "filler words": ["filler", "fluency"],
    "answer structure": ["structure", "organization"],
    "answer clarity": ["clarity", "communication"],
    "answer specificity": ["specificity", "evidence", "content"],
    "eye contact": ["eye", "visual"],
    posture: ["posture", "body"],
    "facial expression": ["facial", "expression"],
    pronunciation: ["pronunciation", "articulation"],
    conciseness: ["conciseness", "concise"],
    "follow-up handling": ["follow", "pressure"],
    "confidence & delivery": ["confidence", "delivery"],
  };
  const terms = aliases[normalizedSkill] ?? [normalizedSkill];
  const entry = Object.entries(scores).find(([key]) =>
    terms.some((term) => key.toLowerCase().replace(/_/g, " ").includes(term)),
  );
  return entry ? normalizeScore(entry[1]) : null;
}

function priorityForScore(score: number | null): CoachingGoal["priority"] {
  if (score === null) return "Explore";
  return score < 65 ? "High" : score < 80 ? "Medium" : "Explore";
}

function reasonForSkill(_skill: string, score: number | null): string {
  if (score !== null) {
    return `Your interview report recorded ${score}% for this skill. Build consistency with focused practice.`;
  }
  return `This area was highlighted in your interview feedback. Practice it to build a reliable baseline.`;
}

export function deriveCoachingGoals(report: PostInterviewReportData): CoachingGoal[] {
  const candidateSkills = [
    ...report.coachingRecommendations,
    ...report.improvements,
    ...report.questions
      .flatMap((question) => [
        question.feedback,
        question.feedbackImprovement,
        question.feedbackNextStep,
      ])
      .filter((value): value is string => Boolean(value)),
    ...Object.keys(report.kpiScores).map((key) => key.replace(/_/g, " ")),
  ];
  const skillAliases = [
    "Speaking rate",
    "Filler words",
    "Answer structure",
    "Answer clarity",
    "Answer specificity",
    "Eye contact",
    "Posture",
    "Facial expression",
    "Pronunciation",
    "Conciseness",
    "Follow-up handling",
    "Confidence & delivery",
  ];
  const skills = new Map<string, string>();
  for (const candidate of candidateSkills) {
    const normalizedCandidate = candidate.toLowerCase();
    const matched = skillAliases.find((skill) => {
      const normalizedSkill = skill.toLowerCase();
      return (
        normalizedCandidate.includes(normalizedSkill) ||
        normalizedSkill.split(/[\s&]+/).some((term) => term.length > 3 && normalizedCandidate.includes(term))
      );
    });
    const skill = matched ?? candidate.trim();
    if (skill && ![...skills.keys()].some((item) => item.toLowerCase() === skill.toLowerCase())) {
      skills.set(skill, candidate.trim());
    }
  }

  return [...skills.entries()]
    .map(([skill, source]) => {
      const currentScore = scoreForSkill(skill, report.kpiScores);
      return {
        id: `goal-${skill.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`,
        skill,
        currentScore,
        targetScore: 80,
        priority: priorityForScore(currentScore),
        reason:
          source && source.toLowerCase() !== skill.toLowerCase()
            ? source
            : reasonForSkill(skill, currentScore),
      };
    })
    .sort((a, b) => {
      const order = { High: 0, Medium: 1, Explore: 2 };
      return order[a.priority] - order[b.priority];
    });
}

export function derivePersonalizedCoachingBrief(
  report: PostInterviewReportData,
): PersonalizedCoachingBrief {
  const weakQuestions = report.questions
    .filter((question) =>
      [question.communicationScore, question.contentScore, question.relevanceScore].some(
        (score) => score !== null && score <= 7.5,
      ),
    )
    .map((question) => ({
      question: question.question,
      feedback:
        question.feedbackImprovement ||
        question.feedbackNextStep ||
        question.feedback ||
        "Rework this answer with a clearer, more specific result.",
    }))
    .slice(0, 3);

  return {
    overallScore:
      typeof report.overallScore === "number" ? report.overallScore : null,
    summary: report.summary || report.scoreDescription || "",
    strengths: report.strengths.slice(0, 3),
    improvements: report.improvements.slice(0, 4),
    recommendations: report.coachingRecommendations.slice(0, 4),
    weakQuestions,
  };
}

export function getPersonalizedPracticeScenario(
  skill: string,
  report: PostInterviewReportData,
): string {
  const base = getPracticeScenario(skill, "Question Practice", "Intermediate");
  const skillText = skill.toLowerCase();
  const matchingFeedback = [
    ...report.improvements,
    ...report.coachingRecommendations,
    ...report.questions.flatMap((question) => [
      question.feedbackImprovement,
      question.feedbackNextStep,
      question.feedback,
    ]),
  ]
    .filter((value): value is string => Boolean(value))
    .find((feedback) => {
      const text = feedback.toLowerCase();
      const terms = skillText.split(/[\s&]+/).filter((term) => term.length > 3);
      return terms.some((term) => text.includes(term)) ||
        text.includes(skillText);
    });

  return matchingFeedback
    ? `${base} Interview feedback to address: ${matchingFeedback}`
    : base;
}

export function getPracticeScenario(skill: string, sessionType: string, difficulty: string): string {
  const scenarios: Record<string, string> = {
    "Speaking rate": "Explain a recent project decision in a steady, conversational pace. Pause briefly between your main points.",
    "Filler words": "Answer an unexpected question about a challenge you faced. When you need time to think, use a short pause instead of a filler word.",
    "Answer structure": "Describe a time you solved a difficult problem. Organize your response into situation, action, and result.",
    "Answer clarity": "Explain a complex idea from your work to a non-specialist. Lead with the main point, then add only the context needed.",
    "Answer specificity": "Give a concrete example of a result you achieved. Include your actions and specific evidence of the outcome.",
    "Eye contact": "Answer a behavioral interview question while keeping your gaze near the camera as you explain your key point.",
    Posture: "Give a concise project update while maintaining a stable, upright posture and relaxed shoulders.",
    "Facial expression": "Explain why a piece of work mattered to you, using natural expression that supports what you are saying.",
    Pronunciation: "Explain a technical term or process clearly, articulating key words at a comfortable pace.",
    Conciseness: "Summarize a recent accomplishment in under one minute, keeping only the details that support your main point.",
    "Follow-up handling": "Describe a decision you made, then respond to this follow-up: what would you change if you faced the same situation again?",
    "Confidence & delivery": "Introduce your experience for a role you want. State your main strength clearly and support it with one example.",
  };
  const baseScenario = scenarios[skill] ?? `Give a focused interview answer that demonstrates ${skill.toLowerCase()}. Use a specific example and explain the result.`;
  const scenario = sessionType === "Question Practice"
    ? `Practice question: ${baseScenario}`
    : sessionType === "Follow-Up / Pushback Practice"
      ? `Respond to the follow-up, then explain your reasoning: ${baseScenario}`
      : baseScenario;
  const challenge =
    difficulty === "Beginner"
      ? "Take your time and focus on one clear improvement."
      : difficulty === "Advanced"
        ? "Aim for a concise response with specific evidence, and prepare to explain your reasoning under pressure."
        : "Aim for a focused response with one clear example.";
  return `${scenario} ${challenge}`;
}
