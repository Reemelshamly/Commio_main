import base64
import json
import os
import re
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components


PROJECT_DIR = Path(__file__).resolve().parent
VIDEO_DIR = PROJECT_DIR / "videos"
DATA_DIR = PROJECT_DIR / "data"
BLENDSHAPE_SCRIPT = PROJECT_DIR / "extract_blendshapes.py"
EYE_SCRIPT_TEMPLATE = PROJECT_DIR / "extract_eye_landmarks_test.py"
GAZE_SCRIPT = PROJECT_DIR / "gaze_analysis_yaw_compensation_experiment.py"
EXPRESSION_SCRIPT = PROJECT_DIR / "facial_expression_analysis.py"
MODEL_FILE = PROJECT_DIR / "models" / "face_landmarker.task"

VIDEO_EXTS = (".mp4", ".mov", ".avi", ".mkv", ".webm")
LOOK_STATES = ["LEFT", "RIGHT", "UP", "DOWN", "HEAD"]
MIN_EXPRESSION_EVENT_S = 0.15
MAX_EXPRESSION_GAP_S = 0.12
MIME = {
    ".mp4": "video/mp4",
    ".mov": "video/mp4",
    ".webm": "video/webm",
    ".mkv": "video/webm",
    ".avi": "video/x-msvideo",
}


def to_bool(value):
    if pd.isna(value):
        return False
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, float, np.integer, np.floating)):
        return value != 0
    return str(value).strip().lower() in {"true", "1", "yes", "active"}


def normalize_time(frame):
    if "timestamp" not in frame.columns:
        raise ValueError("Analysis CSV needs a 'timestamp' column.")
    result = frame.copy()
    result["t"] = pd.to_numeric(result["timestamp"], errors="coerce")
    result = result.dropna(subset=["t"]).sort_values("t").reset_index(drop=True)
    if result.empty:
        raise ValueError("Analysis CSV has no valid timestamps.")
    if len(result) > 1 and float(result["t"].diff().median()) >= 1.0:
        result["t"] = result["t"] / 1000.0
    result["t"] -= result["t"].iloc[0]
    return result


def load_gaze(csv_path):
    frame = pd.read_csv(csv_path)
    if "gaze_state" not in frame.columns:
        raise ValueError("Gaze CSV needs a 'gaze_state' column.")
    frame = normalize_time(frame)
    frame["state"] = (
        frame["gaze_state"]
        .fillna("UNCERTAIN")
        .astype(str)
        .str.strip()
        .str.upper()
        .str.replace("LOOK_AWAY_", "", regex=False)
    )
    frame["blink"] = frame["blink_event"].map(to_bool) if "blink_event" in frame else False
    frame["direction"] = frame["gaze_direction"] if "gaze_direction" in frame else None
    frame["face"] = frame["face_detected"].map(to_bool) if "face_detected" in frame else True
    return frame


