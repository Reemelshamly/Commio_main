import html as html_lib
import json
import math
import tempfile
from pathlib import Path

import base64
import streamlit.components.v1 as components

import streamlit as st

from pipeline import analyze_presentation


# ============================================================
# PAGE CONFIGURATION
# ============================================================

st.set_page_config(
    page_title="Commio — Presentation Analysis",
    page_icon="🎤",
    layout="wide",
    initial_sidebar_state="collapsed"
)



# ============================================================
# CUSTOM CSS
# ============================================================

st.markdown(
    """
    <style>

    /* --------------------------------------------------------
       GENERAL PAGE
    -------------------------------------------------------- */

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

    .stApp,
    .stApp *:not(svg):not(path) {
        color: #173f42 !important;
    }

    .stApp input::placeholder,
    .stApp textarea::placeholder {
        color: #526f73 !important;
        opacity: 1;
    }


    /* --------------------------------------------------------
       REMOVE DEFAULT STREAMLIT TOP SPACE
    -------------------------------------------------------- */

    .block-container {
        padding-top: 2rem;
        padding-bottom: 3rem;
        max-width: 1200px;
    }


    /* --------------------------------------------------------
       COMMIO LOGO
    -------------------------------------------------------- */

    .commio-logo {
        font-size: 2rem;
        font-weight: 800;
        letter-spacing: -1px;
        color: #173f42;
        margin-bottom: 0.1rem;
    }

    .commio-logo span {
        color: #0cae91;
    }


    .commio-subtitle {
        color: #648084;
        font-size: 0.95rem;
        margin-bottom: 2rem;
    }

    /* --------------------------------------------------------
       MAIN INTRO
    -------------------------------------------------------- */

    .intro-card {
        background: rgba(255, 255, 255, 0.72);
        border: 1px solid rgba(255, 255, 255, 0.9);
        border-radius: 24px;
        padding: 2rem 2.2rem;
        margin-bottom: 1.5rem;
        box-shadow: 0 12px 35px rgba(32, 100, 99, 0.08);
        backdrop-filter: blur(12px);
    }


    /* --------------------------------------------------------
       SUMMARY CARD
    -------------------------------------------------------- */

    .summary-card {
        background:
            linear-gradient(
                135deg,
                rgba(255,255,255,0.90),
                rgba(238,251,247,0.90)
            );
        border: 1px solid rgba(76, 180, 157, 0.18);
        border-radius: 24px;
        padding: 1.8rem 2rem;
        margin-top: 1rem;
        margin-bottom: 1.8rem;
        box-shadow: 0 15px 40px rgba(26, 107, 100, 0.09);
    }


    .summary-label {
        color: #0b9d86;
        font-size: 0.78rem;
        font-weight: 800;
        text-transform: uppercase;
        letter-spacing: 1.3px;
        margin-bottom: 0.5rem;
    }


    /* --------------------------------------------------------
       RESULT CARDS
    -------------------------------------------------------- */

    .result-card {
        background: rgba(255,255,255,0.82);
        border: 1px solid rgba(255,255,255,0.95);
        border-radius: 22px;
        padding: 1.4rem;
        min-height: 160px;
        box-shadow: 0 10px 30px rgba(39, 101, 101, 0.07);
        transition:
            transform 0.25s ease,
            box-shadow 0.25s ease,
            border-color 0.25s ease;
    }


    .result-card:hover {
        transform: translateY(-5px);
        box-shadow: 0 18px 38px rgba(39, 101, 101, 0.13);
        border-color: rgba(20, 174, 145, 0.28);
    }


    .result-icon {
        font-size: 1.5rem;
        margin-bottom: 0.5rem;
    }


    .result-title {
        color: #173f42;
        font-size: 1.05rem;
        font-weight: 750;
        margin-bottom: 0.25rem;
    }


    .result-description {
        color: #708589;
        font-size: 0.84rem;
        line-height: 1.45;
    }


    /* --------------------------------------------------------
       SECTION HEADINGS
    -------------------------------------------------------- */

    .section-label {
        color: #173f42;
        font-size: 1.15rem;
        font-weight: 750;
        margin-top: 1rem;
        margin-bottom: 0.8rem;
    }


    /* --------------------------------------------------------
       ITEM CARDS
    -------------------------------------------------------- */

    .item-card {
        background: rgba(255,255,255,0.78);
        border-left: 4px solid #10b99a;
        border-radius: 15px;
        padding: 1rem 1.2rem;
        margin-bottom: 0.75rem;
        box-shadow: 0 6px 20px rgba(35, 98, 98, 0.05);
        animation: fadeIn 0.35s ease;
    }


    .item-card.improve {
        border-left-color: #e4b84c;
    }


    .item-card.recommendation {
        border-left-color: #4daed1;
    }


    .item-number {
        color: #0b9d86;
        font-weight: 800;
        font-size: 0.78rem;
        margin-bottom: 0.25rem;
    }


    .item-text {
        color: #35575b;
        font-size: 0.93rem;
        line-height: 1.55;
    }


    @keyframes fadeIn {

        from {
            opacity: 0;
            transform: translateY(7px);
        }

        to {
            opacity: 1;
            transform: translateY(0);
        }

    }


    /* --------------------------------------------------------
       UPLOAD AREA
    -------------------------------------------------------- */

    [data-testid="stFileUploader"] {
        background: rgba(255,255,255,0.70);
        border-radius: 20px;
        padding: 0.5rem;
        border: 1px dashed rgba(15, 166, 145, 0.35);
    }


    /* --------------------------------------------------------
       BUTTONS
    -------------------------------------------------------- */

    .stButton > button {
        border-radius: 14px;
        border: 1px solid rgba(23, 63, 66, 0.18);
        padding: 0.65rem 1.2rem;
        font-weight: 700;
        background: linear-gradient(
            135deg,
            #a9e5d3,
            #b4e7eb
        );
        transition:
            transform 0.2s ease,
            box-shadow 0.2s ease;
        box-shadow: 0 8px 20px rgba(14, 168, 145, 0.18);
    }


    .stButton > button:hover {
        transform: translateY(-2px);
        box-shadow: 0 12px 25px rgba(14, 168, 145, 0.25);
    }


    /* --------------------------------------------------------
       VIDEO
    -------------------------------------------------------- */

    video {
        border-radius: 18px;
    }


    /* --------------------------------------------------------
       PROGRESS
    -------------------------------------------------------- */

    [data-testid="stProgressBar"] {
        margin-top: 0.5rem;
        margin-bottom: 0.4rem;
    }

    [data-testid="stProgressBar"] > div > div {
        border-radius: 20px;
    }


    .progress-percentage {
        text-align: right;
        color: #0b9d86;
        font-size: 0.85rem;
        font-weight: 800;
        margin-top: -0.2rem;
        margin-bottom: 0.7rem;
    }


    .progress-step {
        color: #35575b;
        font-size: 0.95rem;
        font-weight: 600;
        margin-bottom: 0.5rem;
    }
    .progress-detail {
        color: #648084;
        font-size: 0.88rem;
        font-weight: 600;
        margin-top: 0.2rem;
        margin-bottom: 0.7rem;
    }

    .progress-step-percent {
        color: #0b9d86;
        font-size: 0.82rem;
        font-weight: 800;
        margin-bottom: 0.25rem;
    }

    .progress-overall-label {
        color: #173f42;
        font-size: 0.82rem;
        font-weight: 700;
        margin-bottom: 0.2rem;
    }


    /* --------------------------------------------------------
       DIVIDER
    -------------------------------------------------------- */

    hr {
        border: none;
        border-top: 1px solid rgba(40, 100, 100, 0.10);
        margin: 2rem 0;
    }

    </style>
    """,
    unsafe_allow_html=True
)

