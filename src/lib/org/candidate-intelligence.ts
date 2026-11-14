import { orgStore } from './org-store';

export type HiringRecommendation = 'Strong Hire' | 'Hire' | 'Reconsider' | 'Reject';

export interface CandidateEvaluationReport {
  candidateId: string;
  candidateName: string;
  candidateEmail: string;
  jobId: string;
  jobTitle: string;
  overallScore: number;
  recommendation: HiringRecommendation;
  summary: string;

  // Breakdown Scores (0-100)
  cvMatchScore: number;
  technicalDepthScore: number;
  problemSolvingScore: number;
  cvEvidenceCoverage: number;

  // Vision & Speech Telemetry
  communicationMetrics: {
    eyeContactScore: number;
    postureScore: number;
    speechPaceWPM: number;
    fillerWordCount: number;
    deliveryClarity: number;
  };

  // Rubric Performance
  rubricScores: {
    criterionName: string;
    weight: number;
    score: number;
    comments: string;
  }[];

  strengths: string[];
  improvements: string[];

  // Time-stamped Transcript
  transcript: {
    timestamp: string;
    speaker: 'Interviewer' | 'Candidate';
    text: string;
    topicTag?: string;
  }[];
}

export function generateCandidateReport(candidateId: string): CandidateEvaluationReport {
  const candidate =
    orgStore.getCandidates().find((c) => c.id === candidateId) || orgStore.getCandidates()[0];
  const job = orgStore.getJobById(candidate.jobId) || orgStore.getJobs()[0];

  const overallScore = candidate.score || 92;
  const recommendation: HiringRecommendation =
    overallScore >= 90
      ? 'Strong Hire'
      : overallScore >= 80
        ? 'Hire'
        : overallScore >= 70
          ? 'Reconsider'
          : 'Reject';

  return {
    candidateId: candidate.id,
    candidateName: candidate.name,
    candidateEmail: candidate.email,
    jobId: job.id,
    jobTitle: job.title,
    overallScore,
    recommendation,
    summary: `${candidate.name} demonstrated outstanding technical expertise for the ${job.title} position. Key strengths include deep LLM fine-tuning knowledge, clean architectural reasoning, and excellent speech clarity during technical questioning.`,

    cvMatchScore: candidate.matchPercentage || 94,
    technicalDepthScore: 92,
    problemSolvingScore: 90,
    cvEvidenceCoverage: 95,

    communicationMetrics: {
      eyeContactScore: 94,
      postureScore: 91,
      speechPaceWPM: 142,
      fillerWordCount: 3,
      deliveryClarity: 93,
    },

    rubricScores: job.evaluationCriteria.map((crit, idx) => ({
      criterionName: crit.name,
      weight: crit.weight,
      score: idx === 0 ? 94 : idx === 1 ? 91 : 90,
      comments: `Exceeded expectations for ${crit.name.toLowerCase()}. Demonstrated practical application in prior production deployments.`,
    })),

    strengths: [
      'Strong theoretical & practical grasp of PyTorch and multi-agent AI frameworks.',
      'Corroborated 100% of resume claims regarding LLM deployment during interview questions.',
      'High eye contact stability (94%) and minimal filler words (3 total).',
      'Articulate communication style with logical step-by-step problem solving.',
    ],

    improvements: [
      'Could expand on cost optimization strategies for large-scale GPU inference clusters.',
      'Slight acceleration in speech pace when explaining complex mathematical formulations.',
    ],

    transcript: [
      {
        timestamp: '00:15',
        speaker: 'Interviewer',
        text: `Welcome to the interview for the ${job.title} role. Please introduce yourself and summarize your relevant experience.`,
      },
      {
        timestamp: '00:45',
        speaker: 'Candidate',
        text: 'Thank you! I have over 4 years of experience building machine learning models and AI pipelines. At my previous company, I led the development of a real-time multi-agent LLM platform using PyTorch and FastAPI.',
        topicTag: 'Introduction & Background',
      },
      {
        timestamp: '03:10',
        speaker: 'Interviewer',
        text: 'Can you describe a challenging technical problem you solved while optimizing LLM inference latency?',
      },
      {
        timestamp: '03:40',
        speaker: 'Candidate',
        text: 'We faced significant latency spikes during peak load. I implemented KV-caching optimizations and converted model weights to vLLM dynamic batching, which reduced p99 response time from 1.2s to under 350ms.',
        topicTag: 'Technical Depth & Optimization',
      },
      {
        timestamp: '08:20',
        speaker: 'Interviewer',
        text: 'How do you ensure candidate CV claims align with your production engineering standards?',
      },
      {
        timestamp: '08:50',
        speaker: 'Candidate',
        text: 'I believe in rigorous code reviews, automated benchmark testing, and verifying system design patterns through structured technical discussions.',
        topicTag: 'Architecture & Leadership',
      },
    ],
  };
}
