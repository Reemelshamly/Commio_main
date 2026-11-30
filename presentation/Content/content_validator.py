"""Validate model output against the supplied evidence and rubric."""

from __future__ import annotations

import re
import unicodedata

from content_rubric import CRITERIA, CRITERION_IDS


def validate_evaluation(raw: dict, transcript_segments: list[dict], context: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("Evaluator output must be an object.")

    segment_map = {s["id"]: s for s in transcript_segments}
    raw_criteria = raw.get("criteria")
    if not isinstance(raw_criteria, list):
        raise ValueError("Evaluator output is missing the criteria list.")

    limitations = _unique_strings(raw.get("limitations", []))
    pdf_pages = _slide_page_map(context.get("slides", []))
    expected_topics = []
    seen_topic_ids = set()
    raw_topics = raw.get("expected_topics", [])
    if not isinstance(raw_topics, list):
        raw_topics = []
        limitations.append(
            "The evaluator did not return the expected PDF topic list."
        )
    for item in raw_topics:
        if not isinstance(item, dict):
            limitations.append("A malformed expected PDF topic was omitted.")
            continue
        topic_id = str(item.get("topic_id") or "").strip()
        name = str(item.get("name") or "").strip()
        if not topic_id or not name or topic_id in seen_topic_ids:
            limitations.append(
                "An expected PDF topic with a missing or duplicate ID/name was omitted."
            )
            continue
        pdf_evidence = _clean_pdf_evidence(
            item.get("pdf_evidence"),
            pdf_pages,
        )
        if not pdf_evidence:
            limitations.append(
                f"Expected topic '{name}' was omitted because its PDF quote "
                "did not match the uploaded slides."
            )
            continue
        importance = str(item.get("importance") or "medium").strip().lower()
        if importance not in {"high", "medium", "low"}:
            importance = "medium"
            limitations.append(
                f"Expected topic '{name}' had an invalid importance and was "
                "treated as medium importance."
            )
        seen_topic_ids.add(topic_id)
        expected_topics.append({
            "topic_id": topic_id,
            "name": name,
            "importance": importance,
            "subtopics": _clean_string_list(item.get("subtopics")),
            "key_concepts": _clean_string_list(item.get("key_concepts")),
            "important_points": _clean_string_list(
                item.get("important_points")
            ),
            "pdf_evidence": pdf_evidence,
        })
    if pdf_pages and not expected_topics:
        limitations.append(
            "No expected topics could be validated from the extracted PDF text."
        )

    by_id = {}
    for item in raw_criteria:
        if not isinstance(item, dict):
            continue
        cid = item.get("criterion_id")
        if cid in CRITERION_IDS:
            if cid in by_id:
                raise ValueError(f"Duplicate criterion returned: {cid}")
            by_id[cid] = item

    missing = CRITERION_IDS - set(by_id)
    criterion_names = {criterion["id"]: criterion["name"] for criterion in CRITERIA}
    for cid in missing:
        by_id[cid] = {
            "assessable": False,
            "rationale": "The evaluator did not return this criterion.",
            "evidence": [],
        }

    objectives_present = bool(context.get("objectives"))
    validated_criteria = []
    criteria_without_evidence = []
    for definition in CRITERIA:
        cid = definition["id"]
        item = by_id[cid]
        assessable = bool(item.get("assessable", False))
        score = item.get("score_1_to_5")
        if assessable:
            if isinstance(score, bool) or not isinstance(score, (int, float)) or not 1 <= score <= 5:
                raise ValueError(f"Invalid 1–5 score for {cid}.")
            score = int(round(score))
        else:
            score = None

        # Objective alignment cannot be assessed without user-supplied objectives.
        if cid == "objective_alignment" and not objectives_present:
            assessable, score = False, None

        clean_evidence = _clean_transcript_evidence(
            item.get("evidence"),
            segment_map,
        )

        # A criterion with no usable evidence is not trusted as assessable.
        if assessable and not clean_evidence:
            assessable, score = False, None
            criteria_without_evidence.append(definition["name"])

        validated_criteria.append({
            "criterion_id": cid,
            "name": definition["name"],
            "assessable": assessable,
            "score_1_to_5": score,
            "rationale": str(item.get("rationale") or "").strip(),
            "evidence": clean_evidence,
            "improvement": str(item.get("improvement") or "").strip(),
            "weight": float(definition["weight"]),
        })

    raw_coverage = raw.get("topic_coverage", [])
    if not isinstance(raw_coverage, list):
        raw_coverage = []
        if expected_topics:
            limitations.append(
                "The evaluator did not return topic coverage classifications."
            )
    coverage_by_id = {}
    for item in raw_coverage:
        if not isinstance(item, dict):
            continue
        topic_id = str(item.get("topic_id") or "").strip()
        if topic_id in seen_topic_ids and topic_id not in coverage_by_id:
            coverage_by_id[topic_id] = item

    topic_coverage = []
    for topic in expected_topics:
        item = coverage_by_id.get(topic["topic_id"])
        status = (
            str(item.get("status") or "").strip().lower().replace(" ", "_")
            if item
            else ""
        )
        rationale = str(item.get("rationale") or "").strip() if item else ""
        transcript_evidence = _clean_transcript_evidence(
            item.get("evidence") if item else None,
            segment_map,
            require_exact=True,
        )
        if status not in {
            "fully_covered",
            "partially_covered",
            "not_covered",
        } or not transcript_evidence:
            status = "unassessed"
            if item is None:
                reason = "no classification was returned"
            elif not transcript_evidence:
                reason = "no exact transcript quote matched"
            else:
                reason = "the coverage label was invalid"
            limitations.append(
                f"Topic '{topic['name']}' was not classified because {reason}."
            )
        topic_coverage.append({
            **topic,
            "status": status,
            "rationale": rationale,
            "evidence": transcript_evidence,
        })

    assessed_topics = [
        item for item in topic_coverage
        if item["status"] in {
            "fully_covered",
            "partially_covered",
            "not_covered",
        }
    ]
    importance_weights = {"high": 3.0, "medium": 2.0, "low": 1.0}
    coverage_values = {
        "fully_covered": 1.0,
        "partially_covered": 0.5,
        "not_covered": 0.0,
    }
    total_topic_weight = sum(
        importance_weights[item["importance"]]
        for item in assessed_topics
    )
    topic_coverage_score = None
    if total_topic_weight:
        topic_coverage_score = round(
            100
            * sum(
                coverage_values[item["status"]]
                * importance_weights[item["importance"]]
                for item in assessed_topics
            )
            / total_topic_weight
        )
    topic_assessment_percent = (
        round(len(assessed_topics) / len(expected_topics) * 100)
        if expected_topics
        else 0
    )

    finding_diagnostics = {}

    def clean_findings(key: str, is_improvement: bool) -> list[dict]:
        output = []
        items = raw.get(key, [])
        diagnostics = {
            "returned": len(items) if isinstance(items, list) else int(bool(items)),
            "accepted": 0,
            "omitted_no_evidence": 0,
            "omitted_quote_mismatch": 0,
            "omitted_incomplete": 0,
            "omitted_invalid": 0,
        }
        if not isinstance(items, list):
            diagnostics["omitted_invalid"] = int(bool(items))
            finding_diagnostics[key] = diagnostics
            return output
        for item in items:
            if not isinstance(item, dict):
                diagnostics["omitted_invalid"] += 1
                continue
            evidence = _clean_finding_evidence(item, segment_map)
            if not evidence:
                raw_evidence = item.get("evidence")
                if isinstance(raw_evidence, list) and any(
                    isinstance(entry, dict)
                    and _coerce_segment_id(entry.get("segment_id")) in segment_map
                    for entry in raw_evidence
                ):
                    diagnostics["omitted_quote_mismatch"] += 1
                else:
                    diagnostics["omitted_no_evidence"] += 1
                continue
            finding = {
                "title": str(item.get("title") or "").strip()[:120],
                "description": str(item.get("description") or "").strip(),
                "evidence": evidence,
            }
            if is_improvement:
                finding["recommendation"] = str(item.get("recommendation") or "").strip()
            if finding["title"] and finding["description"]:
                output.append(finding)
                diagnostics["accepted"] += 1
            else:
                diagnostics["omitted_incomplete"] += 1
        finding_diagnostics[key] = diagnostics
        return output

    # Keep model-provided findings only if evidence IDs resolve to actual segments.
    strengths = clean_findings("strengths", False)
    improvements = clean_findings("areas_to_improve", True)

    raw_metadata = raw.get("_commio_metadata")
    evaluation_metadata = (
        raw_metadata if isinstance(raw_metadata, dict) else {}
    )
    for warning in _unique_strings(
        evaluation_metadata.get("response_warnings", [])
    ):
        limitations.append(f"Evaluator response format: {warning}")
    if missing:
        omitted_names = ", ".join(
            criterion_names[cid]
            for cid in sorted(missing)
        )
        limitations.append(
            "The evaluator omitted these criteria, which were marked not assessed: "
            f"{omitted_names}."
        )
    if criteria_without_evidence:
        limitations.append(
            "These criteria were marked not assessed because their evidence "
            "quotes did not match the transcript: "
            f"{', '.join(criteria_without_evidence)}."
        )
    for key, label in (
        ("strengths", "strength"),
        ("areas_to_improve", "area to improve"),
    ):
        diagnostics = finding_diagnostics[key]
        if diagnostics["omitted_no_evidence"]:
            limitations.append(
                f"{diagnostics['omitted_no_evidence']} {label} finding(s) were "
                "omitted because no evidence segment ID matched the transcript."
            )
        if diagnostics["omitted_quote_mismatch"]:
            limitations.append(
                f"{diagnostics['omitted_quote_mismatch']} {label} finding(s) "
                "were omitted because their exact transcript quotes did not "
                "match the cited segments."
            )
        if diagnostics["omitted_incomplete"]:
            limitations.append(
                f"{diagnostics['omitted_incomplete']} {label} finding(s) were "
                "omitted because a title or description was missing."
            )
        if diagnostics["omitted_invalid"]:
            limitations.append(
                f"{diagnostics['omitted_invalid']} malformed {label} "
                "finding(s) were omitted."
            )
        if diagnostics["returned"] == 0:
            limitations.append(f"The evaluator returned no {label} findings.")

    return {
        "criteria": validated_criteria,
        "expected_topics": expected_topics,
        "topic_coverage": topic_coverage,
        "topic_coverage_score": topic_coverage_score,
        "topic_coverage_assessment_percent": topic_assessment_percent,
        "strengths": strengths,
        "areas_to_improve": improvements,
        "finding_diagnostics": finding_diagnostics,
        "topic_coverage_summary": str(
            raw.get("topic_coverage_summary") or ""
        ).strip(),
        "quality_summary": str(raw.get("quality_summary") or "").strip(),
        "overall_summary": str(raw.get("overall_summary") or "").strip(),
        "limitations": limitations,
        "evaluation_metadata": evaluation_metadata,
    }


def _unique_strings(value):
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(str(x).strip() for x in value if str(x).strip()))