# ============================================================
# HTML HELPERS
# ============================================================

def esc(text):
    """
    Safely escape model-generated text before putting it
    inside HTML.
    """
    return html_lib.escape(str(text))


def render_html(markup: str):
    """
    Remove indentation and blank lines so Streamlit Markdown
    does not interpret the HTML as a code block.
    """

    cleaned = "\n".join(
        line.strip()
        for line in markup.splitlines()
        if line.strip()
    )

    st.markdown(
        cleaned,
        unsafe_allow_html=True
    )


def result_card(icon, title, description):
    """
    Render one result card.
    """

    render_html(
        f"""
        <div class="result-card">
            <div class="result-icon">{esc(icon)}</div>
            <div class="result-title">{esc(title)}</div>
            <div class="result-description">
                {esc(description)}
            </div>
        </div>
        """
    )


def render_items(
    heading,
    items,
    css_class,
    label,
    empty_msg,
    empty_fn
):
    """
    Render an expandable result section.
    """

    render_html(
        f'<div class="section-label">{esc(heading)}</div>'
    )

    if not items:
        empty_fn(empty_msg)
        return

    for index, item in enumerate(
        items,
        start=1
    ):

        render_html(
            f"""
            <div class="item-card {esc(css_class)}">
                <div class="item-number">
                    {esc(label)} {index:02d}
                </div>

                <div class="item-text">
                    {esc(item)}
                </div>
            </div>
            """
        )


def get_item_evidence(item):
    if not isinstance(item, dict):
        return str(item), []

    evidence_ranges = item.get("evidence_ranges")
    if not isinstance(evidence_ranges, list):
        evidence_ranges = [{
            "start_time_s": item.get("start_time_s"),
            "end_time_s": item.get("end_time_s"),
            "timestamp": item.get("timestamp"),
        }]

    valid_ranges = []
    for evidence in evidence_ranges:
        if not isinstance(evidence, dict):
            continue
        start_time_s = evidence.get("start_time_s")
        end_time_s = evidence.get("end_time_s")
        if (
            not isinstance(start_time_s, (int, float))
            or not isinstance(end_time_s, (int, float))
            or not math.isfinite(start_time_s)
            or not math.isfinite(end_time_s)
            or start_time_s < 0
            or end_time_s <= start_time_s
            or not isinstance(evidence.get("timestamp"), str)
        ):
            continue
        valid_ranges.append(evidence)

    return item.get("text", ""), valid_ranges



