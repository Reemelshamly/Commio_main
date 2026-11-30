"""LLM rubric evaluator using the Groq API.

Set GROQ_API_KEY in the backend environment.
Optionally set GROQ_MODEL to override the default model.
The evaluator returns structured JSON; semantic correctness still requires testing.
"""

from __future__ import annotations

import json
import os
import re

from groq import Groq, APIStatusError, APIConnectionError
from content_rubric import CRITERIA, PRESENTATION_TYPE_GUIDANCE

DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
EVALUATION_SEED = 42
MAX_COMPLETION_TOKENS = 8192

GROQ_FALLBACK_MODELS = [
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
]


def build_prompt(evidence: dict) -> str:
    criteria_text = []
    for c in CRITERIA:
        levels = "\n".join(f"  {score}: {description}" for score, description in c["levels"].items())
        criteria_text.append(
            f"{c['id']} — {c['name']}\nDescription: {c['description']}\nScore levels:\n{levels}"
        )

    context = dict(evidence["context"])
    slides = context.pop("slides", [])
    presentation_type = context.get("presentation_type", "General speech")
    presentation_guidance = PRESENTATION_TYPE_GUIDANCE.get(
        presentation_type,
        PRESENTATION_TYPE_GUIDANCE["General speech"],
    )

    compact_segments = []
    for seg in evidence["transcript_segments"]:
        compact_segments.append({
            "id": seg["id"],
            "start": seg["start"],
            "end": seg["end"],
            "text": seg["text"],
            "source": seg["source"],
        })

    return f"""
You are Commio's careful presentation evaluator. Use only the supplied PDF text,
presentation context, and transcript. Do not fact-check claims. Do not infer
factual truth or evaluate voice, body language, eye contact, confidence, or
visual delivery.

PRESENTATION TYPE AND PURPOSE:
{presentation_type}
{presentation_guidance}

CONTEXT:
{json.dumps(context, ensure_ascii=False)}

PDF SLIDE TEXT (the source of expected topics; never presenter speech):
{json.dumps(slides, ensure_ascii=False)}

DETERMINISTIC FACTS (clues only, not automatic penalties):
{json.dumps(evidence["deterministic_metrics"], ensure_ascii=False)}

TRANSCRIPT SEGMENTS (use these IDs as evidence; do not invent IDs or timestamps):
{json.dumps(compact_segments, ensure_ascii=False)}

RUBRIC:
{chr(10).join(criteria_text)}

REQUIRED ANALYSIS:
1. Extract the PDF's major expected topics. Group related material into a
   manageable list (no more than 12 major topics). For each topic include up
   to three subtopics, key concepts, and important points, a relative importance
   (high, medium, low), and one short exact PDF quote (at most 120 characters)
   with its page number.
   Treat repeated, prominent, or section-heading material as more important
   than minor details. Do not invent requirements not supported by the PDF.
2. Separately classify every extracted topic's transcript coverage as exactly
   "fully_covered", "partially_covered", or "not_covered". Judge meaning and
   conceptual explanation, not exact wording. Accept accurate explanations in
   the presenter's own words, and do not require the PDF's order unless the
   content itself requires a sequence. Relevant additions beyond the PDF are
   welcome and are not coverage failures. Use "fully_covered" when the central
   topic and its important points are adequately explained; "partially_covered"
   when it is mentioned or some points are explained but meaningful gaps remain;
   and "not_covered" when no meaningful explanation is present. For
   "not_covered", cite one closest relevant transcript passage as context and
   explain that it does not address the expected topic; never fabricate a quote.
3. Score presentation quality separately from PDF topic coverage. Do not add a
   completeness or slide-similarity score to the quality criteria. Evaluate
   clarity, organization, logical flow, explanations, examples, purposeful
   repetition, objectives when provided, and conclusion using the rubric.
4. Evaluate explanations by whether they help the stated audience understand
   the expected material. Judge examples for relevance and usefulness; do not
   penalize the absence of examples when they are not needed.
5. Treat repetition as a weakness only when it adds no teaching, emphasis, or
   explanatory value and materially harms the presentation. For educational
   lessons, repetition, modeled examples, learner-directed questions,
   demonstrations, scaffolding, and recaps can be intentional teaching methods.
6. Every topic classification, strength, and improvement must cite one
   supplied transcript segment using its exact segment ID and an exact
   substring quote (at most 160 characters). The application will attach its
   timestamp. Avoid repeating the same quote unnecessarily.
   Never invent a segment ID or quote. If evidence is insufficient, do not
   manufacture a finding.

QUALITY SCORING RULES:
- Score each assessable quality criterion from 1 to 5 using the rubric.
- Mark a criterion assessable=false if evidence is insufficient to judge it fairly.
- Objective alignment requires supplied objectives. If none are supplied, mark it unassessable.
- Do not penalize a presentation merely for being short or concise.
- Do not assume an introduction or conclusion is absent merely because the transcript is partial.
- Return at most three specific strengths and three improvement areas, only when supported by evidence.
- Recommendations must be actionable and relevant to the evidence.
- Be calibrated: do not give 5s by default, and do not manufacture weaknesses to fill a quota.
- Keep each rationale and summary to one concise sentence.
- Output valid JSON only, with this shape:
{{
  "expected_topics": [
    {{
      "topic_id": "topic_001",
      "name": "major topic",
      "importance": "high",
      "subtopics": ["subtopic"],
      "key_concepts": ["concept"],
      "important_points": ["important point"],
      "pdf_evidence": [{{"page": 1, "quote": "exact PDF excerpt"}}]
    }}
  ],
  "topic_coverage": [
    {{
      "topic_id": "topic_001",
      "status": "fully_covered",
      "rationale": "how well this topic is explained relative to its importance",
      "evidence": [
        {{
          "segment_id": "seg_0001",
          "quote": "exact transcript excerpt",
          "interpretation": "why this supports the classification"
        }}
      ]
    }}
  ],
  "criteria": [
    {{
      "criterion_id": "organization",
      "assessable": true,
      "score_1_to_5": 4,
      "rationale": "brief explanation",
      "evidence": [
        {{
          "segment_id": "seg_0001",
          "quote": "exact quote copied from that segment",
          "interpretation": "why this supports the score"
        }}
      ],
      "improvement": "specific recommendation or empty string"
    }}
  ],
  "strengths": [
    {{
      "title": "short title",
      "description": "specific supported strength",
      "evidence": [
        {{"segment_id": "seg_0001", "quote": "exact transcript excerpt"}}
      ]
    }}
  ],
  "areas_to_improve": [
    {{
      "title": "short title",
      "description": "specific issue supported by evidence",
      "recommendation": "actionable change",
      "evidence": [
        {{"segment_id": "seg_0002", "quote": "exact transcript excerpt"}}
      ]
    }}
  ],
  "topic_coverage_summary": "short summary of weighted PDF topic coverage",
  "quality_summary": "short summary of presentation quality",
  "overall_summary": "short balanced summary",
  "limitations": ["limitations due to missing context or evidence"]
}}
Extract topics only from the PDF. Include one coverage classification for every
topic. Include every quality criterion exactly once. PDF quotes must come from
the indicated slide page; transcript quotes and IDs must come from the transcript.
""".strip()


