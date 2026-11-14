/**
 * Interview context shared across the whole interview session.
 * Everything needed to tailor questions and evaluate answers.
 */
export interface InterviewContext {
  targetRole: string;
  company?: string;
  jobDescription?: string;
  cv?: string;
  interviewType: string;
  difficulty: string;
  totalQuestions: number;
}

/** A single turn in the conversation history. */
export interface ConversationTurn {
  role: 'interviewer' | 'candidate';
  content: string;
}

/**
 * Decision the interviewer makes after a candidate answer.
 * - followUp: dig deeper on the same question before moving on.
 * - nextQuestion: move to the next question in the plan.
 * - complete: interview is finished.
 */
export type InterviewDecision = 'followUp' | 'nextQuestion' | 'complete';

export type InterviewResponseType = 'question' | 'follow_up' | 'complete';

export interface InterviewModelResponse {
  type: InterviewResponseType;
  question?: string;
  category?: string;
  difficulty?: string;
  purpose?: string;
  followUpReason?: string;
  questionNumber: number;
  totalQuestions: number;
}

export interface StartInterviewResult {
  success: true;
  response: InterviewModelResponse;
  fallback?: boolean;
  notice?: string;
}

export interface ProcessAnswerResult {
  success: true;
  response: InterviewModelResponse;
  feedback: {
    strengths: string[];
    improvements: string[];
    score: number;
    summary: string;
  };
  fallback?: boolean;
  notice?: string;
}

export interface InterviewEngineError {
  success: false;
  error: string;
}

export type StartInterviewResponse = StartInterviewResult | InterviewEngineError;
export type ProcessAnswerResponse = ProcessAnswerResult | InterviewEngineError;