def _clean_string_list(value) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [
        item.strip()
        for item in value
        if isinstance(item, str) and item.strip()
    ]


def _slide_page_map(slides) -> dict[int, str]:
    if not isinstance(slides, list):
        return {}
    pages = {}
    for index, slide in enumerate(slides, start=1):
        if not isinstance(slide, str) or not slide.strip():
            continue
        match = re.match(
            r"^\s*PDF page\s+(\d+)\s*:\s*",
            slide,
            flags=re.IGNORECASE,
        )
        page_number = int(match.group(1)) if match else index
        page_text = slide[match.end():] if match else slide
        pages[page_number] = page_text
    return pages


def _clean_pdf_evidence(value, pdf_pages: dict[int, str]) -> list[dict]:
    if not isinstance(value, list):
        return []
    output = []
    for item in value:
        if not isinstance(item, dict):
            continue
        try:
            page_number = int(item.get("page"))
        except (TypeError, ValueError):
            continue
        quote = str(item.get("quote") or "").strip()
        page_text = pdf_pages.get(page_number, "")
        normalized_quote = _normalize_quote(quote)
        if (
            not normalized_quote
            or normalized_quote not in _normalize_quote(page_text)
        ):
            continue
        output.append({"page": page_number, "quote": quote})
    return output


def _clean_transcript_evidence(
    value,
    segment_map: dict,
    require_exact: bool = False,
) -> list[dict]:
    if not isinstance(value, list):
        return []
    output = []
    for item in value:
        if not isinstance(item, dict):
            continue
        segment_id = _coerce_segment_id(item.get("segment_id"))
        segment = segment_map.get(segment_id)
        if segment is None:
            continue
        quote = str(item.get("quote") or "").strip()
        normalized_quote = _normalize_quote(quote)
        if require_exact:
            quote_matches = bool(quote) and quote in segment["text"]
        else:
            quote_matches = (
                bool(normalized_quote)
                and normalized_quote in _normalize_quote(segment["text"])
            )
        if not quote_matches:
            continue
        output.append({
            "segment_id": segment_id,
            "quote": quote,
            "interpretation": str(item.get("interpretation") or "").strip(),
            "start": segment["start"],
            "end": segment["end"],
            "source": segment["source"],
        })
    return output