def _extract_json(text: str) -> dict:
    text = (text or "").strip()
    # Accommodate fenced JSON, but reject non-JSON outputs after extraction.
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("The model did not return a JSON object.")
        value = json.loads(text[start:end + 1])
    if not isinstance(value, dict):
        raise ValueError("The model output must be a JSON object.")
    return value


def _normalize_findings(value, field_name: str) -> tuple[list[dict], list[str]]:
    if value is None:
        return [], [f"The evaluator omitted the {field_name} list."]

    if isinstance(value, list):
        findings = [item for item in value if isinstance(item, dict)]
        warnings = []
        if len(findings) != len(value):
            warnings.append(
                f"Non-object entries in {field_name} were ignored."
            )
        return findings, warnings

    if isinstance(value, dict):
        if "title" in value or "description" in value:
            return [value], [
                f"The evaluator returned {field_name} as one object; it was normalized to a list."
            ]
        for wrapper_key in ("items", "findings"):
            wrapped = value.get(wrapper_key)
            if isinstance(wrapped, list):
                findings = [item for item in wrapped if isinstance(item, dict)]
                warnings = [
                    f"The evaluator returned {field_name} in a wrapped object; it was normalized."
                ]
                if len(findings) != len(wrapped):
                    warnings.append(
                        f"Non-object entries in {field_name} were ignored."
                    )
                return findings, warnings

    return [], [
        f"The evaluator returned {field_name} as {type(value).__name__}; "
        "it was ignored because a list was expected."
    ]


def _groq_error_code(error: APIStatusError) -> str | None:
    body = getattr(error, "body", None)
    if not isinstance(body, dict):
        return None
    details = body.get("error")
    if not isinstance(details, dict):
        return None
    code = details.get("code")
    return str(code) if code else None


def _completion_options(model: str) -> dict:
    options = {"max_completion_tokens": MAX_COMPLETION_TOKENS}
    if model.startswith("openai/gpt-oss-"):
        options["reasoning_effort"] = "low"
    elif model == "qwen/qwen3.8-27b":
        options["reasoning_effort"] = "none"
    return options



