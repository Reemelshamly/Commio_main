import type { InterviewContext, ConversationTurn } from './interview-engine-types';

export interface InterviewApiStartBody extends InterviewContext {
  action: 'start';
}

export interface InterviewApiAnswerBody extends InterviewContext {
  action: 'answer';
  currentQuestion: string;
  answer: string;
  questionNumber: number;
  conversation?: ConversationTurn[];
}

async function postInterview(body: InterviewApiStartBody | InterviewApiAnswerBody) {
  const res = await fetch('/api/interview', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });

  const data = (await res.json()) as {
    success: boolean;
    error?: string;
    fallback?: boolean;
    notice?: string;
    response?: {
      type: 'question' | 'follow_up' | 'complete';
      question?: string;
      category?: string;
      difficulty?: string;
      purpose?: string;
      followUpReason?: string;
      questionNumber: number;
      totalQuestions: number;
    };
    feedback?: {
      strengths: string[];
      improvements: string[];
      score: number;
      summary: string;
    };
  };

  if (!res.ok || !data.success) {
    throw new Error(data.error || `Interview request failed (${res.status})`);
  }

  return data;
}

export function startInterviewRequest(ctx: InterviewContext) {
  return postInterview({ action: 'start', ...ctx });
}

export function answerInterviewRequest(
  ctx: InterviewContext,
  payload: {
    currentQuestion: string;
    answer: string;
    questionNumber: number;
    conversation: ConversationTurn[];
  }
) {
  return postInterview({
    action: 'answer',
    ...ctx,
    ...payload,
  });
}
