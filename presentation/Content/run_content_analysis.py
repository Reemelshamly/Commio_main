"""CLI entry point for Commio Content & Structure analysis.

Examples:
  py -3.10 run_content_analysis.py --transcript transcript.json --context context.json
  py -3.10 run_content_analysis.py --transcript transcript.txt --context context.json --output report.json

Transcript JSON can be:
  {"segments":[{"start":0.0,"end":2.4,"text":"Welcome everyone."}]}
or:
  {"transcript":"Welcome everyone. Today I will..."}

Context JSON can include:
  {
    "topic":"Causes of air pollution",
    "objectives":["Explain major causes","Discuss possible solutions"],
    "audience":"University students",
    "presentation_type":"Educational lesson",
    "slides":["Slide 1: Introduction","Slide 2: Causes"],
    "speaker_notes":"Optional notes...",
    "script":"Optional intended script...",
    "reference_material":"Optional brief or required key points..."
  }
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from content_structure_analyzer import load_json, load_transcript, build_evidence
from content_evaluator import evaluate_content
from content_validator import validate_evaluation
from content_report import build_report


def main():
    parser = argparse.ArgumentParser(description="Analyze presentation Content & Structure.")
    parser.add_argument("--transcript", required=True, help="Path to transcript .txt or .json")
    parser.add_argument("--context", help="Optional context JSON containing topic/objectives/slides/notes/script")
    parser.add_argument("--output", default="content_structure_analysis.json", help="Output report JSON path")
    parser.add_argument(
        "--model",
        help="Optional Groq model name; otherwise GROQ_MODEL or the default is used",
    )
    args = parser.parse_args()

    transcript_path = Path(args.transcript)
    if not transcript_path.exists():
        parser.error(f"Transcript file not found: {transcript_path}")

    segments = load_transcript(transcript_path)
    context = load_json(args.context) if args.context else {}
    evidence = build_evidence(segments, context)

    raw_evaluation = evaluate_content(evidence, model_name=args.model)
    validated = validate_evaluation(raw_evaluation, segments, evidence["context"])
    report = build_report(evidence, validated)

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Report saved to: {output_path.resolve()}")
    print(
        "Presentation quality: "
        f"{report['score'] if report['score'] is not None else 'Not available'}"
    )
    topic_score = report.get("topic_coverage_score")
    print(
        "PDF topic coverage: "
        f"{topic_score if topic_score is not None else 'Not available'}"
    )


if __name__ == "__main__":
    main()