def evaluate_content(
    evidence: dict,
    model_name: str | None = None,
) -> dict:
    """
    Evaluate presentation content using Groq.

    Primary model: GPT-OSS 120B
    Fallback models: GPT-OSS 20B, Qwen 3.8 27B
    """

    # 1. Get the API key from the backend environment
    api_key = os.getenv("GROQ_API_KEY")

    if not api_key:
        raise RuntimeError(
            "Missing Groq API key. Set GROQ_API_KEY "
            "in the backend environment before running Commio."
        )

    # 2. Select primary and fallback models
    primary_model = (
        model_name
        or os.getenv("GROQ_MODEL")
        or DEFAULT_GROQ_MODEL
    )

    models = list(dict.fromkeys(
        [primary_model] + GROQ_FALLBACK_MODELS
    ))

    # 3. Create Groq client
    client = Groq(
        api_key=api_key,
        max_retries=2,
        timeout=120.0,
    )

    prompt = build_prompt(evidence)
    errors_seen = []

    try:
        # 4. Try the models one by one
        for model in models:

            print(f"Trying Groq model: {model}")

            try:
                response = client.chat.completions.create(
                    model=model,
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "You are Commio's professional "
                                "presentation-content evaluator. "
                                "Follow the rubric carefully. "
                                "Return valid JSON only."
                            ),
                        },
                        {
                            "role": "user",
                            "content": prompt,
                        },
                    ],
                    temperature=0.0,
                    seed=EVALUATION_SEED,
                    **_completion_options(model),
                )

                # 5. Extract and validate the JSON response
                if not response.choices:
                    raise ValueError("The model returned no choices.")

                choice = response.choices[0]
                response_text = choice.message.content
                finish_reason = getattr(choice, "finish_reason", None)

                if not response_text:
                    reason = finish_reason or "unknown"
                    raise ValueError(
                        f"The model returned empty content "
                        f"(finish reason: {reason})."
                    )

                try:
                    result = _extract_json(response_text)
                except json.JSONDecodeError as exc:
                    detail = (
                        "the response reached its completion-token limit"
                        if finish_reason == "length"
                        else "the response was not valid JSON"
                    )
                    raise ValueError(
                        f"The model returned incomplete output: {detail} "
                        f"(finish reason: {finish_reason or 'unknown'})."
                    ) from exc
                strengths, strength_warnings = _normalize_findings(
                    result.get("strengths"),
                    "strengths",
                )
                improvements, improvement_warnings = _normalize_findings(
                    result.get("areas_to_improve"),
                    "areas_to_improve",
                )
                result["strengths"] = strengths
                result["areas_to_improve"] = improvements

                valid_criterion_ids = {criterion["id"] for criterion in CRITERIA}
                criteria = result.get("criteria")
                has_valid_criteria = isinstance(criteria, list) and any(
                    isinstance(item, dict)
                    and item.get("criterion_id") in valid_criterion_ids
                    for item in criteria
                )

                if not strengths and not improvements and not has_valid_criteria:
                    raise ValueError(
                        "Model returned no usable findings or recognized criteria."
                    )
                metadata = {
                    "provider": "Groq",
                    "model": model,
                    "temperature": 0.0,
                    "seed": EVALUATION_SEED,
                }
                response_warnings = strength_warnings + improvement_warnings
                if response_warnings:
                    metadata["response_warnings"] = response_warnings
                result["_commio_metadata"] = metadata

                print(f"Evaluation successful using {model}")
                print(f"MODEL USED FOR EVALUATION: {model}")

                return result

            except (APIStatusError, APIConnectionError) as exc:

                status_code = getattr(exc, "status_code", None)
                error_code = _groq_error_code(exc) if isinstance(
                    exc,
                    APIStatusError,
                ) else None

                errors_seen.append(
                    f"{model}: {type(exc).__name__}"
                    f"{f' ({error_code})' if error_code else ''}: {exc}"
                )

                print(f"Groq error with {model}: {exc}")

                # Authentication errors cannot be fixed by changing models
                if status_code in (401, 403):
                    raise RuntimeError(
                        "Groq authentication or permission error. "
                        "Check the backend GROQ_API_KEY and account access."
                    ) from exc

                # Try the next model for unavailable models,
                # rate limits, connection problems, and server errors.
                retryable = (
                    isinstance(exc, APIConnectionError)
                    or error_code == "json_validate_failed"
                    or status_code in (404, 408, 409, 429)
                    or (
                        status_code is not None
                        and status_code >= 500
                    )
                )

                if retryable:
                    if error_code == "json_validate_failed":
                        print(
                            f"Groq could not validate the JSON response from "
                            f"{model}; trying the next model."
                        )
                        continue
                    print(f"Switching from {model} to the next model.")
                    continue

                raise RuntimeError(
                    f"Non-retryable Groq error with {model}: {exc}"
                ) from exc

            except (ValueError, IndexError, AttributeError) as exc:

                errors_seen.append(
                    f"{model}: Invalid response: {exc}"
                )

                print(
                    f"Invalid response from {model}: {exc}. "
                    "Trying the next model."
                )

                continue

        # 6. All models failed
        raise RuntimeError(
            "All configured Groq models failed to evaluate the content.\n"
            + "\n".join(errors_seen)
        )

    finally:
        client.close()