def load_activity(csv_path, gaze):
    frame = normalize_time(pd.read_csv(csv_path))
    required = {"smile_activity", "brow_activity", "smile_active", "brow_raise_active"}
    missing = sorted(required.difference(frame.columns))
    if missing:
        raise ValueError("Facial-activity CSV is missing: " + ", ".join(missing))
    if len(frame) != len(gaze):
        raise ValueError(
            "The selected facial-activity CSV does not match the gaze CSV "
            f"({len(frame)} versus {len(gaze)} frames). Select outputs from the same video."
        )
    if not np.allclose(
        frame["t"].to_numpy(dtype=float),
        gaze["t"].to_numpy(dtype=float),
        rtol=0,
        atol=0.01,
    ):
        raise ValueError(
            "The selected facial-activity timestamps do not match the gaze CSV. "
            "Select outputs generated from the same video."
        )

    for column in ("smile_activity", "brow_activity"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce").fillna(0.0)
    for column in ("smile_active", "brow_raise_active"):
        frame[column] = frame[column].map(to_bool)
    frame["face"] = frame["face_detected"].map(to_bool) if "face_detected" in frame else gaze["face"]
    return frame


def contiguous_events(times, active, fps, kind, states=None):
    events = []
    start = None
    current_state = None
    for index in range(len(times) + 1):
        state = None
        if index < len(times) and active[index]:
            state = states[index] if states is not None else kind
        if state == current_state and state is not None:
            continue
        if current_state is not None and start is not None:
            end_time = float(times[index]) if index < len(times) else float(times[-1] + 1 / fps)
            events.append({"s": current_state, "a": start, "b": end_time})
        if state is not None:
            start = float(times[index])
            current_state = state
        else:
            start = None
            current_state = None
    return events


def expression_events(times, active, fps, kind):
    active = np.asarray(active, dtype=bool).copy()
    active_indices = np.flatnonzero(active)
    for current, following in zip(active_indices, active_indices[1:]):
        if following - current > 1 and times[following] - times[current] <= MAX_EXPRESSION_GAP_S:
            active[current:following + 1] = True
    events = contiguous_events(times, active, fps, kind)
    return [
        event for event in events
        if event["b"] - event["a"] >= MIN_EXPRESSION_EVENT_S
    ]


PLAYER_HTML = r"""
<!DOCTYPE html><html><head><meta charset="utf-8"><style>
*{box-sizing:border-box}
body{margin:0;padding:0;font-family:Arial,sans-serif;background:transparent;color:#171717}
.main-grid{display:grid;grid-template-columns:minmax(0,2.1fr) minmax(320px,.9fr);gap:18px;width:100%;align-items:stretch}
.video-card{background:#111;border-radius:16px;padding:10px;display:flex;flex-direction:column;min-width:0}
video{width:100%;height:auto;max-height:570px;border-radius:11px;background:#000;display:block}
.video-time{color:#d4d4d4;font-size:13px;padding:9px 5px 2px;text-align:right}
.live-panel{background:#f7f8fa;border:1px solid #e5e7eb;border-radius:16px;padding:18px;min-height:100%;display:flex;flex-direction:column}
.live-header{display:flex;justify-content:space-between;align-items:center;margin-bottom:16px}
.live-title{font-size:20px;font-weight:700}.live-badge{font-size:11px;font-weight:700;padding:5px 9px;border-radius:20px;background:#e8f5ed;color:#16803c}
.gaze-status{background:#fff;border:1px solid #e5e7eb;border-radius:13px;padding:16px;margin-bottom:12px}
.state{font-size:23px;font-weight:800;margin-bottom:7px}.direction{font-size:15px;color:#666}
.blink{margin-top:12px;font-size:14px;font-weight:700;color:#777}
.camera{color:#16803c}.lookaway{color:#c47a00}.uncertain{color:#777}
.activity-card{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:13px;margin-bottom:10px}
.activity-heading{display:flex;justify-content:space-between;align-items:center;font-size:14px;font-weight:700;margin-bottom:9px}
.activity-value{font-variant-numeric:tabular-nums;color:#555;font-weight:600}
.meter{height:8px;background:#e5e7eb;border-radius:99px;overflow:hidden}
.meter-fill{height:100%;width:0;border-radius:99px;transition:width .1s}
.smile-fill{background:#e2a522}.brow-fill{background:#8b6bd6}
.activity-state{font-size:12px;color:#777;margin-top:7px}.activity-state.active{font-weight:700;color:#333}
.current-position{margin-top:auto;padding-top:12px}
.position-label{font-size:12px;color:#777;margin-bottom:4px}.position-time{font-size:25px;font-weight:800}
.timeline-wrapper{margin-top:18px;background:#f7f8fa;border:1px solid #e5e7eb;border-radius:16px;padding:18px}
.timeline-header{display:flex;justify-content:space-between;align-items:center;margin-bottom:15px}
.timeline-title{font-size:18px;font-weight:700}.timeline-help{font-size:12px;color:#777}
.track-row{display:flex;align-items:center;gap:10px;margin-bottom:10px}
.track-label{width:115px;flex-shrink:0;font-size:12px;font-weight:700;color:#555}
.track{position:relative;height:30px;background:#e5e7eb;border-radius:7px;flex:1;overflow:hidden}
.track-event{position:absolute;top:3px;bottom:3px;border-radius:5px;cursor:pointer;min-width:3px;transition:opacity .1s,transform .1s}
.track-event:hover{opacity:.75;transform:scaleY(1.12)}
.gaze-event{background:#f1b84b}.smile-event{background:#e2a522}.brow-event{background:#8b6bd6}
.playhead{position:absolute;top:0;bottom:0;width:2px;background:#111;z-index:10;pointer-events:none}
.time-labels{display:flex;justify-content:space-between;margin-left:125px;color:#888;font-size:11px}
.legend{display:flex;gap:16px;flex-wrap:wrap;margin-top:14px;font-size:12px;color:#666}
.legend-item{display:flex;align-items:center;gap:6px}.legend-dot{width:10px;height:10px;border-radius:3px}
.event-list{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:8px;margin-top:16px}
.event-item{background:#fff;border:1px solid #e5e7eb;border-radius:9px;padding:10px 12px;cursor:pointer;font-size:12px}
.event-item:hover{background:#eef2ff;border-color:#b7c5f2}
.event-name{font-weight:700;margin-bottom:4px}.event-time{color:#666}
@media(max-width:850px){.main-grid{grid-template-columns:1fr}.live-panel{min-height:auto}.time-labels{margin-left:0}.track-label{width:85px}}
</style></head><body>
<div class="main-grid">
  <div class="video-card">
    <video id="video" controls preload="auto" playsinline></video>
    <div class="video-time"><span id="currentTime">0.00</span> / <span id="duration">0.00</span> seconds</div>
  </div>
  <div class="live-panel">
    <div class="live-header"><div class="live-title">Live Analysis</div><div class="live-badge">● SYNCED</div></div>
    <div class="gaze-status">
      <div id="state" class="state uncertain">● UNCERTAIN</div>
      <div id="direction" class="direction">Direction: —</div>
      <div id="blink" class="blink">Blink: No</div>
    </div>
    <div class="activity-card">
      <div class="activity-heading"><span>Smile activity</span><span id="smileValue" class="activity-value">0.00</span></div>
      <div class="meter"><div id="smileMeter" class="meter-fill smile-fill"></div></div>
      <div id="smileState" class="activity-state">No detected smile activity</div>
    </div>
    <div class="activity-card">
      <div class="activity-heading"><span>Eyebrow activity</span><span id="browValue" class="activity-value">0.00</span></div>
      <div class="meter"><div id="browMeter" class="meter-fill brow-fill"></div></div>
      <div id="browState" class="activity-state">No detected eyebrow raise</div>
    </div>
    <div class="current-position"><div class="position-label">Video position</div><div id="positionTime" class="position-time">0.00s</div></div>
  </div>
</div>

<div class="timeline-wrapper">
  <div class="timeline-header"><div class="timeline-title">Activity Timeline</div><div class="timeline-help">Click any activity to jump to it</div></div>
  <div class="track-row"><div class="track-label">Eye contact / gaze</div><div id="gazeTrack" class="track"><div class="playhead"></div></div></div>
  <div class="track-row"><div class="track-label">Smile</div><div id="smileTrack" class="track"><div class="playhead"></div></div></div>
  <div class="track-row"><div class="track-label">Eyebrow raise</div><div id="browTrack" class="track"><div class="playhead"></div></div></div>
  <div class="time-labels"><span>0s</span><span id="halfTime">0s</span><span id="endTime">0s</span></div>
  <div class="legend">
    <div class="legend-item"><span class="legend-dot gaze-event"></span>Looking away</div>
    <div class="legend-item"><span class="legend-dot smile-event"></span>Smile activity</div>
    <div class="legend-item"><span class="legend-dot brow-event"></span>Eyebrow raise</div>
  </div>
  <div id="eventList" class="event-list"></div>
</div>

<script>
const D = __DATA__;
const LOOK = ["LEFT","RIGHT","UP","DOWN","HEAD"];
const $ = id => document.getElementById(id);
const video = $("video"); video.src = D.src;
const T = D.t, S = D.s, B = D.b, DIR = D.d;
const N = T.length, fps = N > 1 ? (N - 1) / (T[N-1] - T[0]) : 30;
const tailEnd = N ? T[N-1] + 1/fps : 1;
const gazeEvents = D.gazeEvents, smileEvents = D.smileEvents, browEvents = D.browEvents;

function idxAt(time){let lo=0,hi=N-1,r=-1;while(lo<=hi){const m=(lo+hi)>>1;if(T[m]<=time){r=m;lo=m+1}else hi=m-1}return r;}
function duration(){return (video.duration&&isFinite(video.duration))?video.duration:tailEnd;}
function jump(ev){video.currentTime=ev.a;update();video.play();}
function addBars(track,list,cssClass,name){
  track.querySelectorAll(".track-event").forEach(e=>e.remove());
  const d=duration();
  list.forEach(ev=>{
    const el=document.createElement("div");el.className="track-event "+cssClass;
    el.style.left=(ev.a/d*100)+"%";el.style.width=Math.max((ev.b-ev.a)/d*100,.4)+"%";
    el.title=name+" "+ev.s+" — "+ev.a.toFixed(2)+"s";
    el.addEventListener("click",e=>{e.stopPropagation();jump(ev);});track.appendChild(el);
  });
}
function build(){
  addBars($("gazeTrack"),gazeEvents,"gaze-event","Gaze");
  addBars($("smileTrack"),smileEvents,"smile-event","Smile");
  addBars($("browTrack"),browEvents,"brow-event","Eyebrow raise");
  const d=duration();$("duration").textContent=d.toFixed(2);
  $("halfTime").textContent=(d/2).toFixed(1)+"s";$("endTime").textContent=d.toFixed(1)+"s";
}
function addEventCards(){
  const box=$("eventList");box.innerHTML="";
  const all=[...gazeEvents.map(e=>({...e,k:"LOOK-AWAY · "+e.s,c:""})),
    ...smileEvents.map(e=>({...e,k:"SMILE ACTIVITY",c:"smile-event"})),
    ...browEvents.map(e=>({...e,k:"EYEBROW RAISE",c:"brow-event"}))].sort((a,b)=>a.a-b.a);
  if(!all.length){box.innerHTML="<div>No activity events detected.</div>";return;}
  all.forEach(ev=>{
    const div=document.createElement("div");div.className="event-item";
    div.innerHTML="<div class='event-name'>"+ev.k+"</div><div class='event-time'>"+ev.a.toFixed(2)+"s → "+ev.b.toFixed(2)+"s · "+(ev.b-ev.a).toFixed(2)+"s</div>";
    div.addEventListener("click",()=>jump(ev));box.appendChild(div);
  });
}
function update(){
  const time=video.currentTime,d=duration(),i=idxAt(time);
  $("currentTime").textContent=time.toFixed(2);$("positionTime").textContent=time.toFixed(2)+"s";
  const s=i>=0?S[i]:"UNCERTAIN",state=$("state");
  if(s==="CAMERA"){state.textContent="● CAMERA";state.className="state camera";}
  else if(LOOK.includes(s)){state.textContent="● LOOKING AWAY";state.className="state lookaway";}
  else{state.textContent="● UNCERTAIN";state.className="state uncertain";}
  $("direction").textContent="Direction: "+(LOOK.includes(s)?s:(i>=0&&DIR&&DIR[i]?DIR[i]:"—"));
  $("blink").textContent=i>=0&&B[i]?"Blink detected":"Blink: No";
  const smile=i>=0?D.smile[i]:0,brow=i>=0?D.brow[i]:0;
  const smileActive=i>=0&&D.smileActive[i],browActive=i>=0&&D.browActive[i];
  $("smileValue").textContent=smile.toFixed(2);$("browValue").textContent=brow.toFixed(2);
  $("smileMeter").style.width=Math.min(100,Math.max(0,smile/2*100))+"%";
  $("browMeter").style.width=Math.min(100,Math.max(0,brow/2*100))+"%";
  $("smileState").textContent=smileActive?"Smile activity detected":"No detected smile activity";
  $("smileState").className="activity-state"+(smileActive?" active":"");
  $("browState").textContent=browActive?"Eyebrow raise detected":"No detected eyebrow raise";
  $("browState").className="activity-state"+(browActive?" active":"");
  const pct=Math.max(0,Math.min(100,time/d*100))+"%";
  document.querySelectorAll(".playhead").forEach(p=>p.style.left=pct);
}
video.addEventListener("loadedmetadata",()=>{build();update();});
["timeupdate","seeked","play","pause"].forEach(ev=>video.addEventListener(ev,update));
if("requestVideoFrameCallback"in video){const cb=()=>{update();video.requestVideoFrameCallback(cb);};video.requestVideoFrameCallback(cb);}
setInterval(()=>{if(!video.paused)update();},50);
addEventListener("resize",()=>{build();update();});
build();addEventCards();update();
</script></body></html>
"""


def build_player_html(video_path, gaze, activity):
    suffix = Path(video_path).suffix.lower()
    mime = MIME.get(suffix, "video/mp4")
    src = f"data:{mime};base64," + base64.b64encode(Path(video_path).read_bytes()).decode("ascii")
    times = gaze["t"].to_numpy(dtype=float)
    step = float(np.median(np.diff(times))) if len(times) > 1 else 1 / 30
    fps = 1 / step if step > 0 else 30
    gaze_events = contiguous_events(
        times,
        gaze["state"].isin(LOOK_STATES).to_numpy(),
        fps,
        "gaze",
        gaze["state"].to_numpy(),
    )
    smile_events = expression_events(
        times,
        activity["smile_active"].to_numpy(dtype=bool),
        fps,
        "SMILE",
    )
    brow_events = expression_events(
        times,
        activity["brow_raise_active"].to_numpy(dtype=bool),
        fps,
        "BROW",
    )
    payload = {
        "src": src,
        "t": [round(float(value), 4) for value in times],
        "s": gaze["state"].astype(str).tolist(),
        "b": gaze["blink"].astype(bool).tolist(),
        "d": [
            None if pd.isna(value) else str(value)
            for value in gaze["direction"]
        ],
        "smile": activity["smile_activity"].to_numpy(dtype=float).tolist(),
        "brow": activity["brow_activity"].to_numpy(dtype=float).tolist(),
        "smileActive": activity["smile_active"].astype(bool).tolist(),
        "browActive": activity["brow_raise_active"].astype(bool).tolist(),
        "gazeEvents": gaze_events,
        "smileEvents": smile_events,
        "browEvents": brow_events,
    }
    return PLAYER_HTML.replace("__DATA__", json.dumps(payload, allow_nan=False))


def run_step(label, script_path, env, status_box):
    result = subprocess.run(
        [sys.executable, str(script_path)],
        cwd=str(PROJECT_DIR),
        env=env,
        capture_output=True,
        text=True,
        errors="replace",
    )
    if result.returncode:
        status_box.error(f"{label} failed.")
        if result.stdout.strip():
            st.code(result.stdout[-10000:])
        if result.stderr.strip():
            st.code(result.stderr[-6000:])
        raise RuntimeError(f"{label} failed (exit code {result.returncode}).")
    return result


def render_results(video_path, gaze_path, activity_path):
    gaze = load_gaze(gaze_path)
    activity = load_activity(activity_path, gaze)
    face = gaze["face"].to_numpy(dtype=bool)
    classifiable = face & gaze["state"].isin(["CAMERA"] + LOOK_STATES).to_numpy()
    eye_contact = (
        float(np.mean(gaze["state"].to_numpy()[classifiable] == "CAMERA") * 100)
        if classifiable.any()
        else None
    )
    coverage = float(np.mean(classifiable) * 100) if len(gaze) else 0.0
    step = float(np.median(np.diff(gaze["t"]))) if len(gaze) > 1 else 1 / 30
    fps = 1 / step if step > 0 else 30
    gaze_events = contiguous_events(
        gaze["t"].to_numpy(),
        gaze["state"].isin(LOOK_STATES).to_numpy(),
        fps,
        "gaze",
        gaze["state"].to_numpy(),
    )
    lookaways = [event for event in gaze_events if event["b"] - event["a"] >= 0.30]
    smile_events = expression_events(
        activity["t"].to_numpy(),
        activity["smile_active"].to_numpy(dtype=bool),
        fps,
        "SMILE",
    )
    brow_events = expression_events(
        activity["t"].to_numpy(),
        activity["brow_raise_active"].to_numpy(dtype=bool),
        fps,
        "BROW",
    )
    face_activity = activity["face"].to_numpy(dtype=bool)
    smile_mean = float(activity.loc[face_activity, "smile_activity"].mean()) if face_activity.any() else 0.0
    brow_mean = float(activity.loc[face_activity, "brow_activity"].mean()) if face_activity.any() else 0.0

    st.divider()
    st.subheader(f"Integrated analysis: {Path(video_path).name}")
    st.caption("Eye contact, smile, and eyebrow activity are synchronized to the same video frames.")
    st.markdown("### Eye Contact, Smile & Eyebrow Activity")
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("Eye Contact", f"{eye_contact:.1f}%" if eye_contact is not None else "N/A")
    c2.metric("Classified Frames", f"{coverage:.1f}%")
    c3.metric("Look-Aways", len(lookaways))
    c4.metric("Smile Events", len(smile_events))
    c5.metric("Eyebrow Events", len(brow_events))
    c6.metric("Frames Analyzed", f"{len(gaze):,}")
    st.caption(
        "Smile and eyebrow values are relative activity scores (not probabilities or emotion labels). "
        "Uncertain gaze frames are excluded from Eye Contact. Mean activity scores for this clip: "
        f"smile {smile_mean:.2f}, eyebrow {brow_mean:.2f}."
    )

    size_mb = Path(video_path).stat().st_size / (1024 * 1024)
    if size_mb > 150:
        st.warning(f"This video is {size_mb:.0f} MB; embedding it may be slow. Try a shorter clip.")
    components.html(build_player_html(video_path, gaze, activity), height=1100, scrolling=False)


st.set_page_config(page_title="Commio — Integrated Face Activity", page_icon="🎤", layout="wide")
st.title("Commio — Integrated Face Activity")
st.caption(
    "Analyze eye contact, smile activity, and eyebrow activity together. "
    "This app reuses the existing gaze pipeline without changing it."
)

missing = [
    str(path.relative_to(PROJECT_DIR))
    for path in (BLENDSHAPE_SCRIPT, EYE_SCRIPT_TEMPLATE, GAZE_SCRIPT, EXPRESSION_SCRIPT, MODEL_FILE)
    if not path.exists()
]
if missing:
    st.error("Required files not found:")
    for name in missing:
        st.write(f"- `{name}`")
    st.stop()

uploaded = st.file_uploader(
    "Drag and drop a video here",
    type=["mp4", "mov", "avi", "mkv", "webm"],
    help="The video and analysis outputs are processed locally.",
)

if uploaded is not None:
    st.caption(f"Selected: {uploaded.name} · {uploaded.size / (1024 * 1024):.1f} MB")
    if st.button("▶ Analyze Video", type="primary", use_container_width=True, disabled=uploaded.size == 0):
        VIDEO_DIR.mkdir(parents=True, exist_ok=True)
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        run_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
        safe_stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(uploaded.name).stem).strip("_")[:45] or "uploaded_video"
        suffix = Path(uploaded.name).suffix.lower() or ".mp4"
        video_path = VIDEO_DIR / f"integrated_{safe_stem}_{run_id}{suffix}"
        blend_path = DATA_DIR / f"integrated_{safe_stem}_{run_id}_blendshapes.csv"
        eye_path = DATA_DIR / f"integrated_{safe_stem}_{run_id}_eye_landmarks.csv"
        gaze_path = DATA_DIR / f"integrated_{safe_stem}_{run_id}_gaze.csv"
        activity_path = DATA_DIR / f"integrated_{safe_stem}_{run_id}_facial_activity.csv"
        temporary_eye_script = PROJECT_DIR / f"_integrated_eye_landmarks_{run_id}.py"

        progress = st.progress(0)
        try:
            video_path.write_bytes(uploaded.getbuffer())

            st.subheader("Step 1/4 — Facial Feature Extraction")
            box = st.empty()
            box.info("Starting MediaPipe facial analysis...")
            env = os.environ.copy()
            env["COMMIO_VIDEO_PATH"] = video_path.relative_to(PROJECT_DIR).as_posix()
            env["COMMIO_OUTPUT_CSV"] = blend_path.relative_to(PROJECT_DIR).as_posix()
            run_step("Blendshape extraction", BLENDSHAPE_SCRIPT, env, box)
            if not blend_path.exists():
                raise RuntimeError(f"Blendshape CSV was not created: {blend_path.name}")
            progress.progress(25)
            box.success("Facial features extracted.")

            st.subheader("Step 2/4 — Eye Landmark Extraction")
            box = st.empty()
            box.info("Extracting eye landmarks...")
            eye_source = EYE_SCRIPT_TEMPLATE.read_text(encoding="utf-8")
            video_literal = repr(video_path.relative_to(PROJECT_DIR).as_posix())
            output_literal = repr(eye_path.relative_to(PROJECT_DIR).as_posix())
            eye_source, video_count = re.subn(
                r"(?m)^VIDEO_PATH\s*=.*$", f"VIDEO_PATH = {video_literal}", eye_source, count=1
            )
            eye_source, output_count = re.subn(
                r"(?m)^OUTPUT_CSV\s*=.*$", f"OUTPUT_CSV = {output_literal}", eye_source, count=1
            )
            if video_count != 1 or output_count != 1:
                raise RuntimeError("Could not safely configure the temporary eye-landmark script.")
            temporary_eye_script.write_text(eye_source, encoding="utf-8")
            run_step("Eye-landmark extraction", temporary_eye_script, os.environ.copy(), box)
            if not eye_path.exists():
                raise RuntimeError(f"Eye-landmark CSV was not created: {eye_path.name}")
            progress.progress(50)
            box.success("Eye landmarks extracted.")

            st.subheader("Step 3/4 — Eye Contact & Gaze")
            box = st.empty()
            box.info("Calculating gaze direction...")
            env = os.environ.copy()
            env["COMMIO_INPUT_CSV"] = blend_path.relative_to(PROJECT_DIR).as_posix()
            env["COMMIO_EYE_LANDMARKS_CSV"] = eye_path.relative_to(PROJECT_DIR).as_posix()
            env["COMMIO_OUTPUT_CSV"] = gaze_path.relative_to(PROJECT_DIR).as_posix()
            run_step("Gaze analysis", GAZE_SCRIPT, env, box)
            if not gaze_path.exists():
                raise RuntimeError(f"Gaze-analysis CSV was not created: {gaze_path.name}")
            progress.progress(75)
            box.success("Eye-contact analysis finished.")

            st.subheader("Step 4/4 — Smile & Eyebrow Activity")
            box = st.empty()
            box.info("Calculating smile and eyebrow activity...")
            env = os.environ.copy()
            env["COMMIO_INPUT_CSV"] = blend_path.relative_to(PROJECT_DIR).as_posix()
            env["COMMIO_EXPRESSION_OUTPUT_CSV"] = activity_path.relative_to(PROJECT_DIR).as_posix()
            run_step("Facial-activity analysis", EXPRESSION_SCRIPT, env, box)
            if not activity_path.exists():
                raise RuntimeError(f"Facial-activity CSV was not created: {activity_path.name}")
            gaze = load_gaze(gaze_path)
            load_activity(activity_path, gaze)
            progress.progress(100)
            box.success("Smile and eyebrow analysis finished.")
            st.success("Integrated video analysis complete!")
            st.session_state["integrated_result"] = {
                "video": str(video_path),
                "gaze": str(gaze_path),
                "activity": str(activity_path),
            }
        except Exception as exc:
            st.error(str(exc))
        finally:
            if temporary_eye_script.exists():
                try:
                    temporary_eye_script.unlink()
                except OSError:
                    st.warning(f"Could not remove temporary script: {temporary_eye_script.name}")

