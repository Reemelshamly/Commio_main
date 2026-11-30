"""Create a concise, user-facing PDF summary of a content analysis."""

from __future__ import annotations

from datetime import datetime, timezone
from html import escape
from io import BytesIO
from pathlib import Path
from typing import Any

import reportlab
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


_FONT_DIRECTORY = Path(reportlab.__file__).parent / "fonts"
_FONT_REGULAR = "CommioVera"
_FONT_BOLD = "CommioVera-Bold"
pdfmetrics.registerFont(TTFont(_FONT_REGULAR, str(_FONT_DIRECTORY / "Vera.ttf")))
pdfmetrics.registerFont(TTFont(_FONT_BOLD, str(_FONT_DIRECTORY / "VeraBd.ttf")))


def build_pdf_report(
    report: dict[str, Any],
    video_name: str | None = None,
    slides_name: str | None = None,
) -> bytes:
    """Return a readable PDF summary containing score, coverage, and findings."""
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title="Commio Content and Structure Analysis",
        author="Commio",
    )
    styles = _make_styles()
    story = [
        Paragraph("Content &amp; Structure Analysis", styles["title"]),
        Paragraph(
            f"Generated {_format_date(report.get('generated_at'))}",
            styles["subtle"],
        ),
        Spacer(1, 5 * mm),
    ]

    score = report.get("score")
    score_text = f"{score:.0f}/100" if isinstance(score, (int, float)) else "Not available"
    topic_score = report.get("topic_coverage_score")
    topic_score_text = (
        f"{topic_score:.0f}/100 "
        f"({report.get('topics_assessed', 0)} of "
        f"{report.get('total_topics', 0)} classified)"
        if isinstance(topic_score, (int, float))
        else "Not available"
    )
    coverage = report.get("criteria_coverage_percent", 0)
    assessable = report.get("assessable_criteria", 0)
    total = report.get("total_criteria", 0)
    metric_rows = [
        [_paragraph("Presentation quality", styles["metric_label"]),
         _paragraph(score_text, styles["metric_value"])],
        [_paragraph("PDF topic coverage", styles["metric_label"]),
         _paragraph(topic_score_text, styles["metric_value"])],
        [_paragraph("Quality criteria assessed", styles["metric_label"]),
         _paragraph(
             f"{coverage}% ({assessable} of {total})",
             styles["metric_value"],
         )],
    ]
    metrics = Table(metric_rows, colWidths=[62 * mm, 112 * mm])
    metrics.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EAF6F2")),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#B7DCD1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#B7DCD1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.extend([
        metrics,
        Spacer(1, 3 * mm),
        _paragraph(
            "Presentation quality and PDF topic coverage are scored separately. "
            "Quality coverage shows how many quality criteria had enough evidence. "
            "PDF topic coverage is weighted by each topic's importance. "
            "AI-generated judgments can vary between runs and are not verified facts.",
            styles["note"],
        ),
        Spacer(1, 5 * mm),
        _paragraph("Presentation", styles["section"]),
    ])

    sources = [
        ["Video", video_name or "Uploaded presentation video"],
        ["Slides", slides_name or "Uploaded slides PDF"],
    ]
    presentation_type = report.get("context_used", {}).get("presentation_type")
    if presentation_type:
        sources.append(["Presentation type", presentation_type])
    transcription = report.get("transcription_metadata", {})
    evaluation = report.get("evaluation_metadata", {})
    if transcription:
        sources.append([
            "Transcription model",
            f"{transcription.get('provider', 'Unknown')} "
            f"({transcription.get('model', 'Unknown')}, "
            f"temperature {transcription.get('temperature', 'unknown')})",
        ])
    if evaluation:
        evaluation_settings = []
        if "temperature" in evaluation:
            evaluation_settings.append(
                f"temperature {evaluation['temperature']}"
            )
        if "seed" in evaluation:
            evaluation_settings.append(f"seed {evaluation['seed']}")
        settings_text = f"; {', '.join(evaluation_settings)}" if evaluation_settings else ""
        sources.append([
            "Evaluation model",
            f"{evaluation.get('provider', 'Unknown')} "
            f"({evaluation.get('model', 'Unknown')}{settings_text})",
        ])
    source_table = Table(
        [
            [
                _paragraph(label, styles["label"]),
                _paragraph(value, styles["body"]),
            ]
            for label, value in sources
        ],
        colWidths=[28 * mm, 138 * mm],
    )
    source_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.extend([
        source_table,
        Spacer(1, 4 * mm),
        _paragraph("Presentation quality summary", styles["section"]),
        _paragraph(
            report.get("quality_summary")
            or report.get("summary")
            or "No presentation quality summary was provided.",
            styles["body"],
        ),
        Spacer(1, 4 * mm),
    ])
    topic_summary = report.get("topic_coverage_summary")
    if topic_summary:
        story.extend([
            _paragraph("PDF topic coverage summary", styles["section"]),
            _paragraph(topic_summary, styles["body"]),
            Spacer(1, 3 * mm),
        ])

    _append_findings(
        story,
        "Strengths",
        report.get("strengths", []),
        styles,
        empty_message="No strengths with sufficient transcript evidence were identified.",
    )
    _append_findings(
        story,
        "Areas to improve",
        report.get("areas_to_improve", []),
        styles,
        empty_message="No improvement areas with sufficient transcript evidence were identified.",
        include_recommendation=True,
    )
    _append_topic_coverage(
        story,
        report.get("topic_coverage", []),
        styles,
    )

    story.extend([
        _paragraph("Presentation quality criteria", styles["section"]),
        _paragraph(
            "Each criterion is scored from 1 to 5. Criteria marked not assessed "
            "are excluded from the overall score.",
            styles["note"],
        ),
        Spacer(1, 2 * mm),
    ])
    criteria = report.get("criteria", [])
    if criteria:
        for criterion in criteria:
            name = criterion.get("name") or criterion.get("criterion_id") or "Criterion"
            score = criterion.get("score_1_to_5")
            score_label = f"{score}/5" if score is not None else "Not assessed"
            block = [
                _paragraph(f"{name} - {score_label}", styles["criterion_title"]),
            ]
            rationale = criterion.get("rationale")
            if rationale:
                block.append(_paragraph(rationale, styles["body"]))
            evidence = criterion.get("evidence", [])
            if isinstance(evidence, list) and evidence:
                first_evidence = evidence[0]
                quote = first_evidence.get("quote")
                if quote:
                    block.append(_labelled_paragraph(
                        "Transcript evidence "
                        f"({_format_timestamp(first_evidence.get('start'), first_evidence.get('end'))}):",
                        _short_excerpt(quote),
                        styles["note"],
                    ))
            improvement = criterion.get("improvement")
            if improvement:
                block.append(_labelled_paragraph(
                    "Suggested improvement:",
                    improvement,
                    styles["body"],
                ))
            block.append(Spacer(1, 2 * mm))
            story.append(KeepTogether(block))
    else:
        story.append(_paragraph("No criterion-level results were available.", styles["body"]))

    limitations = report.get("limitations", [])
    if limitations:
        story.extend([
            _paragraph("How to interpret this report", styles["section"]),
        ])
        for limitation in limitations:
            story.append(_paragraph(f"• {limitation}", styles["body"]))

    document.build(
        story,
        onFirstPage=_draw_footer,
        onLaterPages=_draw_footer,
    )
    return buffer.getvalue()


