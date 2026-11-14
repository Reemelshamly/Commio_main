import type {
  Job,
  Candidate,
  ActivityLog,
  OrgDashboardMetrics,
  HiringStage,
  ApplicationForm,
  JobApplication,
  ApplicationStatus,
} from './types';
import { scoreCvCompatibility, rankForInterview } from './cv-ai-scorer';

const initialJobs: Job[] = [
  {
    id: 'job-1',
    title: 'AI Engineer',
    department: 'Engineering',
    location: 'Cairo, Egypt (Hybrid)',
    type: 'Full-time',
    status: 'active',
    createdAt: '2026-09-20',
    description:
      'We are looking for an experienced AI Engineer to lead LLM pipeline development, multimodal agent architecture, and real-time audio/vision evaluation models.',
    requirements: [
      '3+ years experience with PyTorch/TensorFlow',
      'Hands-on experience with LLM orchestration and RAG architectures',
      'Proficiency in Python and TypeScript/Next.js',
      'Strong understanding of ASR and computer vision fundamentals',
    ],
    evaluationCriteria: [
      {
        name: 'Technical Depth (LLMs & ML)',
        weight: 35,
        description:
          'Understanding of transformer models, fine-tuning, and inference optimization.',
      },
      {
        name: 'Problem Solving & Architecture',
        weight: 30,
        description: 'Ability to design scalable AI pipelines.',
      },
      {
        name: 'Communication & Teamwork',
        weight: 20,
        description: 'Clarity in explaining complex AI concepts.',
      },
      {
        name: 'Culture Fit & Drive',
        weight: 15,
        description: 'Alignment with fast-paced B2B SaaS startup environment.',
      },
    ],
    stats: {
      candidatesCount: 23,
      interviewsCount: 8,
      shortlistedCount: 3,
    },
  },
  {
    id: 'job-2',
    title: 'ML Engineer',
    department: 'AI Research',
    location: 'Remote',
    type: 'Full-time',
    status: 'active',
    createdAt: '2026-09-25',
    description:
      'Seeking a Machine Learning Engineer to focus on real-time computer vision pose estimation, emotion detection, and audio speech signal analysis.',
    requirements: [
      'Experience with OpenCV, YOLO pose models, and Whisper ASR',
      'Solid background in linear algebra and deep learning',
      'FastAPI / Python microservices production deployment',
    ],
    evaluationCriteria: [
      {
        name: 'Computer Vision & Audio ML',
        weight: 40,
        description: 'Direct experience with pose detection and audio STT models.',
      },
      {
        name: 'Code Quality & MLOps',
        weight: 30,
        description: 'Clean modular code and model serving experience.',
      },
      { name: 'Communication', weight: 30, description: 'Cross-functional collaboration skills.' },
    ],
    stats: {
      candidatesCount: 18,
      interviewsCount: 5,
      shortlistedCount: 2,
    },
  },
  {
    id: 'job-3',
    title: 'Senior Frontend Engineer',
    department: 'Product',
    location: 'Cairo, Egypt',
    type: 'Full-time',
    status: 'active',
    createdAt: '2026-09-28',
    description:
      'Lead the frontend development of Commio B2B SaaS dashboard using Next.js App Router, Tailwind CSS, and WebRTC streaming.',
    requirements: [
      '5+ years with React and TypeScript',
      'Expertise in Next.js 14+, Tailwind CSS, and state management',
      'Experience with WebRTC media streams is a plus',
    ],
    evaluationCriteria: [
      {
        name: 'React / Next.js Proficiency',
        weight: 40,
        description: 'Mastery over Next.js App router and component patterns.',
      },
      {
        name: 'UI/UX Craftsmanship',
        weight: 30,
        description: 'Eye for polish, design system principles, and responsive UI.',
      },
      {
        name: 'Performance & Architecture',
        weight: 30,
        description: 'Bundle size, rendering efficiency, and clean code principles.',
      },
    ],
    stats: {
      candidatesCount: 14,
      interviewsCount: 4,
      shortlistedCount: 2,
    },
  },
  {
    id: 'job-4',
    title: 'Product Designer (UI/UX)',
    department: 'Design',
    location: 'Remote',
    type: 'Contract',
    status: 'active',
    createdAt: '2026-10-01',
    description:
      'Design intuitive enterprise hiring dashboards and candidate interview report workflows.',
    requirements: ['3+ years B2B SaaS design experience', 'Figma mastery', 'Strong portfolio'],
    evaluationCriteria: [
      {
        name: 'Product Design & UX',
        weight: 50,
        description: 'User flow clarity and visual polish.',
      },
      { name: 'System Thinking', weight: 30, description: 'Design system scalability.' },
      { name: 'Communication', weight: 20, description: 'Design rationale defense.' },
    ],
    stats: {
      candidatesCount: 12,
      interviewsCount: 3,
      shortlistedCount: 1,
    },
  },
];

