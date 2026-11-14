export interface DashboardMetricDetail {
  title: string;
  description: string;
}

export interface DashboardCategory {
  id: string;
  title: string;
  description: string;
  icon: string;
  path: string;
  score?: number;
  status?: string;
  highlight?: string;
}

export interface DashboardGoal {
  id: string;
  title: string;
  description: string;
  icon: string;
  path?: string;
  badge?: string;
}

export interface DashboardRecentSession {
  role: string;
  company?: string;
  score: number;
  date: string;
  questionCount: number;
  type: string;
}

export interface DashboardData {
  userName: string;
  targetRole?: string;
  streakDays?: number;
  totalSessions?: number;
  welcomeMessage: string;
  score: number;
  strengths: DashboardMetricDetail[];
  improvements: DashboardMetricDetail[];
  goals: DashboardGoal[];
  categories: DashboardCategory[];
  availableFocusAreas: string[];
  selectedFocusAreas: string[];
  recentSession?: DashboardRecentSession;
  coachTip?: string;
}
