"""
Stage 4+5: Combined Relevance Scoring + Incremental Verdict Aggregation
Single-pass LLM evaluation with progressive interview profiling

The model is served by Groq's OpenAI-compatible HTTP API. This replaces the
previous local Ollama dependency: Groq provides the same Llama-class
checkpoints without requiring a multi-GB local download or a separate
ollama serve process.
"""
import json
import os
import sys
import time
from pathlib import Path

# ─────────────────────────────
# Groq client
# ─────────────────────────────
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
CONTEXT_TOKENS = int(os.getenv("TIPS_GROQ_CONTEXT_TOKENS", "8192"))
REQUEST_TIMEOUT = int(os.getenv("TIPS_GROQ_TIMEOUT", "900"))

CHARS_PER_TOKEN = 4


def _groq_client():
    from openai import OpenAI

    return OpenAI(
        api_key=GROQ_API_KEY,
        base_url="https://api.groq.com/openai/v1",
        timeout=REQUEST_TIMEOUT,
        max_retries=3,
    )


def count_tokens(text: str) -> int:
    return max(1, len(text) // CHARS_PER_TOKEN)


def truncate_answer_tail(answer: str, max_tokens: int) -> str:
    max_chars = max_tokens * CHARS_PER_TOKEN
    if len(answer) <= max_chars:
        return answer
    return answer[-max_chars:]


def ensure_groq_available() -> None:
    """Fail early and clearly when the Groq API key is missing."""
    if not GROQ_API_KEY:
        raise RuntimeError(
            "GROQ_API_KEY is not set. Add your Groq API key to .env or the "
            "environment to enable LLM-driven scoring."
        )
    print(f"Groq ready using model {GROQ_MODEL}", flush=True)


def chat(prompt: str, max_tokens: int, response_format: dict = None) -> str:
    """Single non-streaming completion, constrained to JSON output."""
    client = _groq_client()
    try:
        kwargs = {
            "model": GROQ_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.0,
            "max_tokens": max_tokens,
        }
        if response_format is not None:
            kwargs["response_format"] = response_format
        response = client.chat.completions.create(**kwargs)
    except Exception as exc:
        raise RuntimeError(f"Groq request failed: {type(exc).__name__}: {exc}") from exc

    return response.choices[0].message.content or ""


def chat_json(prompt: str, max_tokens: int) -> str:
    """JSON-constrained completion with a freeform fallback if the model rejects json_object mode."""
    try:
        return chat(prompt, max_tokens, response_format={"type": "json_object"})
    except RuntimeError as exc:
        message = str(exc)
        if "json_validate" in message or "Failed to validate JSON" in message:
            print(f"  [warn] Groq rejected strict JSON mode; falling back to freeform output", flush=True)
            return chat(prompt, max_tokens)
        raise


def extract_last_json(text: str):
    """Extract the LAST valid JSON object from model output."""
    start = -1
    depth = 0
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start != -1:
                candidate = text[start:i + 1]
                try:
                    return json.loads(candidate)
                except Exception:
                    start = -1
                    depth = 0
    return None


# -------------------------------
# Output normalization
# -------------------------------
COMPETENCY_KEYS = (
    "technical_depth",
    "system_design",
    "production_experience",
    "communication_clarity",
    "problem_solving",
)

# A small local model often answers on a 0-10 scale and paraphrases the verdict
# labels. Without coercion those values land in the report out of range, and an
# 8/10 relevance would be silently clamped to a perfect 1.0.
def normalize_score(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number > 1.0:
        number = number / 10.0 if number <= 10.0 else 1.0
    return round(max(0.0, min(1.0, number)), 3)


def normalize_incremental_verdict(value) -> str:
    text = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    if not text:
        return "no_signal"
    if "strong" in text:
        return "strong_progress"
    if any(word in text for word in ("adequate", "sufficient", "good", "acceptable")):
        return "adequate_progress"
    if any(word in text for word in ("weak", "poor", "insufficient")):
        return "weak_progress"
    return "no_signal"


def normalize_final_verdict(value) -> str:
    text = str(value or "").strip().upper().replace("-", "_").replace(" ", "_")
    if "STRONG" in text:
        return "STRONG_HIRE"
    if "BORDERLINE" in text:
        return "BORDERLINE"
    if "NO_HIRE" in text or "NOREJECT" in text:
        return "NO_HIRE"
    if "HIRE" in text:
        return "HIRE"
    return "NO_HIRE"


def normalize_confidence(value) -> str:
    text = str(value or "").strip().upper()
    if "HIGH" in text:
        return "HIGH"
    if "LOW" in text:
        return "LOW"
    return "MEDIUM"


# -------------------------------
# Load Data
# -------------------------------
def load_jd(jd_path: str) -> str:
    with open(jd_path, 'r') as f:
        return f.read().strip()

def load_qa_pairs(qa_path: str) -> list:
    with open(qa_path, 'r') as f:
        data = json.load(f)
    return data.get("qa_pairs", [])

# -------------------------------
# Build QA History Summary
# -------------------------------
def build_qa_summary(qa_history: list) -> str:
    """Build concise summary of previous QAs."""
    if not qa_history:
        return "This is the first question."
    
    summary_lines = []
    for item in qa_history[-3:]:  # Last 3 QAs only to save tokens
        q = item['question'][:60]
        rel = item['relevance_score']
        verdict = item['incremental_verdict']
        summary_lines.append(f"Q: {q}\nRelevance: {rel:.2f}, Verdict: {verdict}")
    
    return "\n\n".join(summary_lines)

# -------------------------------
# Combined Scoring + Incremental Verdict
# -------------------------------
def score_and_assess(
    jd_text: str,
    question: str,
    answer: str,
    qa_history: list,
    checkpoint_num: int
):
    """
    Single LLM call to:
    1. Score relevance to JD
    2. Extract keywords
    3. Assess competency dimensions
    4. Give incremental verdict
    """
    start_time = time.time()
    
    # Token management: use configured context window, not a hardcoded guess.
    jd_tokens = count_tokens(jd_text)
    q_tokens = count_tokens(question)
    a_tokens = count_tokens(answer)
    
    RESERVED_TOKENS = 1500
    available_total = CONTEXT_TOKENS - RESERVED_TOKENS
    
    # Cap the JD at roughly half the available budget so the answer and
    # JSON template have room. A very long JD otherwise crowds out the
    # model's output window and triggers empty generations.
    if jd_tokens > available_total * 0.55:
        max_jd_chars = int(available_total * 0.55 * CHARS_PER_TOKEN)
        jd_text = jd_text[:max_jd_chars] + "\n...[JD truncated]..."
        jd_tokens = count_tokens(jd_text)
    
    available_for_answer = available_total - jd_tokens - q_tokens
    
    if available_for_answer < 100:
        available_for_answer = 100
    
    print(f"  Tokens | JD={jd_tokens} Q={q_tokens} A={a_tokens} Available={available_for_answer}", flush=True)
    
    if a_tokens > available_for_answer:
        print(f"  Truncating answer from {a_tokens} to {available_for_answer} tokens", flush=True)
        answer = truncate_answer_tail(answer, available_for_answer)
    
    # Build history summary
    history_summary = build_qa_summary(qa_history)
    
    prompt = f"""You are evaluating a candidate interview for the role defined in the provided Job Description.

Job Description:
{jd_text}

Interview Progress: Question {checkpoint_num}

Previous Questions Summary:
{history_summary}

Current Question:
{question}

Current Answer:
{answer}

TASK 1: Score this answer's relevance to the job description
- Evaluate semantic overlap (skills, tools, concepts, responsibilities)
- Extract matched keywords
- Provide reasoning

Scoring rubric:
0.0–0.2 → no relevance
0.2–0.4 → weak relevance
0.4–0.6 → partial relevance
0.6–0.8 → strong relevance
0.8–1.0 → direct relevance

TASK 2: Assess candidate competency SO FAR (questions 1 to {checkpoint_num})
Based on CUMULATIVE evidence across all {checkpoint_num} questions:
- technical_depth: ML/AI technical knowledge (0.0-1.0)
- system_design: Architecture thinking (0.0-1.0)
- production_experience: Real-world deployment (0.0-1.0)
- communication_clarity: Explanation quality (0.0-1.0)
- problem_solving: Analytical approach (0.0-1.0)

Give incremental verdict: "strong_progress", "adequate_progress", "weak_progress", or "no_signal"

TASK 3: Give grammar and phrasing feedback for the candidate's current answer
- Treat the answer as speech-to-text: ignore likely transcription artifacts, disfluencies, and punctuation errors.
- Suggest up to 3 corrections only for clear grammar or awkward phrasing; include the original phrase, a corrected phrase, and a brief explanation.
- Provide a polished version only when it meaningfully improves grammar or clarity. Preserve the candidate's meaning and facts; do not add details.
- If no clear correction is needed, return an empty corrections array, an empty polished_answer, and a brief positive summary.
- This feedback is for coaching only and MUST NOT affect any score, competency assessment, or hiring verdict.

Rules:
- Base ALL scores on demonstrated evidence
- Lower scores = weak/missing evidence
- Higher scores = concrete examples + depth
- Use ONLY provided content, NO hallucination

Respond with ONLY valid JSON:
{{
  "relevance_score": float,
  "matched_keywords": [string],
  "relevance_reason": string,
  "technical_depth": float,
  "system_design": float,
  "production_experience": float,
  "communication_clarity": float,
  "problem_solving": float,
  "incremental_verdict": string,
  "assessment_reason": string,
  "grammar_feedback": {{
    "summary": string,
    "corrections": [
      {{"original": string, "suggestion": string, "explanation": string}}
    ],
    "polished_answer": string
  }}
}}""".strip()
    
    print(f"  Running LLM (combined scoring + assessment)...", flush=True)

    generated_only = chat_json(prompt, max_tokens=1400)

    elapsed = time.time() - start_time
    print(f"  LLM finished in {elapsed:.2f}s", flush=True)

    result = extract_last_json(generated_only)
    
    if result is None:
        print("  ERROR: Invalid JSON from LLM", flush=True)
        print("  Generated:", generated_only[:200], flush=True)
        return {
            "relevance_score": 0.0,
            "matched_keywords": [],
            "relevance_reason": "LLM output invalid",
            "technical_depth": 0.0,
            "system_design": 0.0,
            "production_experience": 0.0,
            "communication_clarity": 0.0,
            "problem_solving": 0.0,
            "incremental_verdict": "no_signal",
            "assessment_reason": "LLM output invalid",
            "grammar_feedback": None
        }
    
    return result

# -------------------------------
# Final Verdict
# -------------------------------
def get_final_verdict(jd_text: str, timeline: list):
    """Ask LLM for final hiring verdict based on complete interview."""
    start_time = time.time()
    
    # Token management
    jd_tokens = count_tokens(jd_text)
    RESERVED_TOKENS = 800
    available_total = CONTEXT_TOKENS - RESERVED_TOKENS
    
    if jd_tokens > available_total * 0.5:
        max_jd_chars = int(available_total * 0.5 * CHARS_PER_TOKEN)
        jd_text = jd_text[:max_jd_chars] + "\n...[JD truncated]..."
    
    # Build comprehensive summary
    qa_summary = []
    for entry in timeline:
        q = entry['question'][:80]
        rel = entry['relevance_score']
        verdict = entry['incremental_verdict']
        scores = entry['competency_scores']
        qa_summary.append(
            f"Q: {q}\n"
            f"Relevance: {rel:.2f}, Verdict: {verdict}\n"
            f"Scores: Tech={scores['technical_depth']:.2f} Design={scores['system_design']:.2f} "
            f"Prod={scores['production_experience']:.2f}"
        )
    
    summary_text = "\n\n".join(qa_summary)

    # Final scores from last checkpoint. A short or silent recording can produce
    # no QA pairs at all, so fall back to a zeroed profile rather than indexing
    # an empty timeline.
    if timeline:
        final_scores = timeline[-1]['competency_scores']
    else:
        final_scores = {key: 0.0 for key in COMPETENCY_KEYS}
    
    prompt = f"""You are making a final hiring decision strictly based on the provided Job Description and interview evidence.

Job Description:
{jd_text}

Complete Interview Summary ({len(timeline)} questions):
{summary_text}

Final Cumulative Competency Scores:
- Technical Depth: {final_scores['technical_depth']:.2f}
- System Design: {final_scores['system_design']:.2f}
- Production Experience: {final_scores['production_experience']:.2f}
- Communication Clarity: {final_scores['communication_clarity']:.2f}
- Problem Solving: {final_scores['problem_solving']:.2f}

Based on the COMPLETE interview, make a hiring decision:

Verdict options:
- "STRONG_HIRE": Exceeds expectations, clear hire
- "HIRE": Meets requirements, would hire
- "BORDERLINE": Mixed signals, need more data
- "NO_HIRE": Does not meet requirements

Confidence levels: "HIGH", "MEDIUM", "LOW"

Provide:
1. Final verdict
2. Confidence level
3. Overall score (0.0-1.0)
4. Detailed reason (2-3 sentences)

Respond with ONLY valid JSON:
{{
  "verdict": string,
  "confidence": string,
  "overall_score": float,
  "reason": string
}}""".strip()
    
    print("\nRunning final verdict LLM...", flush=True)

    generated_only = chat_json(prompt, max_tokens=800)

    elapsed = time.time() - start_time
    print(f"Final verdict LLM finished in {elapsed:.2f}s", flush=True)

    result = extract_last_json(generated_only)
    
    if result is None:
        print("ERROR: Invalid JSON from final verdict LLM", flush=True)
        print("Generated:", generated_only[:200], flush=True)
        return {
            "verdict": "NO_HIRE",
            "confidence": "LOW",
            "overall_score": 0.0,
            "reason": "LLM output invalid"
        }
    
    return result

# -------------------------------
# Runner
# -------------------------------
def run(output_dir: str, jd_path: str):
    """Execute combined Stage 4+5 with live output."""
    total_start = time.time()

    output_dir = Path(output_dir)
    qa_path = output_dir / "qa_pairs.json"

    # Two output files
    relevance_output = output_dir / "relevance_scores.json"
    timeline_output = output_dir / "candidate_score_timeline.json"

    ensure_groq_available()

    print("Loading inputs...", flush=True)
    
    jd_text = load_jd(jd_path)
    qa_pairs = load_qa_pairs(qa_path)
    
    print(f"Job Description: {len(jd_text)} chars, {count_tokens(jd_text)} tokens", flush=True)
    print(f"Processing {len(qa_pairs)} QA pairs...", flush=True)
    
    # Clear output files
    relevance_output.write_text("")
    timeline_output.write_text("")
    
    timeline = []
    qa_history = []
    
    # Process each QA
    for i, qa in enumerate(qa_pairs, 1):
        qa_id = qa.get("question_id", f"Q{i}")
        question = qa.get("question_text", "")
        answer = qa.get("answer", {}).get("text", "")
        
        print(f"\n{'='*60}", flush=True)
        print(f"[{i}/{len(qa_pairs)}] {qa_id}", flush=True)
        print(f"Question: {question[:80]}...", flush=True)
        
        if not answer or answer.strip().lower() == "no answer":
            print("  Skipping: No answer", flush=True)
            
            # Write to relevance_scores.json
            rel_entry = {
                "qa_id": qa_id,
                "question": question,
                "answer": answer,
                "relevance_score": 0.0,
                "matched_keywords": [],
                "justification": "No answer provided"
            }
            with open(relevance_output, 'a') as f:
                f.write(json.dumps(rel_entry) + "\n")
                f.flush()
            
            # Write to timeline
            timeline_entry = {
                "checkpoint": qa_id,
                "question": question,
                "relevance_score": 0.0,
                "matched_keywords": [],
                "competency_scores": {
                    "technical_depth": 0.0,
                    "system_design": 0.0,
                    "production_experience": 0.0,
                    "communication_clarity": 0.0,
                    "problem_solving": 0.0
                },
                "incremental_verdict": "no_signal",
                "reason": "No answer provided"
            }
            timeline.append(timeline_entry)
            
            with open(timeline_output, 'a') as f:
                f.write(json.dumps({"checkpoint_entry": timeline_entry}) + "\n")
                f.flush()
            
            continue
        
        # COMBINED LLM CALL
        llm_result = score_and_assess(
            jd_text,
            question,
            answer,
            qa_history,
            checkpoint_num=i
        )
        
        # Extract results
        relevance_score = normalize_score(llm_result.get("relevance_score", 0.0))
        keywords = llm_result.get("matched_keywords", [])
        relevance_reason = llm_result.get("relevance_reason", "")

        competency_scores = {
            key: normalize_score(llm_result.get(key, 0.0)) for key in COMPETENCY_KEYS
        }

        incremental_verdict = normalize_incremental_verdict(
            llm_result.get("incremental_verdict", "")
        )
        assessment_reason = llm_result.get("assessment_reason", "")
        
        print(f"  Relevance: {relevance_score:.2f}", flush=True)
        print(f"  Keywords: {', '.join(keywords)}", flush=True)
        print(f"  Verdict: {incremental_verdict}", flush=True)
        print(f"  Scores: Tech={competency_scores['technical_depth']} "
              f"Design={competency_scores['system_design']} "
              f"Prod={competency_scores['production_experience']}", flush=True)
        
        # Write to relevance_scores.json (Stage 4 format)
        rel_entry = {
            "qa_id": qa_id,
            "question": question,
            "answer": answer,
            "relevance_score": round(relevance_score, 2),
            "matched_keywords": keywords,
            "justification": relevance_reason,
            "grammar_feedback": llm_result.get("grammar_feedback")
        }
        with open(relevance_output, 'a') as f:
            f.write(json.dumps(rel_entry) + "\n")
            f.flush()
        
        # Write to timeline (Stage 5 format)
        timeline_entry = {
            "checkpoint": qa_id,
            "question": question,
            "relevance_score": round(relevance_score, 2),
            "matched_keywords": keywords,
            "competency_scores": competency_scores,
            "incremental_verdict": incremental_verdict,
            "reason": assessment_reason
        }
        timeline.append(timeline_entry)
        
        with open(timeline_output, 'a') as f:
            f.write(json.dumps({"checkpoint_entry": timeline_entry}) + "\n")
            f.flush()
        
        # Update history
        qa_history.append({
            "question": question,
            "relevance_score": relevance_score,
            "incremental_verdict": incremental_verdict
        })
    
    # Get final verdict
    print(f"\n{'='*60}", flush=True)

    if timeline:
        print("Getting final hiring verdict...", flush=True)
        final_result = get_final_verdict(jd_text, timeline)
        final_verdict = {
            "verdict": normalize_final_verdict(final_result.get("verdict", "")),
            "confidence": normalize_confidence(final_result.get("confidence", "")),
            "overall_score": normalize_score(final_result.get("overall_score", 0.0)),
            "reason": final_result.get("reason", "")
        }
    else:
        # Nothing was scored. Asking the model anyway produces a confident hire
        # from an empty transcript, so the no-evidence verdict is decided here.
        print("No scored answers, recording a no-evidence verdict.", flush=True)
        final_verdict = {
            "verdict": "NO_HIRE",
            "confidence": "LOW",
            "overall_score": 0.0,
            "reason": "No answerable interview questions were detected, so there is no evidence to assess."
        }
    
    # Write final verdict
    with open(timeline_output, 'a') as f:
        f.write(json.dumps({"final_verdict": final_verdict}) + "\n")
        f.flush()
    
    total_elapsed = time.time() - total_start

    print(f"\n{'='*60}", flush=True)
    print(f"Combined Stage 4+5 complete!", flush=True)
    print(f"Outputs:", flush=True)
    print(f"  - {relevance_output}", flush=True)
    print(f"  - {timeline_output}", flush=True)
    print(f"Final Verdict: {final_verdict['verdict']} ({final_verdict['confidence']} confidence)", flush=True)
    print(f"Overall Score: {final_verdict['overall_score']}", flush=True)
    print(f"Total time: {total_elapsed/60:.2f} minutes", flush=True)
    if qa_pairs:
        print(f"Average per Q&A: {total_elapsed/len(qa_pairs):.2f}s", flush=True)
    else:
        print("Average per Q&A: n/a (no QA pairs)", flush=True)

# -------------------------------
# Entry Point
# -------------------------------
if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: python combined_scoring.py <output_dir> <jd_path>")
        print("Example: python combined_scoring.py output config/job_description.md")
        sys.exit(1)
    
    run(sys.argv[1], sys.argv[2])