const initialCandidates: Candidate[] = [
  {
    id: 'cand-1',
    name: 'Ahmed Mohamed',
    email: 'ahmed.mohamed@example.com',
    phone: '+20 100 123 4567',
    appliedDate: '2026-10-01',
    stage: 'interview_completed',
    jobId: 'job-1',
    jobTitle: 'AI Engineer',
    cvFileName: 'Ahmed_Mohamed_CV.pdf',
    cvSummary:
      'Extensive background in PyTorch, LLM fine-tuning, and RAG systems. Built multi-agent framework at previous role.',
    score: 92,
    matchPercentage: 94,
    tags: ['Top Tier', 'PyTorch', 'FastAPI'],
  },
  {
    id: 'cand-2',
    name: 'Sarah Ali',
    email: 'sarah.ali@example.com',
    phone: '+20 101 987 6543',
    appliedDate: '2026-10-02',
    stage: 'interview_scheduled',
    jobId: 'job-1',
    jobTitle: 'AI Engineer',
    cvFileName: 'Sarah_Ali_Resume.pdf',
    cvSummary:
      'M.Sc. in Computer Science. Strong background in speech processing and Whisper model integration.',
    score: 88,
    matchPercentage: 89,
    tags: ['Speech ML', 'Python', 'NLP'],
  },
  {
    id: 'cand-3',
    name: 'Omar Hassan',
    email: 'omar.hassan@example.com',
    phone: '+20 102 333 4444',
    appliedDate: '2026-09-29',
    stage: 'shortlisted',
    jobId: 'job-1',
    jobTitle: 'AI Engineer',
    cvFileName: 'Omar_Hassan_CV.pdf',
    cvSummary:
      'Senior AI practitioner with 4 years deploying computer vision models in production.',
    score: 95,
    matchPercentage: 96,
    tags: ['Shortlisted', 'YOLO', 'MLOps'],
  },
  {
    id: 'cand-4',
    name: 'Nour El-Din',
    email: 'nour.eldin@example.com',
    phone: '+20 105 555 6666',
    appliedDate: '2026-10-03',
    stage: 'in_review',
    jobId: 'job-2',
    jobTitle: 'ML Engineer',
    cvFileName: 'Nour_ElDin_CV.pdf',
    cvSummary:
      'Machine learning specialist focused on real-time inference and OpenCV vision pipelines.',
    score: 84,
    matchPercentage: 86,
    tags: ['OpenCV', 'PyTorch'],
  },
  {
    id: 'cand-5',
    name: 'Khaled Ibrahim',
    email: 'khaled.ibrahim@example.com',
    phone: '+20 109 888 7777',
    appliedDate: '2026-09-28',
    stage: 'applied',
    jobId: 'job-3',
    jobTitle: 'Senior Frontend Engineer',
    cvFileName: 'Khaled_Ibrahim_Resume.pdf',
    cvSummary: 'Full-stack React engineer with 6 years experience in Next.js, Redux, and Tailwind.',
    score: 87,
    matchPercentage: 88,
    tags: ['React', 'Next.js', 'TypeScript'],
  },
];

