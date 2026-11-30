
from __future__ import annotations

import hashlib
import os
import streamlit as st

from content_cache import cache_fingerprint, store_recent
from content_structure_analyzer import build_evidence
from content_pdf_report import build_pdf_report
from content_evaluator import (
    DEFAULT_GROQ_MODEL,
    EVALUATION_SEED,
    GROQ_FALLBACK_MODELS,
    evaluate_content,
)
from content_validator import validate_evaluation
from content_report import build_report
from content_rubric import (
    DEFAULT_PRESENTATION_TYPE,
    PRESENTATION_TYPE_GUIDANCE,
    RUBRIC_VERSION,
)
from media_ingestion import (
    DEFAULT_GEMINI_TRANSCRIPTION_MODEL,
    DEFAULT_GROQ_TRANSCRIPTION_MODEL,
    extract_pdf_slides,
    transcribe_video,
)

ANALYSIS_CACHE_VERSION = 2

if "commio_upload_generation" not in st.session_state:
    st.session_state["commio_upload_generation"] = 0


def _reset_analysis():
    st.session_state["commio_upload_generation"] += 1
    for key in (
        "commio_content_report",
        "commio_video_name",
        "commio_slides_name",
    ):
        st.session_state.pop(key, None)


def _format_timestamp(value):
    if value is None:
        return "Unavailable"
    minutes = int(value // 60)
    seconds = value - minutes * 60
    return f"{minutes:02d}:{seconds:05.2f}"


# ============================================================
# PAGE CONFIGURATION
# ============================================================

st.set_page_config(
    page_title="Commio | Content & Structure",
    page_icon="🎤",
    layout="wide",
)

saved_report = st.session_state.get("commio_content_report")
if (
    isinstance(saved_report, dict)
    and saved_report.get("rubric_version") != RUBRIC_VERSION
):
    for key in (
        "commio_content_report",
        "commio_video_name",
        "commio_slides_name",
    ):
        st.session_state.pop(key, None)


# ============================================================
# CUSTOM DESIGN
# ============================================================

st.markdown(
    """
    <style>
    .stApp {
        background:
            radial-gradient(
                circle at 10% 10%,
                rgba(143, 224, 193, 0.35),
                transparent 28%
            ),
            radial-gradient(
                circle at 90% 15%,
                rgba(119, 205, 235, 0.30),
                transparent 30%
            ),
            radial-gradient(
                circle at 70% 90%,
                rgba(246, 221, 132, 0.20),
                transparent 30%
            ),
            linear-gradient(
                135deg,
                #f4fbf8 0%,
                #eef9fb 50%,
                #fffdf3 100%
            );
        color: #173f42;
    }

    [data-testid="stHeader"] {
        background: transparent;
    }

    [data-testid="stSidebar"] {
        background: rgba(244, 251, 248, 0.90);
    }

    .stApp,
    .stApp [data-testid="stMarkdownContainer"],
    .stApp [data-testid="stWidgetLabel"],
    .stApp [data-testid="stCaptionContainer"],
    .stApp [data-testid="stMetricLabel"],
    .stApp [data-testid="stMetricValue"],
    .stApp [data-testid="stMetricDelta"],
    .stApp [data-testid="stTab"],
    .stApp [data-testid="stExpander"] summary,
    .stApp h1,
    .stApp h2,
    .stApp h3,
    .stApp h4,
    .stApp p,
    .stApp li,
    .stApp label {
        color: #173f42;
    }

    .stApp input,
    .stApp textarea,
    .stApp [data-baseweb="select"] > div {
        color: #173f42;
        background-color: rgba(255, 255, 255, 0.88);
    }

    .stApp [data-baseweb="select"] span {
        color: #173f42;
    }

    .stApp input::placeholder,
    .stApp textarea::placeholder {
        color: #526f73;
        opacity: 1;
    }

    .muted {
        color: #526f73;
    }

    div[data-testid="stMetric"] {
        background: rgba(255, 255, 255, 0.72);
        border: 1px solid rgba(76, 180, 157, 0.18);
        border-radius: 15px;
        padding: 1rem;
    }

    div.stButton > button[kind="primary"] {
        background: linear-gradient(90deg, #10c796, #12b8e4);
        color: #04232b;
        border: 0;
        font-weight: 700;
        border-radius: 12px;
        min-height: 3rem;
    }

    .result-card {
        padding: 1rem;
        border-radius: 14px;
        background: rgba(255, 255, 255, 0.72);
        border: 1px solid rgba(76, 180, 157, 0.18);
        margin: 0.5rem 0 1rem 0;
    }

    [data-testid="stVerticalBlockBorderWrapper"] {
        background: rgba(255, 255, 255, 0.58);
        border-color: rgba(76, 180, 157, 0.20);
        border-radius: 18px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


# ============================================================
# HEADER
# ============================================================

st.caption("COMMIO · PRESENTATION COACH")
st.title("Compare Presentation Video with Slides")
st.write(
    "Upload the presentation video and its PDF slides. Commio will extract "
    "expected topics, assess their transcript coverage, and separately score "
    "presentation quality."
)


# ============================================================
# SIDEBAR SETTINGS
# ============================================================

with st.sidebar:
    with st.expander("Analysis settings", expanded=False):
        st.markdown("**Backend configuration**")

        groq_configured = bool(os.getenv("GROQ_API_KEY"))
        gemini_api_key_configured = bool(
            os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
        )
        gemini_model = (
            os.getenv("GEMINI_MODEL")
            or DEFAULT_GEMINI_TRANSCRIPTION_MODEL
        )

        if groq_configured:
            st.success("Groq Whisper transcription and content evaluation are configured.")
        else:
            st.error("GROQ_API_KEY is required for transcription and content evaluation.")

        if gemini_api_key_configured:
            st.success(
                f"Gemini transcription fallback is configured ({gemini_model})."
            )
        else:
            st.info(
                "Gemini fallback is optional; Groq Whisper is primary. "
                f"Default Gemini model: {gemini_model}."
            )

        st.caption(
            "API keys are configured by the backend administrator. "
            "Users do not need to enter API keys."
        )

# ============================================================
# FILE UPLOADS AND PRESENTATION CONTEXT
# ============================================================

left, right = st.columns([1.05, 0.95], gap="large")
upload_generation = st.session_state["commio_upload_generation"]

with left:
    st.subheader("1. Presentation video")

    video_file = st.file_uploader(
        "Upload presentation video (required)",
        type=["mp4", "mov", "avi", "mkv", "webm"],
        max_upload_size=500,
        help="Commio transcribes the spoken audio; no transcript file is needed.",
        key=f"commio_video_upload_{upload_generation}",
    )

    st.subheader("2. Slides PDF")

    slides_pdf_file = st.file_uploader(
        "Upload the presentation slides PDF (required)",
        type=["pdf"],
        help=(
            "Selectable PDF text is used as supporting slide evidence, "
            "not as a transcript."
        ),
        key=f"commio_slides_upload_{upload_generation}",
    )

with right:
    st.subheader("3. Presentation type and details")

    presentation_type = st.selectbox(
        "Presentation type",
        options=[
            "Select a presentation type",
            *PRESENTATION_TYPE_GUIDANCE.keys(),
        ],
        index=0,
        key=f"commio_presentation_type_{upload_generation}",
        help="The selected purpose guides quality scoring, not topic coverage.",
    )

    topic = st.text_input(
        "Presentation topic",
        placeholder="e.g. Causes of air pollution",
        key=f"commio_topic_{upload_generation}",
    )

    audience = st.text_input(
        "Target audience",
        placeholder="e.g. University students",
        key=f"commio_audience_{upload_generation}",
    )

    objectives_text = st.text_area(
        "Presentation objectives",
        placeholder=(
            "Explain the main causes\n"
            "Compare possible solutions\n"
            "Summarize the key findings"
        ),
        height=130,
        help="Enter one objective per line.",
        key=f"commio_objectives_{upload_generation}",
    )

    reference_text = st.text_area(
        "Required key points or reference material",
        placeholder="Enter the key points the presentation should cover.",
        height=130,
        key=f"commio_reference_{upload_generation}",
    )


st.info(
    "Both the video and slides PDF are required. Commio transcribes "
    "audible presenter speech from the video; PDF text is kept separate "
    "and used to extract expected topics for coverage assessment."
)
st.caption(
    "Groq Whisper transcribes video speech and Groq evaluates content. "
    "Gemini is used only as a transcription fallback."
)


# ============================================================
# HELPER FUNCTIONS
# ============================================================

def finding_empty_reason(report, key, label):
    diagnostics = report.get("finding_diagnostics", {}).get(key, {})
    if not diagnostics:
        return None

    reasons = []
    if diagnostics.get("returned", 0) == 0:
        warnings = report.get("evaluation_metadata", {}).get(
            "response_warnings",
            [],
        )
        matching_warnings = [
            warning for warning in warnings
            if key in warning
        ]
        if matching_warnings:
            reasons.extend(matching_warnings)
        else:
            reasons.append(f"The evaluator returned no {label} for this run.")
    if diagnostics.get("omitted_no_evidence", 0):
        reasons.append(
            f"{diagnostics['omitted_no_evidence']} finding(s) cited segment "
            "IDs that did not match the transcript."
        )
    if diagnostics.get("omitted_quote_mismatch", 0):
        reasons.append(
            f"{diagnostics['omitted_quote_mismatch']} finding(s) included "
            "quotes that did not exactly match the cited transcript segments."
        )
    if diagnostics.get("omitted_incomplete", 0):
        reasons.append(
            f"{diagnostics['omitted_incomplete']} finding(s) lacked a title "
            "or description."
        )
    if diagnostics.get("omitted_invalid", 0):
        reasons.append(
            f"{diagnostics['omitted_invalid']} malformed finding(s) were omitted."
        )
    return " ".join(reasons) or None


def display_findings(items, heading, is_improvement=False, empty_reason=None):
    st.markdown(f"### {heading}")

    if not items:
        st.write("No findings with sufficient evidence were returned.")
        if empty_reason:
            st.caption(empty_reason)
        return

    for item in items:
        with st.container(border=True):
            st.markdown(
                f"**{item.get('title', heading)}**"
            )

            description = item.get("description", "")
            if description:
                st.write(description)

            if is_improvement:
                recommendation = item.get("recommendation", "")

                if recommendation:
                    st.markdown(
                        f"**Recommendation:** {recommendation}"
                    )

            for evidence in item.get("evidence", []) or []:
                segment_id = evidence.get("segment_id", "Unknown segment")
                start = _format_timestamp(evidence.get("start"))
                end = _format_timestamp(evidence.get("end"))
                st.caption(f"{segment_id} · {start}–{end}")
                transcript_text = evidence.get("text") or evidence.get("quote")
                if transcript_text:
                    st.write(f"Transcript evidence: “{transcript_text}”")


# ============================================================
# RUN ANALYSIS
# ============================================================

if st.button(
    "Analyze presentation content",
    type="primary",
    use_container_width=True,
):
    st.session_state.pop("commio_content_report", None)
    if presentation_type == "Select a presentation type":
        st.error("Please select the presentation type before analyzing.")
        st.stop()
    if video_file is None or slides_pdf_file is None:
        st.error("Please upload both the presentation video and slides PDF.")
        st.stop()

    try:
        slides = extract_pdf_slides(slides_pdf_file.getvalue())
        groq_api_key = os.getenv("GROQ_API_KEY")
        if not groq_api_key:
            raise RuntimeError(
                "Transcription and content evaluation require GROQ_API_KEY "
                "in the backend environment."
            )

        transcription_model = (
            os.getenv("GROQ_TRANSCRIPTION_MODEL")
            or DEFAULT_GROQ_TRANSCRIPTION_MODEL
        )
        gemini_api_key = (
            os.getenv("GOOGLE_API_KEY")
            or os.getenv("GEMINI_API_KEY")
        )
        gemini_model = (
            os.getenv("GEMINI_MODEL")
            or DEFAULT_GEMINI_TRANSCRIPTION_MODEL
        )
        video_bytes = video_file.getvalue()

        context = {"slides": slides}
        context["presentation_type"] = presentation_type
        if topic.strip():
            context["topic"] = topic.strip()

        if audience.strip():
            context["audience"] = audience.strip()

        if objectives_text.strip():
            context["objectives"] = [
                line.strip()
                for line in objectives_text.splitlines()
                if line.strip()
            ]
        elif "objectives" not in context:
            context["objectives"] = []

        if reference_text.strip():
            context["reference_material"] = reference_text.strip()

        transcript_cache_key = cache_fingerprint({
            "version": ANALYSIS_CACHE_VERSION,
            "video_sha256": hashlib.sha256(video_bytes).hexdigest(),
            "groq_model": transcription_model,
            "gemini_model": gemini_model,
        })
        transcript_cache = st.session_state.setdefault(
            "commio_transcript_cache",
            {},
        )
        if transcript_cache_key in transcript_cache:
            segments = transcript_cache[transcript_cache_key]
            st.info("Reusing the cached transcript for this video.")
        else:
            with st.spinner(
                "Transcribing spoken presentation content from the video..."
            ):
                segments = transcribe_video(
                    video_bytes,
                    video_file.name,
                    groq_api_key=groq_api_key,
                    gemini_api_key=gemini_api_key,
                    groq_model_name=transcription_model,
                    gemini_model_name=gemini_model,
                )
            store_recent(
                transcript_cache,
                transcript_cache_key,
                segments,
            )

        evidence = build_evidence(segments, context)

        evaluation_model = os.getenv("GROQ_MODEL") or DEFAULT_GROQ_MODEL
        evaluation_cache_key = cache_fingerprint({
            "version": ANALYSIS_CACHE_VERSION,
            "rubric_version": RUBRIC_VERSION,
            "evidence": evidence,
            "models": [evaluation_model] + GROQ_FALLBACK_MODELS,
            "seed": EVALUATION_SEED,
            "temperature": 0.0,
        })
        evaluation_cache = st.session_state.setdefault(
            "commio_evaluation_cache",
            {},
        )
        if evaluation_cache_key in evaluation_cache:
            raw_evaluation = evaluation_cache[evaluation_cache_key]
            st.info("Reusing the cached evaluation for identical inputs.")
        else:
            with st.spinner(
                "Extracting PDF topics and evaluating coverage and quality..."
            ):
                raw_evaluation = evaluate_content(evidence)

        with st.spinner("Validating transcript evidence..."):
            validated_evaluation = validate_evaluation(
                raw_evaluation,
                segments,
                evidence["context"],
            )
        if evaluation_cache_key not in evaluation_cache:
            store_recent(
                evaluation_cache,
                evaluation_cache_key,
                raw_evaluation,
            )

        report = build_report(
            evidence,
            validated_evaluation,
        )

        st.session_state["commio_content_report"] = report
        st.session_state["commio_video_name"] = video_file.name
        st.session_state["commio_slides_name"] = slides_pdf_file.name

        st.success("Video and slide comparison completed.")

    except Exception as error:
        st.error(f"Analysis failed: {error}")

        with st.expander("Technical error details"):
            st.exception(error)


# ============================================================
# DISPLAY RESULTS
# ============================================================

if st.session_state.get("commio_content_report"):
    report = st.session_state["commio_content_report"]

    st.divider()
    st.subheader("Analysis report")
    st.button(
        "Analyze another video",
        on_click=_reset_analysis,
        key="commio_analyze_another_video",
    )

    score = report.get("score")
    topic_score = report.get("topic_coverage_score")
    criteria_coverage = report.get("criteria_coverage_percent", 0)

    metric1, metric2, metric3 = st.columns(3)

    metric1.metric(
        "Presentation quality",
        f"{score:.1f}/100"
        if isinstance(score, (int, float))
        else "N/A",
    )

    metric2.metric(
        "PDF topic coverage",
        f"{topic_score:.0f}/100"
        if isinstance(topic_score, (int, float))
        else "N/A",
    )

    metric3.metric(
        "Quality criteria assessed",
        f"{criteria_coverage}%",
    )
    st.caption(
        f"PDF topics classified: {report.get('topics_assessed', 0)} "
        f"of {report.get('total_topics', 0)}. Topic importance is weighted."
    )
    st.caption(
        f"Video: {st.session_state.get('commio_video_name', 'Uploaded')} · "
        f"Slides: {st.session_state.get('commio_slides_name', 'Uploaded')}"
    )
    st.caption(
        "Presentation type: "
        + report.get("context_used", {}).get(
            "presentation_type",
            DEFAULT_PRESENTATION_TYPE,
        )
    )
    transcription = report.get("transcription_metadata", {})
    evaluation = report.get("evaluation_metadata", {})
    model_details = []
    if transcription:
        model_details.append(
            f"Transcription: {transcription.get('provider')} "
            f"({transcription.get('model')})"
        )
    if evaluation:
        model_details.append(
            f"Evaluation: {evaluation.get('provider')} "
            f"({evaluation.get('model')})"
        )
    if model_details:
        st.caption("Models used: " + " · ".join(model_details))
    st.info(
        "PDF topic coverage and presentation quality are scored separately. "
        "This is an AI-generated estimate; check the quoted transcript "
        "evidence against the recording."
    )

    summary = report.get("quality_summary") or report.get("summary")

    if summary:
        st.markdown(
            f'<div class="result-card">{summary}</div>',
            unsafe_allow_html=True,
        )

    overview_tab, topics_tab, criteria_tab, evidence_tab, download_tab = st.tabs(
        [
            "Overview",
            "PDF topic coverage",
            "Presentation quality",
            "Evidence & timestamps",
            "Download report",
        ]
    )

    # --------------------------------------------------------
    # OVERVIEW
    # --------------------------------------------------------

    with overview_tab:
        strengths_column, improvements_column = st.columns(
            2,
            gap="large",
        )

        with strengths_column:
            display_findings(
                report.get("strengths", []),
                "Strengths",
                empty_reason=finding_empty_reason(
                    report,
                    "strengths",
                    "strengths",
                ),
            )

        with improvements_column:
            display_findings(
                report.get("areas_to_improve", []),
                "Areas to improve",
                is_improvement=True,
                empty_reason=finding_empty_reason(
                    report,
                    "areas_to_improve",
                    "areas to improve findings",
                ),
            )

    # --------------------------------------------------------
    # PDF TOPIC COVERAGE
    # --------------------------------------------------------

    with topics_tab:
        st.markdown(
            "Coverage is based on the meaning of the spoken explanation, not "
            "matching the PDF's exact wording or order."
        )
        if report.get("topic_coverage_summary"):
            st.write(report["topic_coverage_summary"])
        coverage_items = report.get("topic_coverage", [])
        if not coverage_items:
            st.info(
                "No expected topics could be extracted and verified from the PDF."
            )
            for limitation in report.get("limitations", []):
                if "topic" in limitation.casefold() or "pdf" in limitation.casefold():
                    st.caption(limitation)
        for topic_item in coverage_items:
            status = topic_item.get("status", "unassessed")
            status_label = {
                "fully_covered": "Fully covered",
                "partially_covered": "Partially covered",
                "not_covered": "Not covered",
                "unassessed": "Unassessed",
            }.get(status, "Unassessed")
            with st.expander(
                f"{topic_item.get('name', 'Expected topic')} — {status_label}"
            ):
                st.caption(
                    f"Importance: {topic_item.get('importance', 'medium').title()}"
                )
                if topic_item.get("rationale"):
                    st.write(topic_item["rationale"])
                for label, key in (
                    ("Subtopics", "subtopics"),
                    ("Key concepts", "key_concepts"),
                    ("Important points", "important_points"),
                ):
                    values = topic_item.get(key, [])
                    if values:
                        st.markdown(f"**{label}:** " + "; ".join(values))
                for source in topic_item.get("pdf_evidence", []):
                    st.caption(
                        f"PDF page {source.get('page', '?')}: "
                        f"{source.get('quote', '')}"
                    )
                for evidence in topic_item.get("evidence", []):
                    st.write(f"Transcript quote: “{evidence['quote']}”")
                    st.caption(
                        f"{evidence['segment_id']} · "
                        f"{_format_timestamp(evidence.get('start'))}–"
                        f"{_format_timestamp(evidence.get('end'))}"
                    )
                if status == "unassessed":
                    st.warning(
                        "A transcript quote with a valid timestamp could not "
                        "be verified for this topic."
                    )

    # --------------------------------------------------------
    # CRITERIA SCORES
    # --------------------------------------------------------

    with criteria_tab:
        criteria = report.get("criteria", [])

        if not criteria:
            st.write("No criterion-level results were returned.")

        for criterion in criteria:
            criterion_name = (
                criterion.get("name")
                or criterion.get(
                    "criterion_id",
                    "Criterion",
                ).replace("_", " ").title()
            )

            criterion_score = criterion.get("score_1_to_5")

            assessable = criterion.get("assessable", False)

            if criterion_score is not None:
                label = f"{criterion_name} — {criterion_score}/5"
            else:
                label = f"{criterion_name} — Not assessable"

            with st.expander(label):
                st.caption(
                    "Assessable"
                    if assessable
                    else "Not assessable"
                )

                st.write(
                    criterion.get("rationale", "")
                )

                if criterion.get("improvement"):
                    st.markdown(
                        "**Suggested improvement:** "
                        + criterion["improvement"]
                    )
                for evidence in criterion.get("evidence", []) or []:
                    st.write(f"Transcript quote: “{evidence.get('quote', '')}”")
                    st.caption(
                        f"{evidence.get('segment_id', 'Unknown segment')} · "
                        f"{_format_timestamp(evidence.get('start'))}–"
                        f"{_format_timestamp(evidence.get('end'))}"
                    )

    # --------------------------------------------------------
    # EVIDENCE AND TIMESTAMPS
    # --------------------------------------------------------

    with evidence_tab:
        transcript_segments = report.get(
            "transcript_segments",
            [],
        )
        transcript_rows = [
            {
                "Segment ID": item.get("id"),
                "Start": _format_timestamp(item.get("start")),
                "End": _format_timestamp(item.get("end")),
                "Transcript": item.get("text", ""),
            }
            for item in transcript_segments
            if isinstance(item, dict)
        ]
        st.markdown("#### Transcript segments")
        if transcript_rows:
            st.dataframe(
                transcript_rows,
                use_container_width=True,
                hide_index=True,
            )
            if not any(
                item.get("start") is not None or item.get("end") is not None
                for item in transcript_segments
                if isinstance(item, dict)
            ):
                st.caption(
                    "The transcription provider did not return usable timestamps."
                )
            else:
                st.caption(
                    "Times identify transcript segments; they are not word-level timings."
                )
        else:
            st.write("No transcript segments are available.")

        segments_by_id = {
            item.get("id"): item
            for item in transcript_segments
            if isinstance(item, dict)
        }

        findings_table = []

        for category in ("strengths", "areas_to_improve"):
            for finding in report.get(category, []) or []:
                finding_evidence = finding.get("evidence", []) or []
                for evidence in finding_evidence:
                    segment_id = evidence.get("segment_id")
                    segment = segments_by_id.get(segment_id, evidence)

                    findings_table.append(
                        {
                            "Type": (
                                "Strength"
                                if category == "strengths"
                                else "Area to improve"
                            ),
                            "Finding": finding.get("title", ""),
                            "Segment ID": segment_id,
                            "Start (seconds)": evidence.get(
                                "start",
                                segment.get("start"),
                            ),
                            "End (seconds)": evidence.get(
                                "end",
                                segment.get("end"),
                            ),
                            "Transcript evidence": evidence.get("quote")
                            or evidence.get("text", ""),
                        }
                    )

        for topic_item in report.get("topic_coverage", []) or []:
            for evidence in topic_item.get("evidence", []) or []:
                findings_table.append(
                    {
                        "Type": f"PDF topic: {topic_item.get('status', 'unassessed')}",
                        "Finding": topic_item.get("name", ""),
                        "Segment ID": evidence.get("segment_id"),
                        "Start (seconds)": evidence.get("start"),
                        "End (seconds)": evidence.get("end"),
                        "Transcript evidence": evidence.get("quote", ""),
                    }
                )

        for criterion in report.get("criteria", []) or []:
            for evidence in criterion.get("evidence", []) or []:
                findings_table.append(
                    {
                        "Type": "Criterion evidence",
                        "Finding": criterion.get("name", ""),
                        "Segment ID": evidence.get("segment_id"),
                        "Start (seconds)": evidence.get("start"),
                        "End (seconds)": evidence.get("end"),
                        "Transcript evidence": evidence.get("quote", ""),
                    }
                )

        st.markdown("#### Evidence cited by the evaluator")
        if findings_table:
            st.dataframe(
                findings_table,
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.write("No evaluator evidence citations were returned.")

    # --------------------------------------------------------
    # DOWNLOAD REPORT
    # --------------------------------------------------------

    with download_tab:
        pdf_report = build_pdf_report(
            report,
            video_name=st.session_state.get("commio_video_name"),
            slides_name=st.session_state.get("commio_slides_name"),
        )
        st.download_button(
            label="Download analysis report (PDF)",
            data=pdf_report,
            file_name="content_structure_analysis.pdf",
            mime="application/pdf",
            use_container_width=True,
        )
        st.caption(
            "The PDF includes the overall score, criteria coverage, summary, "
            "strengths, improvement areas, criterion scores, and limitations."
        )


# ============================================================
# FOOTER
# ============================================================

st.divider()

st.caption(
    "Commio compares transcribed spoken content with selectable text "
    "extracted from the slides PDF. PDF text is supporting evidence, "
    "never treated as words spoken by the presenter."
)
