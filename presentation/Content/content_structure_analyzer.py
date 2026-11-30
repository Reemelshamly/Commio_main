"""Input normalization and deterministic transcript evidence extraction.

Accepted transcript formats:
1. Plain .txt file (timestamps unavailable).
2. JSON: {"segments": [{"start": 0.0, "end": 3.2, "text": "..."}]}
3. JSON: {"transcript": "..."}.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from collections import Counter
from typing import Any


def load_json(path: str | Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        value = json.load(f)
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return value


def normalize_transcript(data: Any) -> list[dict]:
    """Return ordered segments with stable IDs and optional timestamps."""
    if isinstance(data, str):
        raw_segments = [{"text": data}]
    elif isinstance(data, dict):
        if isinstance(data.get("segments"), list):
            raw_segments = data["segments"]
        elif isinstance(data.get("transcript"), str):
            raw_segments = [{"text": data["transcript"]}]
        elif isinstance(data.get("text"), str):
            raw_segments = [{"text": data["text"]}]
        else:
            raise ValueError(
                "Transcript JSON must contain 'segments', 'transcript', or 'text'."
            )
    elif isinstance(data, list):
        raw_segments = data
    else:
        raise ValueError("Unsupported transcript input.")

    result = []
    for index, item in enumerate(raw_segments):
        if isinstance(item, str):
            item = {"text": item}
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or item.get("transcript") or "").strip()
        if not text:
            continue
        start = _optional_float(item.get("start", item.get("start_time")))
        end = _optional_float(item.get("end", item.get("end_time")))
        if start is not None and start < 0:
            start = None
        if end is not None and (end < 0 or (start is not None and end < start)):
            end = None
        result.append({
            "id": f"seg_{len(result) + 1:04d}",
            "start": start,
            "end": end,
            "text": text,
            "source": str(item.get("source") or "transcript"),
        })
    if not result:
        raise ValueError("No non-empty transcript text was found.")
    return result


def _optional_float(value):
    try:
        if value is None or value == "":
            return None
        if isinstance(value, str) and ":" in value:
            parts = value.strip().split(":")
            if len(parts) not in (2, 3) or any(not part for part in parts):
                return None
            values = [float(part) for part in parts]
            if any(part < 0 for part in values):
                return None
            if values[-1] >= 60 or (len(values) == 3 and values[1] >= 60):
                return None
            number = 0.0
            for part in values:
                number = number * 60 + part
        else:
            number = float(value)
        return number if number == number and abs(number) != float("inf") else None
    except (TypeError, ValueError):
        return None


def load_transcript(path: str | Path) -> list[dict]:
    path = Path(path)
    if path.suffix.lower() == ".json":
        return normalize_transcript(load_json(path))
    return normalize_transcript(path.read_text(encoding="utf-8"))


def _words(text: str) -> list[str]:
    return re.findall(r"\b[\w'-]+\b", text.lower(), flags=re.UNICODE)


def build_evidence(transcript_segments: list[dict], context: dict | None = None) -> dict:
    """Build deterministic facts. These facts are not themselves quality judgments."""
    context = context or {}
    full_text = " ".join(s["text"] for s in transcript_segments)
    words = _words(full_text)
    known_times = [
        (s["start"], s["end"]) for s in transcript_segments
        if s["start"] is not None and s["end"] is not None and s["end"] >= s["start"]
    ]
    timed_duration = sum(end - start for start, end in known_times)
    start_values = [s["start"] for s in transcript_segments if s["start"] is not None]
    end_values = [s["end"] for s in transcript_segments if s["end"] is not None]
    duration = max(end_values) - min(start_values) if start_values and end_values else None

    # Repeated 3-word phrases are only clues for evaluator review, not proof of bad repetition.
    tokens = _words(full_text)
    trigrams = Counter(
        " ".join(tokens[i:i + 3]) for i in range(max(0, len(tokens) - 2))
    )
    repeated_phrases = [
        {"phrase": phrase, "count": count}
        for phrase, count in trigrams.most_common(12)
        if count > 1 and len(phrase) > 8
    ]

    return {
        "transcript_segments": transcript_segments,
        "context": {
            "topic": _clean_optional(context.get("topic")),
            "objectives": _clean_list(context.get("objectives")),
            "audience": _clean_optional(context.get("audience")),
            "presentation_type": (
                _clean_optional(context.get("presentation_type"))
                or "General speech"
            ),
            "slides": _clean_list(context.get("slides")),
            "speaker_notes": _clean_optional(context.get("speaker_notes")),
            "script": _clean_optional(context.get("script")),
            "reference_material": _clean_optional(context.get("reference_material")),
        },
        "deterministic_metrics": {
            "word_count": len(words),
            "segment_count": len(transcript_segments),
            "timestamped_segment_count": len(known_times),
            "estimated_timed_speech_seconds": round(timed_duration, 2) if known_times else None,
            "timestamp_span_seconds": round(duration, 2) if duration is not None and duration >= 0 else None,
            "repeated_three_word_phrases": repeated_phrases,
            "limitations": [
                "Repeated phrases can be intentional; they are prompts for review, not automatic penalties.",
                "Transcript timestamps may describe segment spans rather than exact word-level speech.",
                "No factual accuracy verification is performed by this category.",
            ],
        },
    }


def _clean_optional(value):
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def _clean_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    return []