const initialActivities: ActivityLog[] = [
  {
    id: 'act-1',
    candidateId: 'cand-1',
    candidateName: 'Ahmed Mohamed',
    action: 'Interview completed',
    timeAgo: '2 hours ago',
    timestamp: '2026-10-05T14:30:00Z',
    jobTitle: 'AI Engineer',
  },
  {
    id: 'act-2',
    candidateId: 'cand-2',
    candidateName: 'Sarah Ali',
    action: 'Interview scheduled',
    timeAgo: '4 hours ago',
    timestamp: '2026-10-05T12:00:00Z',
    jobTitle: 'AI Engineer',
  },
  {
    id: 'act-3',
    candidateId: 'cand-3',
    candidateName: 'Omar Hassan',
    action: 'Candidate shortlisted',
    timeAgo: '1 day ago',
    timestamp: '2026-10-04T16:00:00Z',
    jobTitle: 'AI Engineer',
  },
];

const initialApplicationForms: ApplicationForm[] = [
  {
    jobId: 'job-1',
    title: 'AI Engineer Application',
    description:
      'Apply to join our AI engineering team building enterprise interview intelligence.',
    fields: [
      { id: 'name', label: 'Full Name', type: 'text', required: true, placeholder: 'Jane Doe' },
      {
        id: 'email',
        label: 'Email Address',
        type: 'email',
        required: true,
        placeholder: 'jane@example.com',
      },
      {
        id: 'phone',
        label: 'Phone Number',
        type: 'phone',
        required: false,
        placeholder: '+20 100 000 0000',
      },
      {
        id: 'linkedin',
        label: 'LinkedIn Profile',
        type: 'text',
        required: false,
        placeholder: 'linkedin.com/in/janedoe',
      },
      {
        id: 'cv',
        label: 'CV / Resume',
        type: 'file',
        required: true,
        placeholder: 'Upload PDF resume',
      },
    ],
    cvFilterThreshold: 70,
    interviewPoolSize: 5,
    isPublished: true,
    publishedAt: '2026-09-21T10:00:00Z',
  },
  {
    jobId: 'job-2',
    title: 'ML Engineer Application',
    description:
      'Apply to our machine learning engineering role focused on computer vision and ASR.',
    fields: [
      { id: 'name', label: 'Full Name', type: 'text', required: true, placeholder: 'Jane Doe' },
      {
        id: 'email',
        label: 'Email Address',
        type: 'email',
        required: true,
        placeholder: 'jane@example.com',
      },
      {
        id: 'phone',
        label: 'Phone Number',
        type: 'phone',
        required: false,
        placeholder: '+20 100 000 0000',
      },
      {
        id: 'github',
        label: 'GitHub Profile',
        type: 'text',
        required: false,
        placeholder: 'github.com/janedoe',
      },
      {
        id: 'cv',
        label: 'CV / Resume',
        type: 'file',
        required: true,
        placeholder: 'Upload PDF resume',
      },
      {
        id: 'portfolio',
        label: 'Portfolio / Projects',
        type: 'textarea',
        required: false,
        placeholder: 'Link to portfolio or describe key projects',
      },
    ],
    cvFilterThreshold: 65,
    interviewPoolSize: 4,
    isPublished: true,
    publishedAt: '2026-09-26T09:30:00Z',
  },
];