def _make_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "CommioTitle",
            parent=base["Title"],
            fontName=_FONT_BOLD,
            fontSize=20,
            leading=25,
            textColor=colors.HexColor("#173F42"),
            alignment=TA_CENTER,
            spaceAfter=2,
        ),
        "subtle": ParagraphStyle(
            "CommioSubtle",
            parent=base["Normal"],
            fontName=_FONT_REGULAR,
            fontSize=8.5,
            leading=12,
            textColor=colors.HexColor("#526F73"),
            alignment=TA_CENTER,
        ),
        "section": ParagraphStyle(
            "CommioSection",
            parent=base["Heading2"],
            fontName=_FONT_BOLD,
            fontSize=13,
            leading=17,
            textColor=colors.HexColor("#087E6E"),
            spaceBefore=4 * mm,
            spaceAfter=2 * mm,
            keepWithNext=True,
        ),
        "body": ParagraphStyle(
            "CommioBody",
            parent=base["BodyText"],
            fontName=_FONT_REGULAR,
            fontSize=9.5,
            leading=14,
            textColor=colors.HexColor("#263D40"),
            spaceAfter=2 * mm,
        ),
        "note": ParagraphStyle(
            "CommioNote",
            parent=base["BodyText"],
            fontName=_FONT_REGULAR,
            fontSize=8,
            leading=11,
            textColor=colors.HexColor("#526F73"),
            spaceAfter=2 * mm,
        ),
        "label": ParagraphStyle(
            "CommioLabel",
            parent=base["BodyText"],
            fontName=_FONT_BOLD,
            fontSize=9,
            leading=12,
            textColor=colors.HexColor("#173F42"),
        ),
        "metric_label": ParagraphStyle(
            "CommioMetricLabel",
            parent=base["BodyText"],
            fontName=_FONT_BOLD,
            fontSize=8,
            leading=10,
            textColor=colors.HexColor("#526F73"),
        ),
        "metric_value": ParagraphStyle(
            "CommioMetricValue",
            parent=base["BodyText"],
            fontName=_FONT_BOLD,
            fontSize=11,
            leading=14,
            textColor=colors.HexColor("#087E6E"),
        ),
        "finding_title": ParagraphStyle(
            "CommioFindingTitle",
            parent=base["BodyText"],
            fontName=_FONT_BOLD,
            fontSize=10,
            leading=13,
            textColor=colors.HexColor("#173F42"),
            spaceAfter=1 * mm,
        ),
        "criterion_title": ParagraphStyle(
            "CommioCriterionTitle",
            parent=base["BodyText"],
            fontName=_FONT_BOLD,
            fontSize=9.5,
            leading=13,
            textColor=colors.HexColor("#173F42"),
            spaceAfter=1 * mm,
        ),
    }


