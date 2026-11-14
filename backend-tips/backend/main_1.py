"""
Main Orchestration Script
Runs the complete interview analysis pipeline
"""
import os
import sys
import json
import shutil
import uuid
import re
from pathlib import Path
from datetime import datetime
import argparse
from concurrent.futures import ThreadPoolExecutor
# Add src to path
project_root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(project_root / "backend"))
sys.path.insert(0, str(Path(__file__).parent / "src"))

from utils.env import load_project_env

load_project_env(project_root)

ASR_LANGUAGE = os.getenv("COMMIO_ASR_LANGUAGE", "").strip() or None

# Import stage modules properly
from stage0_timebase import timebase
from stage1_extraction import candidate_audio, candidate_video, interviewer_audio
from stage2_temporal import segmentation
from stage3_behavior import metrics

try:
    import soundfile as sf
except ImportError:
    sf = None


def get_next_run_number(results_dir: Path) -> int:
    """Get the next run number by checking existing result directories."""
    if not results_dir.exists():
        return 1
    
    existing = [d.name for d in results_dir.iterdir() if d.is_dir()]
    if not existing:
        return 1
    
    numbers = []
    for dirname in existing:
        try:
            num = int(dirname.split('-')[0])
            numbers.append(num)
        except:
            continue
    
    return max(numbers) + 1 if numbers else 1


def backup_output_dir(output_dir: Path, results_dir: Path) -> Path:
    """Create a backup of the output directory."""
    run_number = get_next_run_number(results_dir)
    run_uuid = str(uuid.uuid4())[:8]
    
    backup_name = f"{run_number:03d}-{run_uuid}"
    backup_path = results_dir / backup_name
    
    if output_dir.exists() and any(output_dir.iterdir()):
        print(f"Backing up output to: {backup_path}")
        shutil.copytree(output_dir, backup_path)
    else:
        print("Output directory empty, no backup needed")
    
    return backup_path


def clean_output_dir(output_dir: Path):
    """Remove all files from output directory."""
    if output_dir.exists():
        print(f"Cleaning output directory: {output_dir}")
        for item in output_dir.iterdir():
            if item.is_file():
                item.unlink()
            elif item.is_dir():
                shutil.rmtree(item)
    else:
        output_dir.mkdir(parents=True, exist_ok=True)
        print(f"Created output directory: {output_dir}")