def render_activity_timeline(
    normalized_strengths,
    normalized_improvements
):
    """
    Display the analyzed video with a synchronized timeline.

    Row 1: Green boxes = strengths.
    Row 2: Red boxes = areas to improve.

    Clicking a box:
    1. Seeks to the evidence start timestamp.
    2. Plays the video.
    3. Stops at the evidence end timestamp.
    """

    video_bytes = st.session_state.get(
        "analysis_video_bytes"
    )

    if not video_bytes:
        st.warning("The analyzed video is unavailable.")
        return

    # --------------------------------------------------------
    # PREPARE TIMELINE EVENTS
    # --------------------------------------------------------

    def build_events(items):
        events = []

        for item_index, (item_text, evidence_ranges) in enumerate(items):

            for evidence_index, evidence in enumerate(
                evidence_ranges
            ):
                events.append({
                    "item_index": item_index,
                    "evidence_index": evidence_index,
                    "start": float(
                        evidence["start_time_s"]
                    ),
                    "end": float(
                        evidence["end_time_s"]
                    ),
                    "timestamp": evidence["timestamp"],
                    "text": item_text,
                })

        return events

    strengths = build_events(normalized_strengths)
    improvements = build_events(normalized_improvements)

    # --------------------------------------------------------
    # PREPARE VIDEO
    # --------------------------------------------------------

    video_base64 = base64.b64encode(
        video_bytes
    ).decode("utf-8")

    video_format = st.session_state.get(
        "analysis_video_format",
        "video/mp4"
    )

    # JSON encoding protects text and special characters.
    strengths_json = json.dumps(
        strengths
    ).replace("<", "\\u003c")

    improvements_json = json.dumps(
        improvements
    ).replace("<", "\\u003c")

    video_base64_json = json.dumps(video_base64)
    video_format_json = json.dumps(video_format)

    # --------------------------------------------------------
    # VIDEO + TIMELINE FRONTEND
    # --------------------------------------------------------

    html = r"""
    <!DOCTYPE html>
    <html>
    <head>
    <meta charset="UTF-8">

    <style>
    * {
        box-sizing: border-box;
    }

    body {
        margin: 0;
        font-family: Arial, sans-serif;
        background: transparent;
        color: #173f42;
    }

    .video-card {
        background: #111820;
        border-radius: 18px;
        padding: 10px;
        box-shadow: 0 12px 30px rgba(23, 63, 66, 0.12);
    }

    video {
        display: block;
        width: 100%;
        max-height: 650px;
        background: #000;
        border-radius: 12px;
        object-fit: contain;
    }

    .video-footer {
        display: flex;
        justify-content: space-between;
        gap: 12px;
        padding: 10px 5px 2px;
        color: #e5eeee;
        font-size: 13px;
    }

    .timeline-card {
        margin-top: 16px;
        padding: 20px;
        border: 1px solid #dcebe7;
        border-radius: 18px;
        background: rgba(255, 255, 255, 0.86);
        box-shadow: 0 10px 28px rgba(23, 63, 66, 0.06);
    }

    .timeline-header {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 12px;
        flex-wrap: wrap;
        margin-bottom: 20px;
    }

    .timeline-title {
        font-size: 19px;
        font-weight: 800;
    }

    .timeline-help {
        color: #708589;
        font-size: 12px;
    }

    .track-row {
        display: flex;
        align-items: center;
        gap: 12px;
        margin-bottom: 16px;
    }

    .track-label {
        flex: 0 0 145px;
        font-size: 13px;
        font-weight: 800;
    }

    .strength-label {
        color: #168451;
    }

    .improvement-label {
        color: #cf4141;
    }

    .track {
        position: relative;
        height: 38px;
        flex: 1;
        min-width: 0;
        background: #edf1f2;
        border: 1px solid #e0e8e9;
        border-radius: 9px;
        overflow: hidden;
    }

    .track-event {
        position: absolute;
        top: 5px;
        bottom: 5px;
        min-width: 5px;
        border: none;
        border-radius: 5px;
        cursor: pointer;
        padding: 0;
        transition: filter 0.15s, transform 0.15s;
    }

    .track-event:hover {
        filter: brightness(0.91);
        transform: scaleY(1.13);
        z-index: 3;
    }

    .strength-event {
        background: #35b875;
        border: 1px solid #168451;
    }

    .improvement-event {
        background: #ef6868;
        border: 1px solid #cf4141;
    }

    .playhead {
        position: absolute;
        z-index: 5;
        top: 0;
        bottom: 0;
        left: 0;
        width: 2px;
        background: #173f42;
        pointer-events: none;
    }

    .time-labels {
        display: flex;
        justify-content: space-between;
        margin-left: 157px;
        color: #708589;
        font-size: 11px;
    }

    .timeline-legend {
        display: flex;
        gap: 18px;
        flex-wrap: wrap;
        margin-top: 18px;
        font-size: 12px;
        color: #60787b;
    }

    .legend-item {
        display: flex;
        align-items: center;
        gap: 7px;
    }

    .legend-dot {
        width: 11px;
        height: 11px;
        border-radius: 3px;
    }

    .green-dot {
        background: #35b875;
    }

    .red-dot {
        background: #ef6868;
    }

    .empty-track-message {
        position: absolute;
        inset: 0;
        display: flex;
        justify-content: center;
        align-items: center;
        color: #819194;
        font-size: 11px;
        pointer-events: none;
    }

    .selected-event {
        outline: 2px solid #173f42;
        outline-offset: 1px;
    }

    .selected-caption {
        margin-top: 16px;
        padding: 12px 14px;
        border-radius: 10px;
        background: #f0f8f5;
        color: #35575b;
        font-size: 13px;
        line-height: 1.5;
    }

    @media (max-width: 600px) {
        .timeline-card {
            padding: 12px;
        }

        .track-row {
            gap: 8px;
        }

        .track-label {
            flex-basis: 100px;
            font-size: 11px;
        }

        .time-labels {
            margin-left: 108px;
        }

        .timeline-title {
            font-size: 17px;
        }
    }
    </style>
    </head>

    <body>

    <div class="video-card">
        <video id="video" controls preload="metadata" playsinline>
            Your browser does not support HTML video.
        </video>

        <div class="video-footer">
            <span>Presentation recording</span>
            <span>
                <span id="currentTime">0.00</span>
                /
                <span id="duration">Loading...</span>
            </span>
        </div>
    </div>

    <div class="timeline-card">

        <div class="timeline-header">
            <div class="timeline-title">Evidence Timeline</div>
            <div class="timeline-help">
                Click a box to play its timestamp
            </div>
        </div>

        <div class="track-row">
            <div class="track-label strength-label">
                ✦ Strengths
            </div>

            <div class="track" id="strengthTrack">
                <div class="playhead"></div>
            </div>
        </div>

        <div class="track-row">
            <div class="track-label improvement-label">
                ↑ Areas to Improve
            </div>

            <div class="track" id="improvementTrack">
                <div class="playhead"></div>
            </div>
        </div>

        <div class="time-labels">
            <span>0:00</span>
            <span id="halfTime">0:00</span>
            <span id="endTime">0:00</span>
        </div>

        <div class="timeline-legend">
            <div class="legend-item">
                <span class="legend-dot green-dot"></span>
                Strength evidence
            </div>

            <div class="legend-item">
                <span class="legend-dot red-dot"></span>
                Improvement evidence
            </div>
        </div>

        <div class="selected-caption" id="selectedCaption">
            Select a timeline box to jump to that moment.
        </div>

    </div>

    <script>
    const video = document.getElementById("video");

    const strengths = __STRENGTHS__;
    const improvements = __IMPROVEMENTS__;

    const videoBase64 = __VIDEO_BASE64__;
    const videoFormat = __VIDEO_FORMAT__;

    const strengthTrack = document.getElementById("strengthTrack");
    const improvementTrack = document.getElementById("improvementTrack");

    const currentTimeLabel = document.getElementById("currentTime");
    const durationLabel = document.getElementById("duration");

    const halfTimeLabel = document.getElementById("halfTime");
    const endTimeLabel = document.getElementById("endTime");

    const selectedCaption = document.getElementById("selectedCaption");

    let activeEventEnd = null;
    let selectedBox = null;

    // --------------------------------------------------------
    // LOAD VIDEO
    // --------------------------------------------------------

    video.src =
        "data:" + videoFormat + ";base64," + videoBase64;

    video.load();

    // --------------------------------------------------------
    // FORMAT TIME
    // --------------------------------------------------------

    function formatTime(seconds) {
        seconds = Math.max(0, Number(seconds) || 0);

        const minutes = Math.floor(seconds / 60);
        const remainingSeconds = Math.floor(seconds % 60);

        return (
            minutes + ":" +
            String(remainingSeconds).padStart(2, "0")
        );
    }

    // --------------------------------------------------------
    // UPDATE PLAYHEADS
    // --------------------------------------------------------

    function updateTimelinePosition() {
        const duration = video.duration;

        if (!Number.isFinite(duration) || duration <= 0) {
            return;
        }

        const percentage = Math.max(
            0,
            Math.min(100, video.currentTime / duration * 100)
        );

        document.querySelectorAll(".playhead").forEach(
            function(playhead) {
                playhead.style.left = percentage + "%";
            }
        );

        currentTimeLabel.textContent =
            video.currentTime.toFixed(2);

        // Stop at the selected evidence interval's end.
        if (
            activeEventEnd !== null &&
            video.currentTime >= activeEventEnd
        ) {
            video.pause();
            video.currentTime = activeEventEnd;
            activeEventEnd = null;
        }
    }

    // --------------------------------------------------------
    // CREATE ONE TIMELINE BOX
    // --------------------------------------------------------

    function createEventBox(event, category, index) {
        const duration = video.duration;

        if (
            !Number.isFinite(duration) ||
            duration <= 0 ||
            !Number.isFinite(event.start) ||
            !Number.isFinite(event.end) ||
            event.start < 0 ||
            event.end <= event.start ||
            event.start >= duration
        ) {
            return;
        }

        const start = Math.min(event.start, duration);
        const end = Math.min(event.end, duration);

        const box = document.createElement("button");

        box.type = "button";
        box.className = "track-event " +
            (category === "strength"
                ? "strength-event"
                : "improvement-event");

        box.style.left = (start / duration * 100) + "%";

        box.style.width = Math.max(
            ((end - start) / duration * 100),
            0.35
        ) + "%";

        box.title =
            (category === "strength" ? "Strength: " : "Area to improve: ") +
            (event.text || "Evidence");

        box.setAttribute(
            "aria-label",
            box.title
        );

        box.addEventListener("click", function() {
            // Remove previous selection.
            if (selectedBox) {
                selectedBox.classList.remove("selected-event");
            }

            selectedBox = box;
            box.classList.add("selected-event");

            // Seek and play this evidence interval.
            activeEventEnd = end;
            video.currentTime = start;

            selectedCaption.textContent =
                (category === "strength"
                    ? "Strength: "
                    : "Area to improve: ") +
                (event.text || "Evidence selected.") +
                " The video will stop at the end of this interval.";

            const playPromise = video.play();

            if (playPromise && playPromise.catch) {
                playPromise.catch(function() {
                    selectedCaption.textContent +=
                        " Press Play if playback does not start automatically.";
                });
            }
        });

        const track = category === "strength"
            ? strengthTrack
            : improvementTrack;

        track.appendChild(box);
    }

    // --------------------------------------------------------
    // BUILD THE TWO TIMELINE ROWS
    // --------------------------------------------------------

    function buildTimelines() {
        // Keep the playhead elements; remove previous event boxes.
        [strengthTrack, improvementTrack].forEach(
            function(track) {
                track.querySelectorAll(".track-event").forEach(
                    function(box) {
                        box.remove();
                    }
                );

                const oldMessage = track.querySelector(
                    ".empty-track-message"
                );

                if (oldMessage) {
                    oldMessage.remove();
                }
            }
        );

        strengths.forEach(function(event, index) {
            createEventBox(event, "strength", index);
        });

        improvements.forEach(function(event, index) {
            createEventBox(event, "improvement", index);
        });

        if (strengths.length === 0) {
            addEmptyMessage(
                strengthTrack,
                "No timestamped strengths"
            );
        }

        if (improvements.length === 0) {
            addEmptyMessage(
                improvementTrack,
                "No timestamped improvements"
            );
        }
    }

    function addEmptyMessage(track, message) {
        const element = document.createElement("div");

        element.className = "empty-track-message";
        element.textContent = message;

        track.appendChild(element);
    }

    // --------------------------------------------------------
    // VIDEO METADATA
    // --------------------------------------------------------

    video.addEventListener("loadedmetadata", function() {
        const duration = video.duration;

        if (!Number.isFinite(duration) || duration <= 0) {
            durationLabel.textContent = "Unavailable";
            selectedCaption.textContent =
                "The browser could not determine the video duration.";
            return;
        }

        durationLabel.textContent = duration.toFixed(2) + "s";
        halfTimeLabel.textContent = formatTime(duration / 2);
        endTimeLabel.textContent = formatTime(duration);

        buildTimelines();
        updateTimelinePosition();
    });

    video.addEventListener("timeupdate", updateTimelinePosition);
    video.addEventListener("seeked", updateTimelinePosition);

    video.addEventListener("pause", function() {
        updateTimelinePosition();
    });

    // If the user manually seeks outside a selected event,
    // stop applying the previous event's end boundary.
    video.addEventListener("seeking", function() {
        if (
            activeEventEnd !== null &&
            video.currentTime < activeEventEnd
        ) {
            return;
        }

        activeEventEnd = null;
    });
    </script>

    </body>
    </html>
    """

    html = html.replace(
        "__STRENGTHS__",
        strengths_json
    )

    html = html.replace(
        "__IMPROVEMENTS__",
        improvements_json
    )

    html = html.replace(
        "__VIDEO_BASE64__",
        video_base64_json
    )

    html = html.replace(
        "__VIDEO_FORMAT__",
        video_format_json
    )

    components.html(
        html,
        height=900,
        scrolling=True
    )


