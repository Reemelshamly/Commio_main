export type HiringStage =
  | 'applied'
  | 'in_review'
  | 'interview_scheduled'
  | 'interview_completed'
  | 'shortlisted'
  | 'rejected'
  | 'hired';

export type ApplicationStatus =
  | 'applied'
  | 'cv_filtering'
  | 'cv_passed'
  | 'cv_rejected'
  | 'interview_queued'
  | 'interview_completed';

export type JobStatus = 'active' | 'draft' | 'closed';

export type FormFieldType = 'text' | 'email' | 'phone' | 'textarea' | 'number' | 'file';

export interface FormField {
  id: string;
  label: string;
  type: FormFieldType;
  required: boolean;
  placeholder?: string;
}

export interface ApplicationForm {
  jobId: string;
  title: string;
  description: string;
  fields: FormField[];
  cvFilterThreshold: number;
  interviewPoolSize: number;
  isPublished: boolean;
  publishedAt?: string;
}

export interface Job {
  id: string;
  title: string;
  department: string;
  location: string;
  type: 'Full-time' | 'Part-time' | 'Contract' | 'Remote';
  status: JobStatus;
  createdAt: string;
  description: string;
  requirements: string[];
  evaluationCriteria: {
    name: string;
    weight: number;
    description: string;
  }[];
  stats: {
    candidatesCount: number;
    interviewsCount: number;
    shortlistedCount: number;
  };
}

export interface Candidate {
  id: string;
  name: string;
  email: string;
  phone?: string;
  appliedDate: string;
  stage: HiringStage;
  jobId: string;
  jobTitle: string;
  cvFileName?: string;
  cvSummary?: string;
  score?: number;
  matchPercentage?: number;
  tags?: string[];
}

export interface CvFilterResult {
  compatibilityScore: number;
  strengths: string[];
  gaps: string[];
  recommendation: 'pass' | 'review' | 'reject';
}

export interface JobApplication {
  id: string;
  jobId: string;
  jobTitle: string;
  candidateName: string;
  candidateEmail: string;
  candidatePhone?: string;
  cvText?: string;
  cvFileName?: string;
  formResponses: Record<string, string>;
  appliedDate: string;
  cvFilterResult?: CvFilterResult;
  status: ApplicationStatus;
}

export interface ActivityLog {
  id: string;
  candidateId: string;
  candidateName: string;
  action: string;
  timeAgo: string;
  timestamp: string;
  jobTitle?: string;
}

export interface OrgDashboardMetrics {
  activeJobsCount: number;
  activeJobsGrowth: string;
  totalCandidatesCount: number;
  totalCandidatesGrowth: string;
  totalInterviewsCount: number;
  pendingInterviewsCount: number;
}