const initialApplications: JobApplication[] = [
  {
    id: 'app-1',
    jobId: 'job-1',
    jobTitle: 'AI Engineer',
    candidateName: 'Layla Hassan',
    candidateEmail: 'layla.hassan@example.com',
    candidatePhone: '+20 100 222 3333',
    cvFileName: 'Layla_Hassan_CV.pdf',
    cvText:
      'AI engineer with 3 years experience in PyTorch and LLM fine-tuning. Built RAG systems using FastAPI and integrated Whisper for speech processing. Proficient in Python, TypeScript, and cloud GPU cost optimization. Led deployment of multi-agent frameworks for enterprise interview platforms.',
    formResponses: {
      name: 'Layla Hassan',
      email: 'layla.hassan@example.com',
      phone: '+20 100 222 3333',
    },
    appliedDate: '2026-10-06',
    status: 'applied',
  },
  {
    id: 'app-2',
    jobId: 'job-1',
    jobTitle: 'AI Engineer',
    candidateName: 'Youssef Rahman',
    candidateEmail: 'youssef.rahman@example.com',
    candidatePhone: '+20 101 555 6666',
    cvFileName: 'Youssef_Rahman_CV.pdf',
    cvText:
      'Research engineer with 2 years in LLM inference optimization. Experience with vLLM dynamic batching, KV-cache tuning, and transformer model serving. Proficient in Python and familiar with FastAPI. Completed M.Sc. focusing on speech-to-text systems using Whisper.',
    formResponses: {
      name: 'Youssef Rahman',
      email: 'youssef.rahman@example.com',
      phone: '+20 101 555 6666',
    },
    appliedDate: '2026-10-05',
    status: 'applied',
  },
  {
    id: 'app-3',
    jobId: 'job-1',
    jobTitle: 'AI Engineer',
    candidateName: 'Marwan Ibrahim',
    candidateEmail: 'marwan.ibrahim@example.com',
    candidatePhone: '+20 109 444 5555',
    cvFileName: 'Marwan_Ibrahim_CV.pdf',
    cvText:
      'Frontend developer with 5 years in React and TypeScript. Built dashboard UIs using Next.js and Tailwind CSS. Experience with WebRTC media streams and browser APIs.',
    formResponses: {
      name: 'Marwan Ibrahim',
      email: 'marwan.ibrahim@example.com',
      phone: '+20 109 444 5555',
    },
    appliedDate: '2026-10-04',
    status: 'applied',
  },
];

class OrgStore {
  private jobs: Job[] = [...initialJobs];
  private candidates: Candidate[] = [...initialCandidates];
  private activities: ActivityLog[] = [...initialActivities];
  private applicationForms: ApplicationForm[] = [...initialApplicationForms];
  private applications: JobApplication[] = [...initialApplications];

  getMetrics(): OrgDashboardMetrics {
    const activeJobsCount = this.jobs.filter((j) => j.status === 'active').length;
    const totalCandidatesCount = this.candidates.length + 119; // simulate 124 total
    const totalInterviewsCount = 37;
    const pendingInterviewsCount = 12;

    return {
      activeJobsCount: activeJobsCount || 8,
      activeJobsGrowth: '+2 this week',
      totalCandidatesCount: totalCandidatesCount,
      totalCandidatesGrowth: '+18 this week',
      totalInterviewsCount: totalInterviewsCount,
      pendingInterviewsCount: pendingInterviewsCount,
    };
  }

  getJobs(): Job[] {
    return [...this.jobs];
  }

  getJobById(id: string): Job | undefined {
    return this.jobs.find((j) => j.id === id);
  }

  createJob(jobData: Omit<Job, 'id' | 'createdAt' | 'stats'>): Job {
    const newJob: Job = {
      ...jobData,
      id: `job-${Date.now()}`,
      createdAt: new Date().toISOString().split('T')[0],
      stats: {
        candidatesCount: 0,
        interviewsCount: 0,
        shortlistedCount: 0,
      },
    };
    this.jobs.unshift(newJob);
    return newJob;
  }

  getCandidates(jobId?: string, stage?: HiringStage): Candidate[] {
    let list = [...this.candidates];
    if (jobId) {
      list = list.filter((c) => c.jobId === jobId);
    }
    if (stage) {
      list = list.filter((c) => c.stage === stage);
    }
    return list;
  }

