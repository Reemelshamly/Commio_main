"""AI-assisted scenario setup and free role-play conversation."""

import json
import logging
import os
import re
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError

logger = logging.getLogger(__name__)


class RolePlayTurn(BaseModel):
    role: Literal["assistant", "user"]
    content: str = Field(min_length=1, max_length=20_000)


class RolePlayScenario(BaseModel):
    situationDescription: str = Field(min_length=1, max_length=8_000)
    practiceObjective: str = Field(min_length=1, max_length=2_000)
    simulatedPersonRole: str = Field(min_length=1, max_length=300)
    relationship: str = Field(min_length=1, max_length=500)
    initialAttitude: str = Field(min_length=1, max_length=300)
    background: str = Field(min_length=1, max_length=8_000)
    communicationSkills: list[str] = Field(min_length=1, max_length=20)
    difficulty: Literal["Easy", "Realistic", "Challenging", "Adaptive"]
    language: str = Field(min_length=1, max_length=100)
    desiredOutcome: str = Field(min_length=1, max_length=2_000)


class RolePlayRequest(BaseModel):
    action: Literal["setup", "guidance", "turn", "analyze"]
    situation: str | None = Field(default=None, max_length=8_000)
    interaction_format: Literal["audio", "video"] = "audio"
    conversation: list[RolePlayTurn] = Field(default_factory=list, max_length=60)
    scenario: RolePlayScenario | None = None
    transcript: list[RolePlayTurn] = Field(default_factory=list, max_length=100)
    answer: str | None = Field(default=None, max_length=20_000)
    video_metrics: dict[str, Any] | None = None


SETUP_PROMPT = """You are Commio's scenario setup assistant. Help a user prepare a realistic communication role-play from their own situation.
Ask only targeted questions for essential missing context. Do not repeat information already supplied. If there is enough context, generate a complete scenario and let the user review it.
Return one JSON object. To ask a question: {"type":"clarification","question":"..."}.
To finish setup: {"type":"scenario","scenario":{"situationDescription":"...","practiceObjective":"...","simulatedPersonRole":"...","relationship":"...","initialAttitude":"...","background":"...","communicationSkills":["..."],"difficulty":"Realistic","language":"English","desiredOutcome":"..."}}.
Use difficulty Easy, Realistic, Challenging, or Adaptive. Keep the scenario practical and consistent."""

GUIDANCE_PROMPT = """You are Commio. Give optional pre-session guidance for the supplied communication scenario. This guidance is only for preparation; it must not be used or shown during role-play.
Return one JSON object with string fields recommendedStrategy, openingStatement, pointsToCommunicate, possibleObjections, handlingDifficultResponses, mistakesToAvoid, and practicalTips. Keep guidance concise, specific, and supportive."""

TURN_PROMPT = """You are playing the simulated person in a realistic communication role-play. Speak naturally in first person, stay consistent with the scenario and selected difficulty, and adapt to the user's actual words.
Do not coach, evaluate, suggest responses, explain the exercise, or speak for the user. Never break character. Keep each reply to at most three concise sentences and end naturally without asking a generic follow-up unless the simulated person would genuinely ask one.
Return one JSON object: {"reply":"..."}."""

ANALYSIS_PROMPT = """You are Commio, reviewing a completed communication role-play. Base every observation on the supplied conversation; never invent evidence or claim to know internal emotions.
Return one JSON object with: overview (string), objectiveOutcome (one of "Achieved", "Partially Achieved", "Not Yet Achieved", "Insufficient Evidence"), outcomeReason (string), strengths (array of strings), improvements (array of strings), evidence (array of {"quote":string,"observation":string}), visualObservations (array of strings), alternativeResponses (array of {"original":string,"alternative":string,"whyItMayWork":string}), recommendations (array of strings).
Quote actual user language for evidence. If the conversation is too short, use Insufficient Evidence and explain why. Do not generate numerical scores. For audio sessions, visualObservations must be empty. For video sessions, only describe signals explicitly present in the supplied camera estimates; call these estimates, avoid claims about internal emotions or intent, and say when evidence is insufficient."""


def _json_object(content: str) -> dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip(), flags=re.IGNORECASE)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", cleaned)
        if not match:
            raise HTTPException(status_code=502, detail="The role-play AI returned invalid JSON.")
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=502, detail="The role-play AI returned invalid JSON.") from exc
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=502, detail="The role-play AI returned an invalid response.")
    return parsed


def _scenario_context(request: RolePlayRequest) -> str:
    if request.scenario is None:
        raise HTTPException(status_code=422, detail="Scenario details are required.")
    return json.dumps(request.scenario.model_dump(mode="json"), ensure_ascii=False)


async def _complete(system_prompt: str, user_prompt: str) -> dict[str, Any]:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key or api_key == "your-groq-api-key-here":
        raise HTTPException(status_code=503, detail="AI role-play is not configured on the server.")

    try:
        from openai import AsyncOpenAI
    except ImportError as exc:
        raise HTTPException(status_code=503, detail="The AI role-play client is unavailable on the server.") from exc

    client = AsyncOpenAI(
        api_key=api_key,
        base_url="https://api.groq.com/openai/v1",
        timeout=30,
        max_retries=1,
    )
    try:
        completion = await client.chat.completions.create(
            model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.6,
            max_tokens=1800,
            response_format={"type": "json_object"},
        )
    except Exception as exc:
        logger.exception("Role-play model request failed")
        raise HTTPException(status_code=502, detail="The role-play AI could not generate a response.") from exc
    finally:
        await client.close()

    content = completion.choices[0].message.content if completion.choices else None
    if not content:
        raise HTTPException(status_code=502, detail="The role-play AI returned an empty response.")
    return _json_object(content)