def render_timed_items(
    heading,
    items,
    css_class,
    label,
    empty_msg,
    empty_fn,
    category,
    show_timestamp_controls=True,
):
    render_html(
        f'<div class="section-label">{esc(heading)}</div>'
    )

    if not items:
        empty_fn(empty_msg)
        return

    video_bytes = st.session_state.analysis_video_bytes
    normalized_items = [
        get_item_evidence(item)
        for item in items
    ]

    for index, (text, evidence_ranges) in enumerate(
        normalized_items,
        start=1,
    ):
        render_html(
            f"""
            <div class="item-card {esc(css_class)}">
                <div class="item-number">{esc(label)} {index:02d}</div>
                <div class="item-text">{esc(text)}</div>
            </div>
            """
        )

        if evidence_ranges and show_timestamp_controls:
            selected = (
                st.session_state.selected_timeline_category == category
                and st.session_state.selected_timeline_item_index == index - 1
            )
            with st.expander(
                f"Show timeline evidence ({len(evidence_ranges)})",
                expanded=selected,
            ):
                st.caption("Select a timestamp to play that moment.")
                for evidence_index, evidence in enumerate(evidence_ranges):
                    if st.button(
                        f"▶  {evidence['timestamp']}",
                        key=(
                            f"play_{category}_{index}_"
                            f"evidence_{evidence_index}"
                        ),
                        disabled=video_bytes is None,
                    ):
                        st.session_state.selected_timeline_category = category
                        st.session_state.selected_timeline_item_index = (
                            index - 1
                        )
                        st.session_state.selected_evidence_index = (
                            evidence_index
                        )


