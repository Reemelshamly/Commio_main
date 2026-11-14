export interface RolePlayScenario {
  situationDescription: string;
  practiceObjective: string;
  simulatedPersonRole: string;
  relationship: string;
  initialAttitude: string;
  background: string;
  communicationSkills: string[];
  difficulty: 'Easy' | 'Realistic' | 'Challenging' | 'Adaptive';
  language: string;
  desiredOutcome: string;
}

export interface RolePlayTurn {
  role: 'assistant' | 'user';
  content: string;
}

export interface RolePlayGuidance {
  recommendedStrategy: string;
  openingStatement: string;
  pointsToCommunicate: string;
  possibleObjections: string;
  handlingDifficultResponses: string;
  mistakesToAvoid: string;
  practicalTips: string;
}

export interface RolePlayReport {
  overview: string;
  objectiveOutcome: 'Achieved' | 'Partially Achieved' | 'Not Yet Achieved' | 'Insufficient Evidence';
  outcomeReason: string;
  strengths: string[];
  improvements: string[];
  evidence: { quote: string; observation: string }[];
  visualObservations: string[];
  alternativeResponses: { original: string; alternative: string; whyItMayWork: string }[];
  recommendations: string[];
}

export interface RolePlayVideoMetrics {
  sampleCount: number;
  faceDetectionRate: number;
  averageEyeContactEstimate?: number;
  averagePostureEstimate?: number;
  averageLightingEstimate?: number;
}