def _clean_finding_evidence(item: dict, segment_map: dict) -> list[dict]:
    raw_evidence = item.get("evidence")
    if isinstance(raw_evidence, list) and raw_evidence:
        return _clean_transcript_evidence(
            raw_evidence,
            segment_map,
            require_exact=True,
        )

    segment_ids = item.get("evidence_segment_ids", [])
    if isinstance(segment_ids, (str, int)) and not isinstance(segment_ids, bool):
        segment_ids = [segment_ids]
    if not isinstance(segment_ids, list):
        return []
    evidence = []
    for value in segment_ids:
        segment_id = _coerce_segment_id(value)
        segment = segment_map.get(segment_id)
        if segment is not None:
            evidence.append({
                "segment_id": segment_id,
                "quote": segment["text"],
                "text": segment["text"],
                "interpretation": "",
                "start": segment["start"],
                "end": segment["end"],
                "source": segment["source"],
            })
    return evidence


def _coerce_segment_id(value) -> str:
    if isinstance(value, bool):
        return ""
    if isinstance(value, int):
        return f"seg_{value:04d}" if value >= 0 else str(value)
    if not isinstance(value, str):
        return ""
    value = value.strip()
    match = re.fullmatch(r"(?:seg_?)?(\d+)", value, flags=re.IGNORECASE)
    return f"seg_{int(match.group(1)):04d}" if match else value


def _normalize_quote(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    normalized = "".join(
        " " if unicodedata.category(char).startswith("P") else char
        for char in normalized
    )
    return " ".join(normalized.split())