def load_live_transcript(transcript_path: str) -> dict:
    """Load a transcript captured live by the interview client.

    A live session never has an interviewer audio track — the interviewer is a
    remote agent whose speech only exists as text in the browser. This file is
    that text, with session-relative timestamps, so the pipeline can build Q&A
    pairs from the conversation that actually happened instead of from silence.
    """
    with open(transcript_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    def clean(key: str) -> list:
        segments = []
        for seg in data.get(key) or []:
            text = (seg.get("text") or "").strip()
            if not text:
                continue
            start = float(seg.get("start_sec") or 0.0)
            end = float(seg.get("end_sec") or start)
            if end <= start:
                end = start + 1.0
            segments.append({
                "start_sec": round(start, 3),
                "end_sec": round(end, 3),
                "text": text,
                "words": []
            })
        return sorted(segments, key=lambda s: s["start_sec"])

    return {
        "dataset_id": data.get("dataset_id") or Path(transcript_path).stem,
        "interviewer": clean("interviewer"),
        "candidate": clean("candidate")
    }


def write_live_interviewer_transcript(output_dir, transcript: dict, source_file: str) -> None:
    """Write interviewer_transcript.json from the live transcript.

    This is the artifact stage 2 reads to find questions, so writing it here —
    instead of running Whisper over a silent track — is what gives the analysis
    real questions to score answers against.
    """
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    output = {
        "dataset_id": transcript["dataset_id"],
        "source_file": source_file,
        "transcription": {
            "language": "unknown",
            "language_probability": 0.0,
            "segments": transcript["interviewer"]
        }
    }

    out_file = out / "interviewer_transcript.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)

    print(f"Stage 1B (live transcript) complete: {out_file} — "
          f"{len(transcript['interviewer'])} questions")


def _is_silent_audio(path: str) -> bool:
    """Whether the interviewer track carries no speech at all.

    A live session has no interviewer audio track: the intake writes a 1 s
    silent placeholder so the pipeline has a file to read. An empty or
    missing track is equally silent — there is nothing in it to transcribe.
    A track that cannot be read is NOT assumed silent; Whisper gets to try
    it rather than silently dropping real interviewer speech.
    """
    audio = Path(path)
    if not audio.is_file() or audio.stat().st_size == 0:
        return True
    if sf is None:
        return False
    try:
        audio_data, _ = sf.read(path)
    except Exception:
        return False
    if len(audio_data) == 0:
        return True
    return bool(audio_data.max() < 0.01)


def choose_interviewer_source(
    live_transcript: dict | None, interviewer_audio_path: str
) -> str:
    """Pick where the interviewer's questions come from.

    A live interview that was recorded already has the interviewer's words
    as text — the session captured them while it ran. The transcript is
    therefore ALWAYS preferred over a Whisper pass over the interviewer
    audio, which for a live recording is a silent placeholder: running
    Whisper there would only re-derive what is already known. Only a
    recording whose interviewer was never captured as text AND whose audio
    track actually carries speech is transcribed.
    """
    if live_transcript and live_transcript.get("interviewer"):
        return "live_transcript"
    if _is_silent_audio(interviewer_audio_path):
        return "silent_placeholder"
    return "whisper"


def run_pipeline(candidate_video_path: str, candidate_audio_path: str, interviewer_audio_path: str, jd_path: str, transcript_path: str = None, output_dir: str = None):
    """Run the complete interview analysis pipeline."""
    
    # Setup directories
    project_root = Path(__file__).parent
    if output_dir is None:
        output_dir = project_root / "output"
    output_dir = Path(output_dir)
    results_dir = project_root / "results"
    
    results_dir.mkdir(parents=True, exist_ok=True)
    
    print("="*80)
    print("INTERVIEW ANALYSIS PIPELINE")
    print("="*80)
    print(f"Job Description: {jd_path}")
    print(f"Candidate Video: {candidate_video_path}")
    print(f"Candidate Audio: {candidate_audio_path}")
    print(f"Interviewer Audio: {interviewer_audio_path}")
    print(f"Output Dir: {output_dir}")
    if transcript_path:
        print(f"Live Transcript: {transcript_path}")
    print("="*80)

    # Step 1: Backup existing output (only for the default shared dir)
    print("\n[STEP 1] Backing up previous output...")
    backup_path = backup_output_dir(output_dir, results_dir)
    
    # Step 2: Clean output directory
    print("\n[STEP 2] Cleaning output directory...")
    clean_output_dir(output_dir)
    
    # Step 3: Run Stage 0 - Timebase (uses the provided file paths directly)
    print("\n[STAGE 0] Extracting canonical timebase...")
    
    # Extract dataset_id from filename
    video_name = Path(candidate_video_path).name
    match = re.match(r'^(\d+)_', video_name)
    dataset_id = match.group(1) if match else "unknown"
    
    # Create copies in a temp location for stage 0 (Windows doesn't support symlinks without elevation)
    temp_dir = project_root / "temp_input"
    temp_dir.mkdir(exist_ok=True)
    
    # Create properly named files
    temp_video = temp_dir / f"{dataset_id}_candidate_video.mp4"
    temp_cand_audio = temp_dir / f"{dataset_id}_candidate_audio.wav"
    temp_int_audio = temp_dir / f"{dataset_id}_interviewer_audio.wav"
    
    # Remove old files if they exist
    for f in [temp_video, temp_cand_audio, temp_int_audio]:
        if f.exists() or f.is_symlink():
            f.unlink()
    
    # Create new copies (shutil.copy2 preserves metadata, works cross-platform)
    shutil.copy2(Path(candidate_video_path).resolve(), temp_video)
    shutil.copy2(Path(candidate_audio_path).resolve(), temp_cand_audio)
    shutil.copy2(Path(interviewer_audio_path).resolve(), temp_int_audio)
    
    timeline = timebase.run(str(temp_dir), str(output_dir), dataset_id)
    print(f"  Duration: {timeline['video']['duration_sec']:.2f}s")
    print(f"  FPS: {timeline['video']['fps']:.2f}")
    
    # Step 4: Run Stage 1A - Candidate Audio (DIRECT PATH)
    print("\n[STAGE 1A] Processing candidate audio...")
    live_transcript = load_live_transcript(transcript_path) if transcript_path else None
    live_candidate_segments = live_transcript["candidate"] if live_transcript else None

    # The librosa RMS/pitch features and WebRTC VAD segmentation are cheap and
    # independent of the transcript, so they run first. The Whisper
    # transcription is the slow step: it overlaps with stage 1C's face
    # detection in a thread pool instead of blocking the whole pipeline.
    audio_features = candidate_audio.extract_features_and_vad(
        candidate_audio_path,
        str(output_dir),
        timeline,
        live_segments=live_candidate_segments,
    )

    # Step 5: Run Stage 1B - Interviewer Audio (DIRECT PATH)
    print("\n[STAGE 1B] Processing interviewer audio...")
    # Transcript-first: a live interview that was recorded already holds
    # the interviewer's questions as text, so Whisper only ever runs on
    # a real interviewer track that was never captured as text.
    interviewer_source = choose_interviewer_source(
        live_transcript, interviewer_audio_path
    )
    if interviewer_source == "whisper":
        interviewer_audio.run(interviewer_audio_path, str(output_dir), language=ASR_LANGUAGE)
    else:
        print(f"Interviewer transcript source: {interviewer_source}; "
              "skipping interviewer Whisper")
        interviewer_doc = (
            live_transcript
            if interviewer_source == "live_transcript"
            else {"dataset_id": dataset_id, "interviewer": []}
        )
        write_live_interviewer_transcript(
            output_dir, interviewer_doc, transcript_path or ""
        )

    # Step 6: Run Stage 1C - Candidate Video (DIRECT PATH) in parallel with
    # the candidate-track Whisper transcription. Stage 1C only reads the video
    # (OpenCV face detection); it never touches the transcript, so the two can
    # share a thread pool without contending for state.
    print("\n[STAGE 1C] Processing candidate video (parallel with ASR)...")
    if audio_features["transcription"] is not None:
        candidate_video.run(candidate_video_path, str(output_dir), timeline)
        candidate_transcription = audio_features["transcription"]
    else:
        with ThreadPoolExecutor(max_workers=2) as pool:
            video_future = pool.submit(
                candidate_video.run, candidate_video_path, str(output_dir), timeline
            )
            asr_future = pool.submit(
                candidate_audio.transcribe, str(audio_features["source_file"]), ASR_LANGUAGE
            )
            candidate_transcription = asr_future.result()
            video_future.result()

    audio_features["transcription"] = candidate_transcription
    output_file = Path(output_dir) / "candidate_audio_raw.json"
    with open(output_file, 'w') as f:
        json.dump(audio_features, f, indent=2)
    
    # Step 7: Run Stage 2 - Temporal Segmentation
    print("\n[STAGE 2] Building temporal segments and Q&A pairs...")
    segmentation.run(str(output_dir))
    
    # Step 8: Run Stage 3 - Behavioral Metrics
    print("\n[STAGE 3] Computing behavioral metrics...")
    metrics.run(str(output_dir))
    
    # Step 9: Run Stage 4+5 - Combined Scoring & Verdict
    print("\n[STAGE 4+5] Running LLM-driven scoring and verdict...")
    # Import combined scoring dynamically
    combined_scoring_path = project_root / "src" / "stage4+5" / "4+5.py"
    spec = __import__('importlib.util').util.spec_from_file_location("combined_scoring", combined_scoring_path)
    combined_scoring = __import__('importlib.util').util.module_from_spec(spec)
    spec.loader.exec_module(combined_scoring)
    combined_scoring.run(str(output_dir), jd_path)
    
    # Cleanup temp directory
    shutil.rmtree(temp_dir)
    
    # Summary
    print("\n" + "="*80)
    print("PIPELINE COMPLETE!")
    print("="*80)
    print(f"Results saved to: {output_dir}")
    if backup_path and backup_path.exists():
        print(f"Previous results backed up to: {backup_path}")
    print("\nOutput files:")
    for file in sorted(output_dir.glob("*.json")):
        print(f"  - {file.name}")
    print("="*80)


def main():
    parser = argparse.ArgumentParser(
        description="Run complete interview analysis pipeline",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Example:
  python main.py \\
    --video ./trans/1_candidate_video.mp4 \\
    --candidate-audio ./trans/1_candidate_audio.wav \\
    --interviewer-audio ./trans/1_interviewer_audio.wav \\
    --jd ./jd/system_architect.md
        """
    )
    
    parser.add_argument(
        "--video",
        required=True,
        help="Path to candidate video file (.mp4)"
    )
    parser.add_argument(
        "--candidate-audio",
        required=True,
        help="Path to candidate audio file (.wav)"
    )
    parser.add_argument(
        "--interviewer-audio",
        required=True,
        help="Path to interviewer audio file (.wav)"
    )
    parser.add_argument(
        "--jd",
        required=True,
        help="Path to job description file (.md or .txt)"
    )

    parser.add_argument(
        "--transcript",
        default=None,
        help=(
            "Optional JSON transcript of the live session "
            '({"interviewer": [...], "candidate": [...]}, each entry with '
            "start_sec/end_sec/text). When given, the interviewer's questions "
            "come from this text instead of transcribing the interviewer audio."
        )
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help=(
            "Directory to write TIPS outputs into. Defaults to backend/output. "
            "Passing a per-session directory keeps concurrent analyses from "
            "clobbering each other's artifacts."
        )
    )
    
    args = parser.parse_args()
    
    # Validate input files exist
    for path_arg, path_val in [
        ("video", args.video),
        ("candidate-audio", args.candidate_audio),
        ("interviewer-audio", args.interviewer_audio),
        ("jd", args.jd)
    ]:
        if not Path(path_val).exists():
            print(f"ERROR: {path_arg} file not found: {path_val}")
            sys.exit(1)

    if args.transcript and not Path(args.transcript).exists():
        print(f"ERROR: transcript file not found: {args.transcript}")
        sys.exit(1)
    
    # Run pipeline
    try:
        run_pipeline(
            args.video,
            args.candidate_audio,
            args.interviewer_audio,
            args.jd,
            args.transcript,
            args.output_dir,
        )
    except Exception as e:
        print(f"\n{'='*80}")
        print("PIPELINE FAILED!")
        print(f"{'='*80}")
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