  addCandidate(candidateData: Omit<Candidate, 'id' | 'appliedDate'>): Candidate {
    const newCandidate: Candidate = {
      ...candidateData,
      id: `cand-${Date.now()}`,
      appliedDate: new Date().toISOString().split('T')[0],
    };
    this.candidates.unshift(newCandidate);

    // Update job stats
    const job = this.jobs.find((j) => j.id === candidateData.jobId);
    if (job) {
      job.stats.candidatesCount += 1;
    }

    // Add activity
    this.activities.unshift({
      id: `act-${Date.now()}`,
      candidateId: newCandidate.id,
      candidateName: newCandidate.name,
      action: 'Candidate added',
      timeAgo: 'Just now',
      timestamp: new Date().toISOString(),
      jobTitle: newCandidate.jobTitle,
    });

    return newCandidate;
  }

  startInterview(candidateId: string): Candidate | undefined {
    const candidate = this.candidates.find((c) => c.id === candidateId);
    if (candidate) {
      this.activities.unshift({
        id: `act-${Date.now()}`,
        candidateId: candidate.id,
        candidateName: candidate.name,
        action: 'Interview started',
        timeAgo: 'Just now',
        timestamp: new Date().toISOString(),
        jobTitle: candidate.jobTitle,
      });
    }
    return candidate;
  }

  updateCandidateStage(candidateId: string, stage: HiringStage): Candidate | undefined {
    const candidate = this.candidates.find((c) => c.id === candidateId);
    if (candidate) {
      const prevStage = candidate.stage;
      candidate.stage = stage;

      const job = this.jobs.find((j) => j.id === candidate.jobId);
      if (job && stage === 'shortlisted' && prevStage !== 'shortlisted') {
        job.stats.shortlistedCount += 1;
      }

      const actionText =
        stage === 'shortlisted'
          ? 'Candidate shortlisted'
          : stage === 'rejected'
            ? 'Candidate rejected'
            : stage === 'interview_scheduled'
              ? 'Interview scheduled'
              : stage === 'interview_completed'
                ? 'Interview completed'
                : `Stage changed to ${stage}`;

      this.activities.unshift({
        id: `act-${Date.now()}`,
        candidateId: candidate.id,
        candidateName: candidate.name,
        action: actionText,
        timeAgo: 'Just now',
        timestamp: new Date().toISOString(),
        jobTitle: candidate.jobTitle,
      });
    }
    return candidate;
  }

  getRecentActivities(): ActivityLog[] {
    return [...this.activities];
  }

  // ---- Application Form Management ----

  getApplicationForm(jobId: string): ApplicationForm | undefined {
    return this.applicationForms.find((f) => f.jobId === jobId);
  }

  getAllApplicationForms(): ApplicationForm[] {
    return [...this.applicationForms];
  }

  upsertApplicationForm(form: ApplicationForm): ApplicationForm {
    const existingIndex = this.applicationForms.findIndex((f) => f.jobId === form.jobId);
    if (existingIndex >= 0) {
      this.applicationForms[existingIndex] = form;
    } else {
      this.applicationForms.push(form);
    }
    return form;
  }

  // ---- Applications ----

  getApplications(jobId?: string, status?: ApplicationStatus): JobApplication[] {
    let list = [...this.applications];
    if (jobId) {
      list = list.filter((a) => a.jobId === jobId);
    }
    if (status) {
      list = list.filter((a) => a.status === status);
    }
    return list;
  }

  getApplicationById(id: string): JobApplication | undefined {
    return this.applications.find((a) => a.id === id);
  }

  submitApplication(
    appData: Omit<JobApplication, 'id' | 'appliedDate' | 'status'>
  ): JobApplication {
    const newApp: JobApplication = {
      ...appData,
      id: `app-${Date.now()}`,
      appliedDate: new Date().toISOString().split('T')[0],
      status: 'applied',
    };
    this.applications.unshift(newApp);

    const job = this.jobs.find((j) => j.id === appData.jobId);
    if (job) {
      job.stats.candidatesCount += 1;
    }

    this.activities.unshift({
      id: `act-${Date.now()}`,
      candidateId: newApp.id,
      candidateName: newApp.candidateName,
      action: 'New application submitted',
      timeAgo: 'Just now',
      timestamp: new Date().toISOString(),
      jobTitle: newApp.jobTitle,
    });

    return newApp;
  }

