export type EvidenceStatus = 'PROVEN' | 'PARTIAL' | 'UNKNOWN' | 'CONTRADICTORY';

export interface XRayEvidenceItem {
  id: string;
  requirementName: string;
  category: 'Technical' | 'Architecture' | 'Communication' | 'CV Claim';
  status: EvidenceStatus;
  evidenceSource: string;
  citationText?: string;
  confidenceScore: number; // 0-100
  recommendedChallenge?: string;
}

export interface ProofEngineState {
  missingEvidenceCount: number;
  partialEvidenceCount: number;
  decisionConfidenceScore: number; // 0-100
  activeChallenges: {
    id: string;
    requirementId: string;
    requirementName: string;
    questionText: string;
    status: 'pending' | 'sent' | 'responded';
    candidateResponse?: string;
  }[];
}

export interface InterviewCalibrationData {
  organizationId: string;
  totalInterviewsAnalyzed: number;
  overallProcessAccuracyScore: number; // 0-100
  intentMeasurementAlignment: number; // 0-100 ("Did we measure what we intended?")
  rubricSignalToNoiseRatio: string;
  questionEfficacy: {
    questionText: string;
    discriminationIndex: number; // 0.0 to 1.0
    status: 'High Signal' | 'Moderate Signal' | 'Needs Recalibration';
    measuredCompetency: string;
  }[];
}

export function generateXRayEvidence(_candidateId: string): XRayEvidenceItem[] {
  return [
    {
      id: 'xray-1',
      requirementName: 'PyTorch & Multi-Agent Frameworks',
      category: 'Technical',
      status: 'PROVEN',
      evidenceSource: 'CV + Interview Transcript (00:45)',
      citationText:
        'Led development of a real-time multi-agent LLM platform using PyTorch and FastAPI.',
      confidenceScore: 96,
    },
    {
      id: 'xray-2',
      requirementName: 'LLM Latency & KV-Cache Optimization',
      category: 'Architecture',
      status: 'PROVEN',
      evidenceSource: 'Interview Transcript (03:40)',
      citationText:
        'Converted model weights to vLLM dynamic batching, reducing p99 latency from 1.2s to under 350ms.',
      confidenceScore: 94,
    },
    {
      id: 'xray-3',
      requirementName: 'Large-scale Distributed GPU Cost Optimization',
      category: 'Technical',
      status: 'PARTIAL',
      evidenceSource: 'Interview Transcript (05:10)',
      citationText:
        'Mentioned using cloud GPUs, but did not provide specific spot instance cost trade-off data.',
      confidenceScore: 65,
      recommendedChallenge:
        'Can you detail your specific strategy for managing GPU spot instances vs. reserved clusters to optimize monthly cloud inference costs?',
    },
    {
      id: 'xray-4',
      requirementName: 'Multimodal Audio/Vision Fusion Pipelines',
      category: 'Technical',
      status: 'UNKNOWN',
      evidenceSource: 'No evidence provided yet',
      confidenceScore: 20,
      recommendedChallenge:
        'How have you handled real-time synchronization between audio STT frames and video pose detection streams in production?',
    },
    {
      id: 'xray-5',
      requirementName: 'Team Leadership & Code Review Standards',
      category: 'CV Claim',
      status: 'PROVEN',
      evidenceSource: 'CV Claim & Transcript (08:50)',
      citationText:
        'Established automated benchmark testing and code review guidelines for a team of 6 engineers.',
      confidenceScore: 92,
    },
  ];
}

export function generateProofEngineState(evidenceList: XRayEvidenceItem[]): ProofEngineState {
  const missing = evidenceList.filter((e) => e.status === 'UNKNOWN').length;
  const partial = evidenceList.filter((e) => e.status === 'PARTIAL').length;

  const confidence = Math.round(
    evidenceList.reduce((acc, curr) => acc + curr.confidenceScore, 0) / evidenceList.length
  );

  return {
    missingEvidenceCount: missing,
    partialEvidenceCount: partial,
    decisionConfidenceScore: confidence,
    activeChallenges: [
      {
        id: 'ch-1',
        requirementId: 'xray-3',
        requirementName: 'Large-scale Distributed GPU Cost Optimization',
        questionText:
          'Can you detail your specific strategy for managing GPU spot instances vs. reserved clusters to optimize monthly cloud inference costs?',
        status: 'pending',
      },
      {
        id: 'ch-2',
        requirementId: 'xray-4',
        requirementName: 'Multimodal Audio/Vision Fusion Pipelines',
        questionText:
          'How have you handled real-time synchronization between audio STT frames and video pose detection streams in production?',
        status: 'pending',
      },
    ],
  };
}

export function generateInterviewCalibrationData(): InterviewCalibrationData {
  return {
    organizationId: 'acme-corp',
    totalInterviewsAnalyzed: 37,
    overallProcessAccuracyScore: 92,
    intentMeasurementAlignment: 94,
    rubricSignalToNoiseRatio: '8.4 : 1 (High Signal Precision)',
    questionEfficacy: [
      {
        questionText: 'Describe a challenging technical project involving LLM fine-tuning latency.',
        discriminationIndex: 0.88,
        status: 'High Signal',
        measuredCompetency: 'Technical Depth & Architecture',
      },
      {
        questionText: 'How do you optimize GPU memory batching for real-time inference?',
        discriminationIndex: 0.92,
        status: 'High Signal',
        measuredCompetency: 'Problem Solving & MLOps',
      },
      {
        questionText: 'Where do you see yourself in 5 years?',
        discriminationIndex: 0.24,
        status: 'Needs Recalibration',
        measuredCompetency: 'Culture Fit',
      },
      {
        questionText: 'How do you ensure code review standards across cross-functional teams?',
        discriminationIndex: 0.76,
        status: 'Moderate Signal',
        measuredCompetency: 'Communication & Leadership',
      },
    ],
  };
}