def render_selected_timeline_video(strengths, improvements):
    category = st.session_state.selected_timeline_category
    item_index = st.session_state.selected_timeline_item_index
    if category == "strength":
        items = strengths
    elif category == "improvement":
        items = improvements
    else:
        return

    if (
        not isinstance(item_index, int)
        or not 0 <= item_index < len(items)
        or st.session_state.analysis_video_bytes is None
    ):
        return

    _, evidence_ranges = get_item_evidence(items[item_index])
    evidence_index = st.session_state.selected_evidence_index
    if (
        not isinstance(evidence_index, int)
        or not 0 <= evidence_index < len(evidence_ranges)
    ):
        return

    evidence = evidence_ranges[evidence_index]
    if category == "improvement":
        item_text, _ = get_item_evidence(items[item_index])
        st.caption(f"Selected area to improve: {item_text}")
    else:
        st.caption(
            f"Selected {category} evidence: {evidence['timestamp']}"
        )
    if st.button(
        "↻ Replay selected part",
        key=f"replay_timeline_{category}_{item_index}",
    ):
        st.session_state.evidence_replay_count += 1

    player_start = math.floor(evidence["start_time_s"])
    player_end = max(
        player_start + 1,
        math.ceil(evidence["end_time_s"]),
    )
    with st.container(
        key=(
            f"timeline_player_{category}_{item_index}_"
            f"{evidence_index}_{st.session_state.evidence_replay_count}"
        )
    ):
        st.video(
            st.session_state.analysis_video_bytes,
            format=st.session_state.analysis_video_format,
            start_time=player_start,
            end_time=player_end,
            autoplay=True,
        )


def render_improvement_items(items):
    if not items:
        status = st.session_state.get("analysis_status", {})
        if (
            status.get("all_modules_sufficient_data") is True
            and status.get("priority_issue_count", 0) == 0
        ):
            empty_message = "No major improvement areas were identified."
            empty_fn = st.success
        else:
            empty_message = (
                "There was not enough reliable evidence to produce "
                "timestamped improvement feedback."
            )
            empty_fn = st.info
    else:
        empty_message = ""
        empty_fn = st.info

    render_timed_items(
        "↑ Areas to Improve",
        items,
        "improve",
        "AREA",
        empty_message,
        empty_fn,
        "improvement",
        show_timestamp_controls=False,
    )


# ============================================================
# SESSION STATE
# ============================================================

if "analysis_result" not in st.session_state:
    st.session_state.analysis_result = None

