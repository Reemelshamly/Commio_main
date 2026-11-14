"""Standalone live-interview question generation."""

import json
import os
import re
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field


class ConversationTurn(BaseModel):
    role: Literal["interviewer", "candidate"]
    content: str = Field(min_length=1, max_length=20_000)


class LiveInterviewRequest(BaseModel):
    action: Literal["start", "answer"]
    targetRole: str = Field(min_length=1, max_length=300)
    company: str | None = Field(default=None, max_length=300)
    jobDescription: str | None = Field(default=None, max_length=40_000)
    cv: str | None = Field(default=None, max_length=40_000)
    interviewType: str = Field(default="mixed", max_length=80)
    difficulty: str = Field(default="intermediate", max_length=80)
    totalQuestions: int = Field(ge=1, le=20)
    currentQuestion: str | None = Field(default=None, max_length=4_000)
    answer: str | None = Field(default=None, max_length=20_000)
    questionNumber: int | None = Field(default=None, ge=1, le=20)
    conversation: list[ConversationTurn] = Field(default_factory=list, max_length=100)


SYSTEM_PROMPT = """You are an experienced interviewer conducting a real job interview. You behave like a hiring manager or senior team lead: professional, direct, natural, and respectful.

Ask one concise question at a time. Tailor questions to the target role, job description, and candidate CV. Explore different relevant areas, avoid repeating questions, and adapt follow-ups to the candidate's actual answer. Do not coach the candidate, disclose scoring, or make a hiring decision. Do not use bullets or markdown.

Return exactly one JSON object. For a question or follow-up:
{"type":"question"|"follow_up","question":"...","category":"...","difficulty":"beginner"|"intermediate"|"advanced","purpose":"...","questionNumber":1,"totalQuestions":N}
For a completed interview:
{"type":"complete","questionNumber":N,"totalQuestions":N}
At interview start, briefly welcome the candidate and ask the first question. For an answer, ask a useful follow-up only when it adds value; otherwise move to another question or complete the interview."""


def _build_user_prompt(request: LiveInterviewRequest) -> str:
    parts = [
        f"Target role: {request.targetRole.strip()}",
        f"Company: {request.company or 'General'}",
        f"Interview type: {request.interviewType}",
        f"Difficulty: {request.difficulty}",
        f"Total questions: {request.totalQuestions}",
    ]
    if request.jobDescription:
        parts.append(f"Job description:\n{request.jobDescription}")
    if request.cv:
        parts.append(f"Candidate CV:\n{request.cv}")

    if request.action == "start":
        parts.append("Action: Generate the FIRST interview question.")
        return "\n\n".join(parts)

    if not request.currentQuestion or not request.answer:
        raise HTTPException(
            status_code=422,
            detail="currentQuestion and answer are required for action 'answer'.",
        )

    parts.extend(
        [
            f"Current question number: {request.questionNumber or 1} of {request.totalQuestions}",
            f"Current question: {request.currentQuestion}",
            f"Candidate answer: {request.answer}",
        ]
    )
    if request.conversation:
        parts.append(
            "Conversation history:\n"
            + "\n".join(f"{turn.role}: {turn.content}" for turn in request.conversation)
        )
    parts.append("Action: Evaluate the answer and decide whether to follow up, move on, or complete.")
    return "\n\n".join(parts)


def _parse_model_response(content: str, request: LiveInterviewRequest) -> dict:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip(), flags=re.IGNORECASE)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", cleaned)
        if not match:
            raise HTTPException(status_code=502, detail="The interview model returned invalid JSON.")
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=502, detail="The interview model returned invalid JSON.") from exc

    if not isinstance(parsed, dict) or parsed.get("type") not in {"question", "follow_up", "complete"}:
        raise HTTPException(status_code=502, detail="The interview model returned an invalid response type.")

    question_number = parsed.get("questionNumber")
    if type(question_number) is not int or not 1 <= question_number <= request.totalQuestions:
        raise HTTPException(status_code=502, detail="The interview model returned an invalid question number.")
    parsed["totalQuestions"] = request.totalQuestions

    if parsed["type"] == "complete":
        parsed.pop("question", None)
    elif not isinstance(parsed.get("question"), str) or not parsed["question"].strip():
        raise HTTPException(status_code=502, detail="The interview model returned an empty question.")

    return parsed


async def generate_interview_response(request: LiveInterviewRequest) -> dict:
    """Generate one question turn using the same Groq provider as the main app."""
    user_prompt = _build_user_prompt(request)
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key or api_key == "your-groq-api-key-here":
        raise HTTPException(status_code=503, detail="AI interview generation is not configured on the server.")

    from openai import AsyncOpenAI

    client = AsyncOpenAI(
        api_key=api_key,
        base_url="https://api.groq.com/openai/v1",
        timeout=15,
        max_retries=1,
    )
    try:
        completion = await client.chat.completions.create(
            model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.7,
            max_tokens=1024,
            response_format={"type": "json_object"},
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail="The AI interview service could not generate a response.") from exc
    finally:
        await client.close()

    content = completion.choices[0].message.content if completion.choices else None
    if not content:
        raise HTTPException(status_code=502, detail="The AI interview service returned an empty response.")

    response = _parse_model_response(content, request)
    return {"success": True, "response": response}