interface RolePlayRequest {
  action: 'setup' | 'guidance' | 'turn' | 'analyze';
  interaction_format?: 'audio' | 'video';
  situation?: string;
  conversation?: RolePlayTurn[];
  scenario?: RolePlayScenario;
  transcript?: RolePlayTurn[];
  answer?: string;
  video_metrics?: RolePlayVideoMetrics;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function requiredString(value: unknown, label: string): string {
  if (typeof value !== 'string' || !value.trim()) {
    throw new Error(`The role-play service returned an invalid ${label}.`);
  }
  return value;
}

function stringArray(value: unknown, label: string): string[] {
  if (!Array.isArray(value) || !value.every((item) => typeof item === 'string')) {
    throw new Error(`The role-play service returned invalid ${label}.`);
  }
  return value;
}

function readScenario(value: unknown): RolePlayScenario {
  if (!isRecord(value)) throw new Error('The role-play service returned an invalid scenario.');
  const difficulty = value.difficulty;
  if (!['Easy', 'Realistic', 'Challenging', 'Adaptive'].includes(String(difficulty))) {
    throw new Error('The role-play service returned an invalid scenario difficulty.');
  }
  return {
    situationDescription: requiredString(value.situationDescription, 'scenario'),
    practiceObjective: requiredString(value.practiceObjective, 'scenario'),
    simulatedPersonRole: requiredString(value.simulatedPersonRole, 'scenario'),
    relationship: requiredString(value.relationship, 'scenario'),
    initialAttitude: requiredString(value.initialAttitude, 'scenario'),
    background: requiredString(value.background, 'scenario'),
    communicationSkills: stringArray(value.communicationSkills, 'communication skills'),
    difficulty: difficulty as RolePlayScenario['difficulty'],
    language: requiredString(value.language, 'scenario'),
    desiredOutcome: requiredString(value.desiredOutcome, 'scenario'),
  };
}

async function requestRolePlay(body: RolePlayRequest): Promise<Record<string, unknown>> {
  const response = await fetch('/api/role-play', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const message =
      typeof payload === 'object' &&
      payload !== null &&
      'error' in payload &&
      typeof payload.error === 'string'
        ? payload.error
        : 'The role-play service could not complete the request.';
    throw new Error(message);
  }
  if (!isRecord(payload) || payload.success !== true) {
    throw new Error('The role-play service returned an invalid response.');
  }
  return payload;
}

export function generateScenario(
  situation: string | undefined,
  conversation: RolePlayTurn[],
): Promise<{
  success: true;
  type: 'clarification' | 'scenario';
  question?: string;
  scenario?: RolePlayScenario;
}> {
  return requestRolePlay({ action: 'setup', situation, conversation }).then((payload) => {
    if (payload.type === 'clarification') {
      return {
        success: true as const,
        type: 'clarification' as const,
        question: requiredString(payload.question, 'clarifying question'),
      };
    }
    if (payload.type === 'scenario') {
      return {
        success: true as const,
        type: 'scenario' as const,
        scenario: readScenario(payload.scenario),
      };
    }
    throw new Error('The role-play service returned an unknown setup step.');
  });
}

export function generateRolePlayGuidance(
  scenario: RolePlayScenario,
): Promise<{ success: true; guidance: RolePlayGuidance }> {
  return requestRolePlay({ action: 'guidance', scenario }).then((payload) => {
    if (!isRecord(payload.guidance)) throw new Error('The role-play service returned invalid guidance.');
    const guidance = payload.guidance;
    return {
      success: true as const,
      guidance: {
        recommendedStrategy: requiredString(guidance.recommendedStrategy, 'guidance'),
        openingStatement: requiredString(guidance.openingStatement, 'guidance'),
        pointsToCommunicate: requiredString(guidance.pointsToCommunicate, 'guidance'),
        possibleObjections: requiredString(guidance.possibleObjections, 'guidance'),
        handlingDifficultResponses: requiredString(guidance.handlingDifficultResponses, 'guidance'),
        mistakesToAvoid: requiredString(guidance.mistakesToAvoid, 'guidance'),
        practicalTips: requiredString(guidance.practicalTips, 'guidance'),
      },
    };
  });
}

export function sendRolePlayTurn(
  scenario: RolePlayScenario,
  transcript: RolePlayTurn[],
  answer: string,
): Promise<{ success: true; reply: string }> {
  return requestRolePlay({ action: 'turn', scenario, transcript, answer }).then((payload) => ({
    success: true as const,
    reply: requiredString(payload.reply, 'simulated-person response'),
  }));
}

export function analyzeRolePlay(
  scenario: RolePlayScenario,
  transcript: RolePlayTurn[],
  interactionFormat: 'audio' | 'video',
  videoMetrics?: RolePlayVideoMetrics,
): Promise<{ success: true; report: RolePlayReport }> {
  return requestRolePlay({
    action: 'analyze',
    scenario,
    transcript,
    interaction_format: interactionFormat,
    video_metrics: videoMetrics,
  }).then((payload) => {
    if (!isRecord(payload.report)) throw new Error('The role-play service returned an incomplete report.');
    const report = payload.report;
    const objectiveOutcome = report.objectiveOutcome;
    if (
      objectiveOutcome !== 'Achieved' &&
      objectiveOutcome !== 'Partially Achieved' &&
      objectiveOutcome !== 'Not Yet Achieved' &&
      objectiveOutcome !== 'Insufficient Evidence'
    ) {
      throw new Error('The role-play service returned an invalid objective outcome.');
    }
    const readObjectArray = <T extends Record<string, string>>(
      value: unknown,
      fields: (keyof T)[],
      label: string,
    ): T[] => {
      if (!Array.isArray(value) || !value.every((item) => isRecord(item) && fields.every((field) => typeof item[String(field)] === 'string'))) {
        throw new Error(`The role-play service returned invalid ${label}.`);
      }
      return value.map((item) => Object.fromEntries(
        fields.map((field) => [String(field), item[String(field)]]),
      ) as T);
    };
    return {
      success: true as const,
      report: {
        overview: requiredString(report.overview, 'report overview'),
        objectiveOutcome,
        outcomeReason: requiredString(report.outcomeReason, 'report outcome'),
        strengths: stringArray(report.strengths, 'report strengths'),
        improvements: stringArray(report.improvements, 'report improvements'),
        visualObservations: stringArray(report.visualObservations, 'visual observations'),
        evidence: readObjectArray<{ quote: string; observation: string }>(
          report.evidence,
          ['quote', 'observation'],
          'report evidence',
        ),
        alternativeResponses: readObjectArray<{
          original: string;
          alternative: string;
          whyItMayWork: string;
        }>(
          report.alternativeResponses,
          ['original', 'alternative', 'whyItMayWork'],
          'alternative responses',
        ),
        recommendations: stringArray(report.recommendations, 'report recommendations'),
      },
    };
  });
}