if "analysis_status" not in st.session_state:
    st.session_state.analysis_status = {
        "all_modules_sufficient_data": False,
        "priority_issue_count": 0,
    }

if "analysis_completed" not in st.session_state:
    st.session_state.analysis_completed = False

if "show_strengths" not in st.session_state:
    st.session_state.show_strengths = False

if "show_improvements" not in st.session_state:
    st.session_state.show_improvements = False

if "show_recommendations" not in st.session_state:
    st.session_state.show_recommendations = False

if "analysis_video_bytes" not in st.session_state:
    st.session_state.analysis_video_bytes = None

if "analysis_video_format" not in st.session_state:
    st.session_state.analysis_video_format = "video/mp4"

if "analysis_video_duration_s" not in st.session_state:
    st.session_state.analysis_video_duration_s = None

if "show_results_video_preview" not in st.session_state:
    st.session_state.show_results_video_preview = False

if "uploaded_preview_file_id" not in st.session_state:
    st.session_state.uploaded_preview_file_id = None

if "show_uploaded_video_preview" not in st.session_state:
    st.session_state.show_uploaded_video_preview = False

if "selected_evidence_index" not in st.session_state:
    st.session_state.selected_evidence_index = 0

if "selected_timeline_category" not in st.session_state:
    st.session_state.selected_timeline_category = None

if "selected_timeline_item_index" not in st.session_state:
    st.session_state.selected_timeline_item_index = None

if "evidence_replay_count" not in st.session_state:
    st.session_state.evidence_replay_count = 0

# ============================================================
# HEADER
# ============================================================

render_html(
    '<div class="commio-logo">Com<span>mio</span></div>'
)

render_html(
    '<div class="commio-subtitle">'
    'Presentation analysis & communication coaching'
    '</div>'
)


# ============================================================
# RESULTS VIEW
# ============================================================

if st.session_state.analysis_completed:

    result = st.session_state.analysis_result


    # --------------------------------------------------------
    # PAGE TITLE
    # --------------------------------------------------------

    st.markdown(
        "## Your Presentation Analysis"
    )

    st.write(
        "Here is your personalized feedback based on your presentation."
    )




    # --------------------------------------------------------
    # SUMMARY
    # --------------------------------------------------------

    summary = result.get(
        "summary",
        "Your presentation has been analyzed."
    )

    render_html(
        f"""
        <div class="summary-card">
            <div class="summary-label">
                Overall Summary
            </div>

            <div style="
                color:#35575b;
                font-size:1rem;
                line-height:1.7;
            ">
                {esc(summary)}
            </div>
        </div>
        """
    )

    # --------------------------------------------------------
    # GET RESULT DATA
    # --------------------------------------------------------

    strengths = result.get(
        "strengths",
        []
    )

    areas = result.get(
        "areas_to_improve",
        []
    )

    recommendations = result.get(
        "recommendations",
        []
    )


    # Make sure unexpected None values do not crash len()
    if strengths is None:
        strengths = []

    if areas is None:
        areas = []

    if recommendations is None:
        recommendations = []

    normalized_strengths = [
        get_item_evidence(item)
        for item in strengths
    ]
    normalized_improvements = [
        get_item_evidence(item)
        for item in areas
    ]
    render_activity_timeline(
        normalized_strengths,
        normalized_improvements,
    )


    # --------------------------------------------------------
    # SECTION TITLE
    # --------------------------------------------------------

    render_html(
        '<div class="section-label">'
        'Explore your results'
        '</div>'
    )


    # ========================================================
    # RESULT CARDS
    # ========================================================

    col1, col2 = st.columns(2)


    # --------------------------------------------------------
    # STRENGTHS
    # --------------------------------------------------------

    with col1:

        result_card(
            "✦",
            "Strengths",
            f"{len(strengths)} positive behaviors "
            "identified in your presentation."
        )

        if st.button(
            "Explore Strengths →",
            key="strengths_button",
            use_container_width=True
        ):

            st.session_state.show_strengths = not st.session_state.get(
                "show_strengths",
                False
            )


    # --------------------------------------------------------
    # AREAS TO IMPROVE
    # --------------------------------------------------------

    with col2:

        result_card(
            "↑",
            "Areas to Improve",
            f"{len(areas)} areas that could "
            "strengthen your delivery."
        )

        if st.button(
            "Explore Improvements →",
            key="improve_button",
            use_container_width=True
        ):

            st.session_state.show_improvements = not st.session_state.get(
                "show_improvements",
                False
            )


    # --------------------------------------------------------
    # SECOND ROW
    # --------------------------------------------------------

    col3, col4 = st.columns(2)


    # --------------------------------------------------------
    # RECOMMENDATIONS
    # --------------------------------------------------------

    with col3:

        result_card(
            "💡",
            "Recommendations",
            f"{len(recommendations)} practical tips "
            "for your next presentation."
        )

        if st.button(
            "View Recommendations →",
            key="recommendations_button",
            use_container_width=True
        ):

            st.session_state.show_recommendations = not st.session_state.get(
                "show_recommendations",
                False
            )


    # --------------------------------------------------------
    # PRACTICE NEXT
    # --------------------------------------------------------

    with col4:

        result_card(
            "🎯",
            "Practice Next",
            "Use your feedback to focus your "
            "next presentation practice."
        )

        if st.button(
            "Analyze Another Video →",
            key="another_video",
            use_container_width=True
        ):

            st.session_state.analysis_result = None
            st.session_state.analysis_status = {
                "all_modules_sufficient_data": False,
                "priority_issue_count": 0,
            }
            st.session_state.analysis_completed = False

            st.session_state.show_strengths = False
            st.session_state.show_improvements = False
            st.session_state.show_recommendations = False
            st.session_state.analysis_video_bytes = None
            st.session_state.analysis_video_duration_s = None
            st.session_state.show_results_video_preview = False
            st.session_state.selected_timeline_category = None
            st.session_state.selected_timeline_item_index = None
            st.session_state.selected_evidence_index = 0
            st.session_state.evidence_replay_count = 0

            st.rerun()


    # ========================================================
    # EXPANDABLE CONTENT
    # ========================================================

    if st.session_state.get(
        "show_strengths",
        False
    ):

        render_timed_items(
            "✦ Your Strengths",
            strengths,
            "",
            "STRENGTH",
            "No specific strengths were identified.",
            st.info,
            "strength",
        )


    if st.session_state.get(
        "show_improvements",
        False
    ):

        render_improvement_items(areas)


    if st.session_state.get(
        "show_recommendations",
        False
    ):
        status = st.session_state.get("analysis_status", {})
        if (
            status.get("all_modules_sufficient_data") is True
            and status.get("priority_issue_count", 0) == 0
        ):
            no_recommendations_message = (
                "No recommendations are needed based on the available evidence."
            )
        else:
            no_recommendations_message = (
                "There was not enough reliable evidence to generate "
                "personalized recommendations."
            )

        render_items(
            "💡 Personalized Recommendations",
            recommendations,
            "recommendation",
            "TIP",
            no_recommendations_message,
            st.info
        )

    render_selected_timeline_video(strengths, areas)


