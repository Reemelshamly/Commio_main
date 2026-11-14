import type { DashboardData } from "../types/dashboard";

const DEFAULT_DASHBOARD_DATA: DashboardData = {
  userName: "Reem",
  targetRole: "Senior Frontend Engineer",
  streakDays: 4,
  totalSessions: 6,
  welcomeMessage: "Here's a comprehensive look at your interview readiness & communication telemetry.",
  score: 78,
  coachTip: "Try replacing 'um' with a deliberate 2-second pause before answering complex questions.",
  recentSession: {
    role: "Senior Frontend Engineer",
    company: "Acme Corp",
    score: 82,
    date: "Yesterday · 3:45 PM",
    questionCount: 6,
    type: "Live Simulation",
  },
  strengths: [
    {
      title: "Clear articulate tone",
      description: "Your voice remains confident, measured, and easy to follow.",
    },
    {
      title: "Consistent eye contact",
      description: "Maintained 84% camera engagement across all answers.",
    },
  ],
  improvements: [
    {
      title: "Filler word density",
      description: "Reduce frequent use of 'um' and 'like' during technical transitions.",
    },
    {
      title: "Quantified results in STAR",
      description: "Add measurable impact metrics (percentages/KPIs) to your behavioral outcomes.",
    },
  ],
  goals: [
    {
      id: "presentation",
      title: "Presentation",
      description: "Make your message clear, confident and engaging.",
      icon: "presentation",
      badge: "Coming Soon",
    },
    {
      id: "interview",
      title: "Interview Practice",
      description: "Role-specific behavioral & technical AI interview simulation.",
      icon: "users",
      path: "/personal-interview",
    },
  ],
  categories: [
    {
      id: "voice",
      title: "Voice & Delivery",
      description: "Tone, pitch, cadence and vocal energy.",
      icon: "mic",
      path: "/voice-analysis",
      score: 84,
      status: "Strong",
      highlight: "Steady cadence & good pitch modulation",
    },
    {
      id: "body-language",
      title: "Body Language",
      description: "Posture, gesture dynamics and framing.",
      icon: "video",
      path: "/body-language-analysis",
      score: 78,
      status: "Good",
      highlight: "Upright spine, minimal slouching",
    },
    {
      id: "face",
      title: "Facial Expressions",
      description: "Eye contact, visual focus and emphasis.",
      icon: "smile",
      path: "/face-analysis",
      score: 80,
      status: "Engaged",
      highlight: "84% visual eye contact",
    },
    {
      id: "speech",
      title: "Speech & Fluency",
      description: "Speech rate, pause distribution and fillers.",
      icon: "message-square",
      path: "/speech-analysis",
      score: 64,
      status: "Needs Work",
      highlight: "14 filler words detected",
    },
    {
      id: "content",
      title: "Content & STAR",
      description: "Argument structure and question relevance.",
      icon: "layers",
      path: "/content-analysis",
      score: 86,
      status: "Strong",
      highlight: "Clear problem framing and solution depth",
    },
  ],
  availableFocusAreas: [
    "Speaking pace",
    "Filler words",
    "Vocal variation",
    "Eye contact",
    "Hand gestures",
    "Posture",
    "Facial expressions",
    "Confidence",
    "Content organization",
  ],
  selectedFocusAreas: ["Speaking pace", "Filler words"],
};

export const dashboardService = {
  async getDashboardData(): Promise<DashboardData> {
    if (import.meta.env.VITE_USE_BACKEND_DASHBOARD === "true") {
      try {
        const res = await fetch("/api/dashboard");
        if (res.ok) {
          return await res.json();
        }
      } catch {
        // Fallback to local default / session data
      }
    }

    const saved = localStorage.getItem("commio_dashboard_data");
    let base = DEFAULT_DASHBOARD_DATA;
    if (saved) {
      try {
        base = { ...DEFAULT_DASHBOARD_DATA, ...JSON.parse(saved) };
      } catch {
        base = DEFAULT_DASHBOARD_DATA;
      }
    }

    // Inspect if a live session was recently configured or completed
    try {
      const rawSetup = window.sessionStorage.getItem("commio.org.live-session");
      if (rawSetup) {
        const parsed = JSON.parse(rawSetup);
        if (parsed?.job?.title) {
          base.targetRole = parsed.job.title;
          if (base.recentSession) {
            base.recentSession.role = parsed.job.title;
            if (parsed.company) base.recentSession.company = parsed.company;
          }
        }
      }
    } catch {
      // ignore
    }

    return base;
  },

  async updateFocusAreas(areas: string[]): Promise<void> {
    if (import.meta.env.VITE_USE_BACKEND_DASHBOARD === "true") {
      try {
        await fetch("/api/dashboard/focus", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ focusAreas: areas }),
        });
      } catch {
        // save locally
      }
    }
    const current = await this.getDashboardData();
    current.selectedFocusAreas = areas;
    localStorage.setItem("commio_dashboard_data", JSON.stringify(current));
  },
};