def _paragraph(value: Any, style: ParagraphStyle) -> Paragraph:
    text = escape(str(value or "")).replace("\r\n", "\n").replace("\n", "<br/>")
    return Paragraph(text or " ", style)


def _append_findings(
    story: list[Any],
    heading: str,
    findings: Any,
    styles: dict[str, ParagraphStyle],
    empty_message: str,
    include_recommendation: bool = False,
) -> None:
    story.append(_paragraph(heading, styles["section"]))
    if not isinstance(findings, list) or not findings:
        story.append(_paragraph(empty_message, styles["body"]))
        return

    for finding in findings:
        if not isinstance(finding, dict):
            continue
        block = [
            _paragraph(
                finding.get("title") or heading,
                styles["finding_title"],
            ),
            _paragraph(finding.get("description", ""), styles["body"]),
        ]
        evidence = finding.get("evidence", [])
        if isinstance(evidence, list):
            for item in evidence[:2]:
                if not isinstance(item, dict):
                    continue
                excerpt = item.get("text") or item.get("quote")
                if excerpt:
                    block.append(_labelled_paragraph(
                        "Transcript evidence "
                        f"({_format_timestamp(item.get('start'), item.get('end'))}):",
                        _short_excerpt(excerpt),
                        styles["note"],
                    ))
        if include_recommendation and finding.get("recommendation"):
            block.append(_labelled_paragraph(
                "Recommendation:",
                finding["recommendation"],
                styles["body"],
            ))
        block.append(Spacer(1, 2 * mm))
        story.append(KeepTogether(block))


def _append_topic_coverage(
    story: list[Any],
    topics: Any,
    styles: dict[str, ParagraphStyle],
) -> None:
    story.append(_paragraph("PDF topic coverage", styles["section"]))
    if not isinstance(topics, list) or not topics:
        story.append(_paragraph(
            "No expected topics were extracted and validated from the PDF.",
            styles["body"],
        ))
        return

    status_labels = {
        "fully_covered": "Fully covered",
        "partially_covered": "Partially covered",
        "not_covered": "Not covered",
        "unassessed": "Unassessed",
    }
    for topic in topics:
        if not isinstance(topic, dict):
            continue
        status = status_labels.get(
            topic.get("status"),
            "Unassessed",
        )
        block = [
            _paragraph(
                f"{topic.get('name', 'Expected topic')} — {status} "
                f"({str(topic.get('importance', 'medium')).title()} importance)",
                styles["finding_title"],
            ),
        ]
        for label, key in (
            ("Subtopics", "subtopics"),
            ("Key concepts", "key_concepts"),
            ("Important points", "important_points"),
        ):
            values = topic.get(key, [])
            if isinstance(values, list) and values:
                block.append(_labelled_paragraph(
                    f"{label}:",
                    "; ".join(str(value) for value in values),
                    styles["body"],
                ))
        for source in topic.get("pdf_evidence", []):
            if isinstance(source, dict):
                block.append(_labelled_paragraph(
                    f"PDF page {source.get('page', '?')}:",
                    _short_excerpt(source.get("quote", "")),
                    styles["note"],
                ))
        if topic.get("rationale"):
            block.append(_paragraph(topic["rationale"], styles["body"]))
        for item in topic.get("evidence", []):
            if not isinstance(item, dict):
                continue
            quote = item.get("quote")
            if quote:
                block.append(_labelled_paragraph(
                    "Transcript evidence "
                    f"({_format_timestamp(item.get('start'), item.get('end'))}):",
                    _short_excerpt(quote),
                    styles["note"],
                ))
        block.append(Spacer(1, 2 * mm))
        story.append(KeepTogether(block))


def _format_date(value: Any) -> str:
    if not value:
        return "date unavailable"
    try:
        generated_at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    if generated_at.tzinfo is None:
        generated_at = generated_at.replace(tzinfo=timezone.utc)
    return generated_at.astimezone(timezone.utc).strftime("%B %d, %Y at %H:%M UTC")


def _format_timestamp(start: Any, end: Any) -> str:
    if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
        return "timestamp unavailable"
    return f"{_format_time(start)}–{_format_time(end)}"


def _format_time(value: float) -> str:
    minutes = int(value // 60)
    seconds = value - minutes * 60
    return f"{minutes:02d}:{seconds:05.2f}"


def _labelled_paragraph(
    label: str,
    value: Any,
    style: ParagraphStyle,
) -> Paragraph:
    return Paragraph(
        f"<b>{escape(label)}</b> {escape(str(value or ''))}",
        style,
    )


def _short_excerpt(value: Any, limit: int = 320) -> str:
    text = str(value).strip()
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + "..."


def _draw_footer(canvas: Any, document: Any) -> None:
    canvas.saveState()
    canvas.setFont(_FONT_REGULAR, 8)
    canvas.setFillColor(colors.HexColor("#526F73"))
    canvas.drawString(document.leftMargin, 10 * mm, "Commio - Content & Structure")
    canvas.drawRightString(
        A4[0] - document.rightMargin,
        10 * mm,
        f"Page {document.page}",
    )
    canvas.restoreState()