# ============================================================
# UPLOAD / ANALYSIS VIEW
# ============================================================

else:

    # --------------------------------------------------------
    # PAGE TITLE
    # --------------------------------------------------------

    st.markdown(
        "## Analyze your presentation"
    )

    st.write(
        "Upload a presentation video and Commio will analyze "
        "your body language and provide personalized coaching."
    )

    st.markdown(
        "<br>",
        unsafe_allow_html=True
    )


    # --------------------------------------------------------
    # FILE UPLOAD
    # --------------------------------------------------------

    uploaded_file = st.file_uploader(
        "Upload your presentation video",
        type=[
            "mp4",
            "mov",
            "avi",
            "mkv"
        ],
        max_upload_size=500,
        help="Maximum file size: 500 MB. MP4 video is recommended."
    )


    # --------------------------------------------------------
    # VIDEO PREVIEW
    # --------------------------------------------------------

    if uploaded_file is not None:

        if (
            st.session_state.uploaded_preview_file_id
            != uploaded_file.file_id
        ):
            st.session_state.uploaded_preview_file_id = uploaded_file.file_id
            st.session_state.show_uploaded_video_preview = False

        if st.button(
            "▶  Video Preview",
            use_container_width=True,
            key="uploaded_video_preview_button"
        ):
            st.session_state.show_uploaded_video_preview = True

        if st.session_state.show_uploaded_video_preview:
            st.video(
                uploaded_file
            )

        st.markdown(
            "<br>",
            unsafe_allow_html=True
        )


        # ====================================================
        # ANALYZE BUTTON
        # ====================================================

        analyze_clicked = st.button(
            "🎤  Analyze Presentation",
            use_container_width=True
        )


        # ====================================================
        # START ANALYSIS
        # ====================================================

        if analyze_clicked:
            # ------------------------------------------------
            # CREATE PROGRESS COMPONENTS
            # ------------------------------------------------

            progress_bar = st.progress(0)

            progress_percentage = st.empty()

            status_text = st.empty()

            step_percentage = st.empty()

            progress_detail = st.empty()


            # ------------------------------------------------
            # INITIAL DISPLAY
            # ------------------------------------------------

            progress_percentage.markdown(
                '<div class="progress-percentage">'
                '0% complete'
                '</div>',
                unsafe_allow_html=True
            )

            status_text.markdown(
                '<div class="progress-step">'
                'Preparing analysis...'
                '</div>',
                unsafe_allow_html=True
            )

            step_percentage.markdown(
                '<div class="progress-step-percent">'
                'Current step: 0%'
                '</div>',
                unsafe_allow_html=True
            )

            progress_detail.markdown(
                '<div class="progress-detail">'
                'Preparing...'
                '</div>',
                unsafe_allow_html=True
            )


            # =================================================
            # PROGRESS CALLBACK
            # =================================================

            def update_progress(
                current_step,
                total_steps,
                message,
                current_step_progress=None,
                detail=None
            ):

                # ------------------------------------------------
                # CALCULATE OVERALL PIPELINE PROGRESS
                # ------------------------------------------------

                if current_step_progress is not None:

                    current_step_progress = min(
                        max(
                            float(current_step_progress),
                            0.0
                        ),
                        1.0
                    )

                    overall_progress = (
                        (current_step - 1)
                        +
                        current_step_progress
                    ) / total_steps

                else:

                    overall_progress = (
                        current_step - 1
                    ) / total_steps


                # Keep value between 0 and 1
                overall_progress = min(
                    max(
                        overall_progress,
                        0.0
                    ),
                    1.0
                )


                # ------------------------------------------------
                # CALCULATE OVERALL PERCENTAGE
                # ------------------------------------------------

                overall_percentage = int(
                    overall_progress * 100
                )


                # ------------------------------------------------
                # UPDATE MAIN PROGRESS BAR
                # ------------------------------------------------

                progress_bar.progress(
                    overall_progress
                )


                # ------------------------------------------------
                # UPDATE OVERALL PERCENTAGE
                # ------------------------------------------------

                progress_percentage.markdown(
                    f"""
                    <div class="progress-percentage">
                        {overall_percentage}% complete
                    </div>
                    """,
                    unsafe_allow_html=True
                )


                # ------------------------------------------------
                # UPDATE CURRENT STEP
                # ------------------------------------------------

                status_text.markdown(
                    f"""
                    <div class="progress-step">
                        Step {current_step}/{total_steps}
                        — {esc(message)}
                    </div>
                    """,
                    unsafe_allow_html=True
                )


                # ------------------------------------------------
                # UPDATE CURRENT STEP PERCENTAGE
                # ------------------------------------------------

                if current_step_progress is not None:

                    current_percentage = (
                        current_step_progress * 100
                    )

                    step_percentage.markdown(
                        f"""
                        <div class="progress-step-percent">
                            Current step: {current_percentage:.1f}%
                        </div>
                        """,
                        unsafe_allow_html=True
                    )

                else:

                    step_percentage.markdown(
                        """
                        <div class="progress-step-percent">
                            Current step: processing...
                        </div>
                        """,
                        unsafe_allow_html=True
                    )


                # ------------------------------------------------
                # UPDATE FRAME / DETAIL INFORMATION
                # ------------------------------------------------

                if detail:

                    progress_detail.markdown(
                        f"""
                        <div class="progress-detail">
                            {esc(detail)}
                        </div>
                        """,
                        unsafe_allow_html=True
                    )

                else:

                    progress_detail.markdown(
                        """
                        <div class="progress-detail">
                            Processing...
                        </div>
                        """,
                        unsafe_allow_html=True
                    )


            # ------------------------------------------------
            # TEMP VIDEO PATH
            # ------------------------------------------------

            temp_video_path = None


            # =================================================
            # RUN PIPELINE
            # =================================================

            try:

                # --------------------------------------------
                # Save uploaded video temporarily
                # --------------------------------------------

                suffix = Path(
                    uploaded_file.name
                ).suffix


                with tempfile.NamedTemporaryFile(
                    delete=False,
                    suffix=suffix
                ) as temp_file:

                    temp_file.write(
                        uploaded_file.getbuffer()
                    )

                    temp_video_path = temp_file.name

                st.session_state.analysis_video_bytes = (
                    uploaded_file.getvalue()
                )
                st.session_state.analysis_video_format = (
                    uploaded_file.type or "video/mp4"
                )
                st.session_state.show_results_video_preview = False
                st.session_state.selected_timeline_category = None
                st.session_state.selected_timeline_item_index = None
                st.session_state.selected_evidence_index = 0
                st.session_state.evidence_replay_count = 0


                # --------------------------------------------
                # Start pipeline
                # --------------------------------------------

                result = analyze_presentation(
                    temp_video_path,
                    progress_callback=update_progress
                )

                feedback_path = (
                    Path(__file__).resolve().parent
                    / "Vids"
                    / "body_language_feedback.json"
                )
                with feedback_path.open(
                    "r",
                    encoding="utf-8"
                ) as feedback_file:
                    feedback_data = json.load(feedback_file)
                feedback_summary = feedback_data.get("summary", {})
                gesture_summary = feedback_summary.get("gestures", {})
                posture_summary = feedback_summary.get("posture", {})
                posture_quality = (
                    posture_summary.get("data_quality", {})
                    if isinstance(posture_summary, dict)
                    else {}
                )
                duration_candidates = [
                    gesture_summary.get("total_duration_s")
                    if isinstance(gesture_summary, dict)
                    else None,
                    posture_quality.get("total_duration_s")
                    if isinstance(posture_quality, dict)
                    else None,
                ]
                valid_durations = [
                    duration
                    for duration in duration_candidates
                    if isinstance(duration, (int, float))
                    and math.isfinite(duration)
                    and duration > 0
                ]
                st.session_state.analysis_video_duration_s = (
                    max(valid_durations)
                    if valid_durations
                    else None
                )
                feedback_priorities = feedback_data.get(
                    "priority_issues",
                    []
                )
                st.session_state.analysis_status = {
                    "all_modules_sufficient_data": (
                        feedback_summary.get(
                            "all_modules_sufficient_data"
                        ) is True
                    ),
                    "priority_issue_count": (
                        len(feedback_priorities)
                        if isinstance(feedback_priorities, list)
                        else 0
                    ),
                }


                # --------------------------------------------
                # Save result in Streamlit session
                # --------------------------------------------

                st.session_state.analysis_result = result

                st.session_state.analysis_completed = True


                # --------------------------------------------
                # Show 100%
                # --------------------------------------------
                progress_bar.progress(
                    1.0
                )

                progress_percentage.markdown(
                    '<div class="progress-percentage">'
                    '100% complete'
                    '</div>',
                    unsafe_allow_html=True
                )

                status_text.markdown(
                    '<div class="progress-step">'
                    '✓ Analysis complete!'
                    '</div>',
                    unsafe_allow_html=True
                )

                step_percentage.markdown(
                    '<div class="progress-step-percent">'
                    'Current step: 100%'
                    '</div>',
                    unsafe_allow_html=True
                )

                progress_detail.markdown(
                    '<div class="progress-detail">'
                    'All 7 analysis steps completed successfully.'
                    '</div>',
                    unsafe_allow_html=True
                )


                # --------------------------------------------
                # Small pause is NOT needed.
                # Rerun immediately to results.
                # --------------------------------------------

                st.rerun()


            # =================================================
            # ERROR HANDLING
            # =================================================

            except Exception as e:
                
                progress_bar.empty()

                progress_percentage.empty()

                status_text.empty()

                step_percentage.empty()

                progress_detail.empty()

                st.error(
                    "Analysis failed."
                )

                st.code(
                    str(e)
                )


            # =================================================
            # CLEANUP TEMPORARY VIDEO
            # =================================================

            finally:

                if temp_video_path:

                    Path(
                        temp_video_path
                    ).unlink(
                        missing_ok=True
                    )


    else:

        st.info(
            "Upload a video to begin your presentation analysis."
        )