async def generate_role_play_response(request: RolePlayRequest) -> dict[str, Any]:
    if request.action == "setup":
        history = "\n".join(f"{turn.role}: {turn.content}" for turn in request.conversation)
        if request.situation:
            history = f"{history}\nuser: {request.situation}".strip()
        if not history:
            raise HTTPException(status_code=422, detail="Describe the situation you want to practice.")
        result = await _complete(SETUP_PROMPT, history)
        if result.get("type") == "clarification":
            question = result.get("question")
            if not isinstance(question, str) or not question.strip():
                raise HTTPException(status_code=502, detail="The role-play AI returned an empty setup question.")
            return {"success": True, "type": "clarification", "question": question.strip()}
        if result.get("type") != "scenario" or not isinstance(result.get("scenario"), dict):
            raise HTTPException(status_code=502, detail="The role-play AI returned an invalid scenario.")
        try:
            scenario = RolePlayScenario.model_validate(result["scenario"])
        except ValidationError as exc:
            raise HTTPException(status_code=502, detail="The role-play AI returned an incomplete scenario.") from exc
        return {"success": True, "type": "scenario", "scenario": scenario.model_dump(mode="json")}

    scenario = _scenario_context(request)
    if request.action == "guidance":
        guidance = await _complete(GUIDANCE_PROMPT, scenario)
        required = (
            "recommendedStrategy",
            "openingStatement",
            "pointsToCommunicate",
            "possibleObjections",
            "handlingDifficultResponses",
            "mistakesToAvoid",
            "practicalTips",
        )
        if any(not isinstance(guidance.get(key), str) or not guidance[key].strip() for key in required):
            raise HTTPException(status_code=502, detail="The role-play AI returned incomplete preparation guidance.")
        return {"success": True, "guidance": guidance}

    if request.action == "turn":
        if not request.answer or not request.answer.strip():
            raise HTTPException(status_code=422, detail="A role-play response is required.")
        transcript = "\n".join(f"{turn.role}: {turn.content}" for turn in request.transcript)
        result = await _complete(
            TURN_PROMPT,
            f"Scenario: {scenario}\n\nConversation so far:\n{transcript}\n\nUser's latest response: {request.answer}",
        )
        reply = result.get("reply")
        if not isinstance(reply, str) or not reply.strip():
            raise HTTPException(status_code=502, detail="The simulated person returned an empty response.")
        return {"success": True, "reply": reply.strip()}

    if len(request.transcript) < 2:
        raise HTTPException(status_code=422, detail="The conversation is too short to generate a report.")
    transcript = "\n".join(f"{turn.role}: {turn.content}" for turn in request.transcript)
    visual_context = ""
    if request.interaction_format == "video":
        visual_context = (
            "\n\nBrowser camera estimates (heuristic and not a validated communication score):\n"
            + json.dumps(request.video_metrics, ensure_ascii=False)
            if request.video_metrics
            else "\n\nNo usable camera estimates were captured, so visual findings must state insufficient evidence."
        )
    report = await _complete(
        ANALYSIS_PROMPT,
        f"Scenario: {scenario}\n\nInteraction format: {request.interaction_format}"
        f"{visual_context}\n\nConversation:\n{transcript}",
    )
    if (
        not isinstance(report.get("overview"), str)
        or not isinstance(report.get("outcomeReason"), str)
        or report.get("objectiveOutcome")
        not in {"Achieved", "Partially Achieved", "Not Yet Achieved", "Insufficient Evidence"}
    ):
        raise HTTPException(status_code=502, detail="The role-play AI returned an incomplete report.")
    sections = ("strengths", "improvements", "visualObservations", "evidence", "alternativeResponses", "recommendations")
    if any(not isinstance(report.get(field), list) for field in sections):
        raise HTTPException(status_code=502, detail="The role-play AI returned an invalid report section.")
    for field in ("strengths", "improvements", "visualObservations", "recommendations"):
        if not all(isinstance(item, str) for item in report[field]):
            raise HTTPException(status_code=502, detail="The role-play AI returned invalid report findings.")
    for field, keys in (
        ("evidence", ("quote", "observation")),
        ("alternativeResponses", ("original", "alternative", "whyItMayWork")),
    ):
        if any(
            not isinstance(item, dict) or any(not isinstance(item.get(key), str) for key in keys)
            for item in report[field]
        ):
            raise HTTPException(status_code=502, detail="The role-play AI returned invalid report evidence.")
    if request.interaction_format == "audio" or not request.video_metrics:
        report["visualObservations"] = []
    user_text = "\n".join(turn.content for turn in request.transcript if turn.role == "user")
    for field, quote_key in (("evidence", "quote"), ("alternativeResponses", "original")):
        supported = [
            item for item in report[field]
            if item[quote_key].strip() and item[quote_key].strip().casefold() in user_text.casefold()
        ]
        if len(supported) != len(report[field]):
            logger.warning("Removed role-play report items without matching user transcript evidence.")
        report[field] = supported
    return {"success": True, "report": report}