  // ---- AI CV Filtering Pipeline ----

  async runCvFilter(applicationId: string): Promise<JobApplication | undefined> {
    const app = this.applications.find((a) => a.id === applicationId);
    if (!app) return undefined;

    const job = this.jobs.find((j) => j.id === app.jobId);
    if (!job || !app.cvText) return undefined;

    app.status = 'cv_filtering';

    const result = scoreCvCompatibility({ cvText: app.cvText, cvFileName: app.cvFileName }, job);

    app.cvFilterResult = result;

    if (result.recommendation === 'reject') {
      app.status = 'cv_rejected';
    } else {
      app.status = 'cv_passed';
    }

    const actionText =
      app.status === 'cv_passed'
        ? `CV passed AI filter (score: ${result.compatibilityScore})`
        : `CV rejected by AI filter (score: ${result.compatibilityScore})`;
    this.activities.unshift({
      id: `act-${Date.now()}`,
      candidateId: app.id,
      candidateName: app.candidateName,
      action: actionText,
      timeAgo: 'Just now',
      timestamp: new Date().toISOString(),
      jobTitle: app.jobTitle,
    });

    return app;
  }

  async runCvFilterAll(jobId: string): Promise<JobApplication[]> {
    const job = this.jobs.find((j) => j.id === jobId);
    if (!job) return [];

    const applications = this.getApplications(jobId, 'applied');
    for (const app of applications) {
      if (app.cvText) {
        await this.runCvFilter(app.id);
      }
    }

    return this.getApplications(jobId).sort((a, b) => {
      const scoreA = a.cvFilterResult?.compatibilityScore ?? 0;
      const scoreB = b.cvFilterResult?.compatibilityScore ?? 0;
      return scoreB - scoreA;
    });
  }

  promoteToInterview(applicationId: string): JobApplication | undefined {
    const app = this.applications.find((a) => a.id === applicationId);
    if (!app) return undefined;

    app.status = 'interview_queued';

    this.activities.unshift({
      id: `act-${Date.now()}`,
      candidateId: app.id,
      candidateName: app.candidateName,
      action: 'Promoted to interview phase',
      timeAgo: 'Just now',
      timestamp: new Date().toISOString(),
      jobTitle: app.jobTitle,
    });

    return app;
  }

  promoteTopToInterview(jobId: string): JobApplication[] {
    const form = this.getApplicationForm(jobId);
    const poolSize = form?.interviewPoolSize ?? 5;

    const scored = this.getApplications(jobId, 'cv_passed')
      .map((a) => ({
        id: a.id,
        cvFilterResult: a.cvFilterResult!,
      }))
      .filter((r) => r.cvFilterResult);

    const selectedIds = rankForInterview(scored, poolSize);

    return selectedIds
      .map((id) => this.promoteToInterview(id))
      .filter((a): a is JobApplication => a !== undefined);
  }

  getCvFilterStats(jobId: string): {
    total: number;
    applied: number;
    cvPassed: number;
    cvRejected: number;
    interviewQueued: number;
    avgScore: number;
  } {
    const apps = this.getApplications(jobId);
    const scored = apps.filter((a) => a.cvFilterResult);
    const avgScore =
      scored.length > 0
        ? Math.round(
            scored.reduce((sum, a) => sum + (a.cvFilterResult?.compatibilityScore ?? 0), 0) /
              scored.length
          )
        : 0;

    return {
      total: apps.length,
      applied: apps.filter((a) => a.status === 'applied').length,
      cvPassed: apps.filter((a) => a.status === 'cv_passed').length,
      cvRejected: apps.filter((a) => a.status === 'cv_rejected').length,
      interviewQueued: apps.filter((a) => a.status === 'interview_queued').length,
      avgScore,
    };
  }
}

export const orgStore = new OrgStore();