with st.expander("Open an existing video and matching analysis CSVs"):
    videos = sorted(
        (path for path in VIDEO_DIR.glob("*") if path.suffix.lower() in VIDEO_EXTS)
    ) if VIDEO_DIR.exists() else []
    gaze_csvs = sorted(DATA_DIR.glob("*gaze*.csv")) if DATA_DIR.exists() else []
    activity_csvs = sorted(DATA_DIR.glob("*facial_activity*.csv")) if DATA_DIR.exists() else []
    if not videos or not gaze_csvs or not activity_csvs:
        st.caption("Needs a video, a gaze-analysis CSV, and a matching facial-activity CSV.")
    else:
        video_choice = st.selectbox("Video", videos, format_func=lambda path: path.name)
        gaze_choice = st.selectbox("Gaze CSV", gaze_csvs, format_func=lambda path: path.name)
        activity_choice = st.selectbox(
            "Facial-activity CSV",
            activity_csvs,
            format_func=lambda path: path.name,
        )
        if st.button("Open integrated result"):
            st.session_state["integrated_result"] = {
                "video": str(video_choice),
                "gaze": str(gaze_choice),
                "activity": str(activity_choice),
            }

result = st.session_state.get("integrated_result")
if result and all(Path(result[key]).exists() for key in ("video", "gaze", "activity")):
    try:
        render_results(result["video"], result["gaze"], result["activity"])
    except Exception as exc:
        st.error(str(exc))
