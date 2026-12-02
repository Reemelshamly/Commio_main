from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PRESENTATION_DIR = PROJECT_ROOT / "presentation"
PRESENTATION_BODY_DIR = PRESENTATION_DIR / "Presentation"
PRESENTATION_CONTENT_DIR = PRESENTATION_DIR / "Content"
POSE_MODEL_PATH = PRESENTATION_BODY_DIR / "models" / "pose_landmarker_full.task"


def _load_project_env() -> None:
    env_path = PROJECT_ROOT / ".env"
    if not env_path.is_file():
        return
    try:
        contents = env_path.read_bytes()
        if contents.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = contents.decode("utf-16")
        else:
            text = contents.decode("utf-8-sig")
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value
    except Exception:
        return


_load_project_env()


class PresentationAnalysisError(Exception):
    def __init__(self, message: str, status_code: int = 500):
        super().__init__(message)
        self.status_code = status_code


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except Exception:
        return None


def _clean_mojibake(value: Any) -> Any:
    if isinstance(value, str):
        if not value:
            return value
        if any(marker in value for marker in ("â€˜", "â€™", "â€“", "â€”", "â€‘", "â€œ", "â€", "â€¦", "â€¢", "Â")):
            try:
                return value.encode("cp1252").decode("utf-8")
            except Exception:
                pass
            replacements = {
                "â€˜": "‘",
                "â€™": "’",
                "â€œ": "“",
                "â€": "”",
                "â€“": "–",
                "â€”": "—",
                "â€‘": "‑",
                "â€¦": "…",
                "â€¢": "•",
                "Â ": " ",
                "Â": "",
            }
            for bad, good in replacements.items():
                value = value.replace(bad, good)
        return value
    if isinstance(value, dict):
        return {k: _clean_mojibake(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean_mojibake(x) for x in value]
    return value


def _build_activity_timeline(result: dict[str, Any]) -> list[dict[str, Any]]:
    timeline: list[dict[str, Any]] = []
    for kind, items in (
        ("strength", result.get("strengths") or []),
        ("improvement", result.get("areas_to_improve") or []),
    ):
        for item in items:
            if not isinstance(item, dict):
                continue
            start = _as_float(item.get("start_time_s"))
            end = _as_float(item.get("end_time_s"))
            text = item.get("text") if isinstance(item.get("text"), str) else ""
            timestamp = item.get("timestamp") if isinstance(item.get("timestamp"), str) else ""
            if start is None or end is None or not text:
                continue
            timeline.append(
                {
                    "start_time_s": start,
                    "end_time_s": end,
                    "timestamp": timestamp,
                    "kind": kind,
                    "text": text,
                }
            )
    timeline.sort(key=lambda x: (x["start_time_s"], 0 if x["kind"] == "strength" else 1))
    return timeline


def _build_category_evidence(
    feedback: dict[str, Any],
    category_key: str,
    analyzer_outputs: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    evidence: list[dict[str, Any]] = []

    def collect(value: Any, default_text: str = "", inherited_priority: str | None = None) -> None:
        if not isinstance(value, dict):
            return

        raw_priority = value.get("priority")
        priority = (
            raw_priority
            if isinstance(raw_priority, str)
            and raw_priority in {"critical", "high", "medium", "low", "important"}
            else None
        )
        severity = value.get("severity")
        if priority is None and isinstance(severity, str):
            priority = (
                "critical" if severity == "critical"
                else "high" if severity == "high"
                else "medium" if severity in {"medium", "attention", "coaching"}
                else "low" if severity == "low"
                else inherited_priority
            )
        elif priority is None:
            priority = inherited_priority
        description = value.get("description")
        child_default_text = (
            description.strip()
            if isinstance(description, str) and description.strip()
            else default_text
        )

        start = _as_float(value.get("start_time_s"))
        end = _as_float(value.get("end_time_s"))
        if start is not None and end is not None and end >= start:
            text = value.get("description")
            text = text.strip() if isinstance(text, str) else ""
            if not text:
                event_type = value.get("type")
                if isinstance(event_type, str) and event_type.strip():
                    text = f"{event_type.replace('_', ' ').strip().capitalize()} detected."
            text = text or default_text
            if text:
                item = {
                    "start_time_s": start,
                    "end_time_s": end,
                    "start_timestamp": value.get("start_timestamp") if isinstance(value.get("start_timestamp"), str) else "",
                    "end_timestamp": value.get("end_timestamp") if isinstance(value.get("end_timestamp"), str) else "",
                    "text": text,
                }
                if priority:
                    item["priority"] = priority
                evidence.append(item)

        for field in (
            "findings",
            "priority_issues",
            "periods_detail",
            "periods",
            "events",
            "sample_periods",
            "movement_events",
            "posture_events",
            "head_tilt_events",
            "head_down_tilt_events",
            "gesture_events",
            "large_gesture_events",
            "extreme_gesture_events",
            "stationary_periods",
            "repetitive_movement_periods",
        ):
            children = value.get(field)
            if isinstance(children, list):
                for child in children:
                    collect(child, child_default_text, priority)

        for field in ("longest_period", "metrics", "evidence", "timing"):
            child = value.get(field)
            if isinstance(child, dict):
                collect(child, child_default_text, priority)

    summary = feedback.get("summary") if isinstance(feedback.get("summary"), dict) else {}
    summary_section = summary.get(category_key) if isinstance(summary.get(category_key), dict) else {}
    findings = summary_section.get("findings")
    if isinstance(findings, list):
        for finding in findings:
            if isinstance(finding, dict):
                description = finding.get("description")
                collect(finding, description.strip() if isinstance(description, str) else "")

    section = feedback.get(category_key)
    if isinstance(section, dict):
        collect(section)

    priority_issues = feedback.get("priority_issues")
    if isinstance(priority_issues, list):
        for issue in priority_issues:
            if not isinstance(issue, dict) or issue.get("analyzer") != category_key:
                continue
            description = issue.get("description")
            collect(issue, description.strip() if isinstance(description, str) else "")

    analyzer_output = (analyzer_outputs or {}).get(category_key)
    if isinstance(analyzer_output, dict):
        collect(analyzer_output)

    unique_evidence: dict[tuple[float, float, str], dict[str, Any]] = {}
    priority_rank = {"critical": 0, "high": 1, "important": 1, "medium": 2, "low": 3}
    for item in evidence:
        identity = (
            round(item["start_time_s"], 3),
            round(item["end_time_s"], 3),
            item["text"].casefold(),
        )
        existing = unique_evidence.get(identity)
        item_rank = priority_rank.get(item.get("priority"), 4)
        existing_rank = priority_rank.get(existing.get("priority"), 4) if existing else 4
        if existing is None or item_rank < existing_rank:
            unique_evidence[identity] = item
    return sorted(unique_evidence.values(), key=lambda item: (item["start_time_s"], item["end_time_s"]))


def _build_body_categories(
    feedback: dict[str, Any],
    analyzer_outputs: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    mapping = {
        "posture": "Posture",
        "gestures": "Gestures",
        "body_movement": "Body Movement",
        "head_movement": "Head Movement",
    }
    categories: dict[str, dict[str, Any]] = {}
    summary = feedback.get("summary") if isinstance(feedback.get("summary"), dict) else {}

    for key, name in mapping.items():
        section = feedback.get(key) if isinstance(feedback.get(key), dict) else {}
        observations = section.get("observations") if isinstance(section.get("observations"), list) else []
        limitations = section.get("limitations") if isinstance(section.get("limitations"), list) else []
        metrics: dict[str, Any] = {}
        summary_section = summary.get(key) if isinstance(summary.get(key), dict) else {}
        for k, v in summary_section.items():
            if isinstance(v, (str, int, float, bool)):
                metrics[k] = v
        findings = summary_section.get("findings")
        if isinstance(findings, list) and findings:
            metrics.setdefault("findings", findings)
        categories[key] = {
            "name": name,
            "observations": observations,
            "evidence": _build_category_evidence(feedback, key, analyzer_outputs),
            "metrics": metrics,
            "limitations": [str(x) for x in limitations],
        }
    return categories


def _derive_body_score(feedback: dict[str, Any], final_result: dict[str, Any]) -> tuple[int | None, str | None]:
    areas = final_result.get("areas_to_improve") if isinstance(final_result.get("areas_to_improve"), list) else []
    strengths = final_result.get("strengths") if isinstance(final_result.get("strengths"), list) else []
    summary = feedback.get("summary") if isinstance(feedback.get("summary"), dict) else {}
    if summary.get("all_modules_sufficient_data") is False:
        return None, "There was not enough reliable visual information to calculate an overall score."
    penalty = sum(12 if isinstance(a, dict) else 8 for a in areas)
    bonus = sum(4 if isinstance(s, dict) else 3 for s in strengths)
    score = max(0, min(100, 78 - penalty + bonus))
    if not areas and not strengths:
        score = 75
    return score, "Estimated from detected visual evidence; not a measure of intent."


def _run_body_language(video_path: Path) -> dict[str, Any]:
    if not PRESENTATION_BODY_DIR.exists():
        raise PresentationAnalysisError("Presentation body-language pipeline is not available.", 503)
    if not POSE_MODEL_PATH.is_file():
        raise PresentationAnalysisError(
            f"Pose model not found at {POSE_MODEL_PATH}.",
            503,
        )

    wrapper = r'''
import json, sys
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
video = Path(sys.argv[1])
from pipeline import analyze_presentation
result = analyze_presentation(str(video), use_llm_coaching=False)
analyzer_outputs = {}
for category, filename, fields in (
    ("posture", "posture_analysis.json", ("posture_events",)),
    ("gestures", "gesture_analysis.json", (
        "movement_events",
        "gesture_events",
        "large_gesture_events",
        "extreme_gesture_events",
        "stationary_periods",
        "repetitive_movement_periods",
    )),
    ("body_movement", "body_movement_analysis.json", ("movement_events",)),
    ("head_movement", "head_movement_analysis.json", (
        "movement_events",
        "head_tilt_events",
        "head_down_tilt_events",
    )),
):
    analyzer_path = Path("Vids") / filename
    if analyzer_path.is_file():
        analysis = json.loads(analyzer_path.read_text(encoding="utf-8"))
        analyzer_outputs[category] = {
            field: analysis[field]
            for field in fields
            if isinstance(analysis.get(field), list)
        }
result["analyzer_outputs"] = analyzer_outputs
print("__COMMIO_RESULT__" + json.dumps(result, ensure_ascii=False))
'''
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    parts = [str(PRESENTATION_BODY_DIR)]
    if existing_pp:
        parts.append(existing_pp)
    env["PYTHONPATH"] = os.pathsep.join(parts)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    proc = subprocess.run(
        [sys.executable, "-c", wrapper, str(video_path)],
        cwd=str(PRESENTATION_BODY_DIR),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60 * 30,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "Body language analysis failed.").strip()
        detail = detail[-2000:] if len(detail) > 2000 else detail
        raise PresentationAnalysisError(detail or "Body language analysis failed.", 500)

    stdout = proc.stdout or ""
    marker = "__COMMIO_RESULT__"
    if marker not in stdout:
        raise PresentationAnalysisError("Body language pipeline did not return a result.", 500)
    try:
        final_result = json.loads(stdout.split(marker, 1)[1].strip())
    except Exception as exc:
        raise PresentationAnalysisError("Could not parse body language analysis result.", 500) from exc

    feedback_path = PRESENTATION_BODY_DIR / "Vids" / "body_language_feedback.json"
    feedback: dict[str, Any] = {}
    if feedback_path.exists():
        try:
            feedback = json.loads(feedback_path.read_text(encoding="utf-8"))
        except Exception:
            feedback = {}

    overall = feedback.get("overall") if isinstance(feedback.get("overall"), dict) else {}
    body_language = {
        "analysis_observation": overall.get("overall_observation") or final_result.get("summary"),
        "categories": _build_body_categories(
            feedback,
            final_result.get("analyzer_outputs")
            if isinstance(final_result.get("analyzer_outputs"), dict)
            else None,
        ),
        "priority_issues": feedback.get("priority_issues") if isinstance(feedback.get("priority_issues"), list) else [],
        "not_assessed": [x for x in (feedback.get("not_assessed") or []) if isinstance(x, dict) and isinstance(x.get("name"), str) and isinstance(x.get("reason"), str)],
        "limitations": [str(x) for x in (overall.get("limitations") or []) if x is not None],
    }

    score, score_note = _derive_body_score(feedback, final_result)
    strengths = final_result.get("strengths") if isinstance(final_result.get("strengths"), list) else overall.get("strengths") or []
    areas = final_result.get("areas_to_improve") if isinstance(final_result.get("areas_to_improve"), list) else overall.get("areas_to_improve") or []
    recommendations = final_result.get("recommendations") if isinstance(final_result.get("recommendations"), list) else overall.get("recommendations") or []

    return _clean_mojibake({
        "analysis_type": "body_language",
        "summary": final_result.get("summary") or overall.get("overall_observation") or "Body language analysis completed.",
        "score": score,
        "score_note": score_note,
        "strengths": strengths,
        "areas_to_improve": areas,
        "recommendations": recommendations,
        "body_language": body_language,
        "activity_timeline": _build_activity_timeline(final_result),
    })


def _run_content_slides(
    video_path: Path,
    slides_pdf_path: Path,
    *,
    presentation_type: str | None,
    topic: str | None,
    audience: str | None,
    objectives: str | None,
    reference_material: str | None,
) -> dict[str, Any]:
    if not PRESENTATION_CONTENT_DIR.exists():
        raise PresentationAnalysisError("Presentation content analysis is not available.", 503)

    groq_api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not groq_api_key:
        raise PresentationAnalysisError(
            "Content analysis requires GROQ_API_KEY to be configured on the backend.",
            503,
        )

    context = {
        "presentation_type": presentation_type or "General speech",
        "topic": topic or None,
        "audience": audience or None,
        "objectives": [line.strip() for line in (objectives or "").splitlines() if line.strip()],
        "reference_material": reference_material or None,
    }
    payload = {
        "video_path": str(video_path),
        "slides_pdf_path": str(slides_pdf_path),
        "context": context,
        "groq_api_key": groq_api_key,
        "gemini_api_key": os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY"),
        "groq_transcription_model": os.getenv("GROQ_TRANSCRIPTION_MODEL"),
        "gemini_model": os.getenv("GEMINI_MODEL"),
    }

    wrapper = r'''
import json, sys
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
payload = json.loads(sys.argv[1])
video_path = Path(payload["video_path"])
slides_pdf_path = Path(payload["slides_pdf_path"])
ctx = dict(payload.get("context") or {})
from media_ingestion import extract_pdf_slides, transcribe_video
from content_structure_analyzer import build_evidence
from content_evaluator import evaluate_content
from content_validator import validate_evaluation
from content_report import build_report

slides = extract_pdf_slides(slides_pdf_path.read_bytes())
ctx["slides"] = slides
kwargs = {"groq_api_key": payload["groq_api_key"]}
if payload.get("gemini_api_key"):
    kwargs["gemini_api_key"] = payload["gemini_api_key"]
if payload.get("groq_transcription_model"):
    kwargs["groq_model_name"] = payload["groq_transcription_model"]
if payload.get("gemini_model"):
    kwargs["gemini_model_name"] = payload["gemini_model"]
segments = transcribe_video(video_path.read_bytes(), video_path.name, **kwargs)
evidence = build_evidence(segments, ctx)
raw = evaluate_content(evidence)
validated = validate_evaluation(raw, segments, evidence["context"])
report = build_report(evidence, validated)
print("__COMMIO_RESULT__" + json.dumps(report, ensure_ascii=False))
'''
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    parts = [str(PRESENTATION_CONTENT_DIR)]
    if existing_pp:
        parts.append(existing_pp)
    env["PYTHONPATH"] = os.pathsep.join(parts)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    proc = subprocess.run(
        [sys.executable, "-c", wrapper, json.dumps(payload)],
        cwd=str(PRESENTATION_CONTENT_DIR),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60 * 30,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "Content analysis failed.").strip()
        lower = detail.lower()
        if "no module named 'groq'" in lower:
            raise PresentationAnalysisError(
                "Content analysis dependency 'groq' is not installed in the backend Python environment. "
                "From commio/backend run: uv sync (or pip install -r ../presentation/Content/requirements.txt), then restart the backend.",
                503,
            )
        if "pypdf" in lower and "no module named" in lower:
            raise PresentationAnalysisError(
                "Content analysis dependency 'pypdf' is missing in the backend Python environment. "
                "From commio/backend run: uv sync, then restart the backend.",
                503,
            )
        detail = detail[-2500:] if len(detail) > 2500 else detail
        raise PresentationAnalysisError(detail or "Content analysis failed.", 500)

    stdout = proc.stdout or ""
    marker = "__COMMIO_RESULT__"
    if marker not in stdout:
        raise PresentationAnalysisError("Content analysis did not return a result.", 500)
    try:
        report = json.loads(stdout.split(marker, 1)[1].strip())
    except Exception as exc:
        raise PresentationAnalysisError("Could not parse content analysis result.", 500) from exc

    strengths = report.get("strengths") if isinstance(report.get("strengths"), list) else []
    areas = report.get("areas_to_improve") if isinstance(report.get("areas_to_improve"), list) else []
    recommendations = []
    for item in areas:
        if isinstance(item, dict):
            rec = item.get("recommendation")
            if isinstance(rec, str) and rec.strip():
                recommendations.append(rec.strip())

    content_slides = {
        "summary": report.get("summary") or report.get("quality_summary") or "",
        "quality_summary": report.get("quality_summary") or report.get("summary") or "",
        "topic_coverage_score": report.get("topic_coverage_score"),
        "topic_coverage_summary": report.get("topic_coverage_summary"),
        "score": report.get("score"),
        "criteria_coverage_percent": report.get("criteria_coverage_percent", 0),
        "topic_coverage": report.get("topic_coverage") if isinstance(report.get("topic_coverage"), list) else [],
        "criteria": report.get("criteria") if isinstance(report.get("criteria"), list) else [],
        "transcript_segments": report.get("transcript_segments") if isinstance(report.get("transcript_segments"), list) else [],
        "limitations": report.get("limitations") if isinstance(report.get("limitations"), list) else [],
    }

    return _clean_mojibake({
        "analysis_type": "content_slides",
        "summary": report.get("quality_summary") or report.get("summary") or "Content analysis completed.",
        "score": report.get("score"),
        "score_status": report.get("score_status"),
        "strengths": strengths,
        "areas_to_improve": areas,
        "recommendations": recommendations,
        "content_slides": content_slides,
    })


async def analyze_presentation_request(
    *,
    analysis_type: str,
    video_filename: str,
    video_bytes: bytes,
    slides_filename: str | None,
    slides_bytes: bytes | None,
    presentation_type: str | None,
    topic: str | None,
    audience: str | None,
    objectives: str | None,
    reference_material: str | None,
) -> dict[str, Any]:
    if analysis_type not in {"body_language", "content_slides", "both"}:
        raise PresentationAnalysisError("Invalid analysis type.", 400)
    if not video_bytes:
        raise PresentationAnalysisError("A presentation video is required.", 400)
    if analysis_type in {"content_slides", "both"} and not slides_bytes:
        raise PresentationAnalysisError("A slides PDF is required for Content & Slides analysis.", 400)

    suffix = Path(video_filename or "presentation.mp4").suffix or ".mp4"
    with tempfile.TemporaryDirectory(prefix="commio-presentation-") as tmp:
        tmp_dir = Path(tmp)
        video_path = tmp_dir / f"video{suffix}"
        video_path.write_bytes(video_bytes)

        if analysis_type == "body_language":
            return _run_body_language(video_path)

        slides_path = tmp_dir / "slides.pdf"
        slides_path.write_bytes(slides_bytes or b"")
        if analysis_type == "content_slides":
            return _run_content_slides(
                video_path,
                slides_path,
                presentation_type=presentation_type,
                topic=topic,
                audience=audience,
                objectives=objectives,
                reference_material=reference_material,
            )

        body_report = _run_body_language(video_path)
        content_report = _run_content_slides(
            video_path,
            slides_path,
            presentation_type=presentation_type,
            topic=topic,
            audience=audience,
            objectives=objectives,
            reference_material=reference_material,
        )

        scores = [
            score
            for score in (body_report.get("score"), content_report.get("score"))
            if isinstance(score, (int, float))
        ]
        combined_score = round(sum(scores) / len(scores)) if scores else None
        return _clean_mojibake({
            "analysis_type": "both",
            "summary": "Combined body-language and content analysis completed.",
            "score": combined_score,
            "score_status": content_report.get("score_status"),
            "strengths": list(body_report.get("strengths") or []) + list(content_report.get("strengths") or []),
            "areas_to_improve": list(body_report.get("areas_to_improve") or []) + list(content_report.get("areas_to_improve") or []),
            "recommendations": list(body_report.get("recommendations") or []) + list(content_report.get("recommendations") or []),
            "body_language": body_report.get("body_language"),
            "content_slides": content_report.get("content_slides"),
            "activity_timeline": body_report.get("activity_timeline") or [],
        })
