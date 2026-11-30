import os
import sys
import json
import shutil
import uuid
import re
import time
import ctypes
import ctypes.util
import logging
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List

project_root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(project_root / "backend"))
sys.path.insert(0, str(Path(__file__).parent / "src"))

from utils.env import load_project_env

load_project_env(project_root)
logger = logging.getLogger("tips_pipeline")

ASR_LANGUAGE = os.getenv("COMMIO_ASR_LANGUAGE", "").strip() or None

TIPS_MODEL_NAME = os.getenv("TIPS_MODEL_NAME", "small")
TIPS_DEVICE = os.getenv("TIPS_DEVICE", "cuda")
TIPS_COMPUTE_TYPE = os.getenv("TIPS_COMPUTE_TYPE", "").strip()
TIPS_CPU_THREADS = int(os.getenv("TIPS_CPU_THREADS", "0")) or min(8, os.cpu_count() or 4)
TIPS_PORT = int(os.getenv("TIPS_PORT", "8002"))

from stage1_extraction import candidate_audio
from stage1_extraction import candidate_video, interviewer_audio
from stage2_temporal import segmentation
from stage3_behavior import metrics

app = FastAPI(title="TIPS Pipeline API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
_executor = ThreadPoolExecutor(max_workers=1)


@contextmanager
def timed_stage(label: str):
    started = time.perf_counter()
    try:
        yield
    finally:
        elapsed = time.perf_counter() - started
        print(f"[TIMING] {label}: {elapsed:.3f}s", flush=True)


def _load_on_device(model_name: str, device: str, compute_type: str):
    if device == "cpu":
        return candidate_audio.get_whisper_model(
            model_name,
            device=device,
            compute_type=compute_type or "int8",
            cpu_threads=TIPS_CPU_THREADS,
        )
    return candidate_audio.get_whisper_model(
        model_name,
        device=device,
        compute_type=compute_type or "float16",
    )


def _cuda_runtime_available() -> bool:
    if os.name != "nt":
        return True
    required_dlls = (
        "cudnn_ops64_9.dll",
        "cudnn_cnn64_9.dll",
        "cublas64_12.dll",
    )
    package_dirs: list[Path] = []
    try:
        import site

        site_packages = [site.getusersitepackages(), *site.getsitepackages()]
        package_dirs = [
            Path(site_package) / "nvidia" / package / "bin"
            for site_package in site_packages
            for package in ("cudnn", "cublas", "cuda_runtime")
        ]
    except (AttributeError, OSError):
        package_dirs = []

    for dll_name in required_dlls:
        candidates = [Path(dll_name), *(directory / dll_name for directory in package_dirs)]
        for dll_path in candidates:
            try:
                ctypes.WinDLL(str(dll_path))
                break
            except OSError:
                continue
        else:
            print(
                "CUDA detected, but required cuDNN 9/cuBLAS 12 DLLs are unavailable; "
                "using CPU. Install the matching NVIDIA CUDA libraries or set "
                "TIPS_DEVICE=cuda after fixing the CUDA runtime."
            )
            return False

    return True


def _select_device() -> tuple[str, str]:
    requested = TIPS_DEVICE.strip().lower() or "auto"
    compute_type = TIPS_COMPUTE_TYPE

    if requested in {"cuda", "gpu"}:
        if not _cuda_runtime_available():
            return "cpu", compute_type or "int8"
        chosen = compute_type or "float16"
        return "cuda", chosen

    if requested == "cpu":
        return "cpu", compute_type or "int8"

    if requested == "auto":
        print("TIPS_DEVICE=auto; using CPU. Set TIPS_DEVICE=cuda only after validating cuDNN.")
        return "cpu", compute_type or "int8"

    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() > 0 and _cuda_runtime_available():
            chosen = compute_type or "float16"
            try:
                _load_on_device(TIPS_MODEL_NAME, "cuda", chosen)
                return "cuda", chosen
            except Exception as error:
                print(
                    f"CUDA present but model could not load on GPU "
                    f"({type(error).__name__}); using CPU. Install cuDNN 9 with "
                    f'"pip install nvidia-cudnn-cu12" to enable the GPU.'
                )
    except ImportError:
        pass

    return "cpu", compute_type or "int8"


@app.on_event("startup")
def warmup_whisper():
    global _TIPS_DEVICE, _TIPS_COMPUTE_TYPE
    started = time.time()
    _TIPS_DEVICE, _TIPS_COMPUTE_TYPE = _select_device()
    print(
        f"Loading Whisper model '{TIPS_MODEL_NAME}' on {_TIPS_DEVICE} "
        f"({_TIPS_COMPUTE_TYPE})..."
    )
    _load_on_device(TIPS_MODEL_NAME, _TIPS_DEVICE, _TIPS_COMPUTE_TYPE)
    print(f"Whisper model loaded in {time.time() - started:.1f}s")
    if _TIPS_DEVICE == "cpu":
        print(
            f"Running on CPU with {TIPS_CPU_THREADS} threads. A CUDA GPU would be faster. "
            f'Set TIPS_DEVICE=cuda and install cuDNN 9 to enable it.'
        )


class PipelineRequest(BaseModel):
    candidate_video_path: str
    candidate_audio_path: str
    interviewer_audio_path: str
    jd_path: str
    transcript_path: Optional[str] = None
    output_dir: Optional[str] = None


def get_next_run_number(results_dir: Path) -> int:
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


def write_detected_questions_transcript(
    output_dir: str,
    candidate_transcription: dict,
    source_file: str,
    language: str | None = None,
    device: str = "cpu",
    compute_type: str = "int8",
) -> None:
    """Write question turns detected from a mixed uploaded recording."""
    questions = interviewer_audio.detect_questions_from_mixed_transcript(
        candidate_transcription
    )
    source_transcription = candidate_transcription
    if not questions:
        # A mixed track can cause the answer-focused pass to suppress a
        # quieter interviewer. Retry with a question-focused prompt before
        # concluding that the recording contains no questions.
        source_transcription = interviewer_audio.transcribe(
            source_file,
            language=language,
            device=device,
            compute_type=compute_type,
            initial_prompt=(
                "This is an interviewer's question track. Transcribe every "
                "question exactly, including what, why, how, can, could, "
                "would, and tell me questions."
            ),
        )
        questions = interviewer_audio.detect_questions_from_mixed_transcript(
            source_transcription
        )
    output = {
        "dataset_id": Path(source_file).stem.split("_")[0],
        "source_file": source_file,
        "speaker_detection": {
            "mode": "mixed_audio_question_detection",
            "description": (
                "The uploaded recording contained a mixed speaker track; "
                "question turns were detected from word timestamps and "
                "question-language patterns."
            ),
            "question_count": len(questions),
        },
        "transcription": {
            "language": source_transcription.get("language", "unknown"),
            "language_probability": source_transcription.get(
                "language_probability", 0.0
            ),
            "segments": questions,
        },
    }
    out_file = Path(output_dir) / "interviewer_transcript.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    print(
        f"Stage 1B (mixed-speaker question detection) complete: {out_file} — "
        f"{len(questions)} questions"
    )


def _is_silent_audio(path: str) -> bool:
    audio = Path(path)
    if not audio.is_file() or audio.stat().st_size == 0:
        return True
    try:
        import soundfile as sf
        audio_data, _ = sf.read(path)
        if len(audio_data) == 0:
            return True
        return bool(audio_data.max() < 0.01)
    except Exception:
        return False


def choose_interviewer_source(
    live_transcript: dict | None, interviewer_audio_path: str
) -> str:
    if live_transcript and live_transcript.get("interviewer"):
        return "live_transcript"
    if _is_silent_audio(interviewer_audio_path):
        return "silent_placeholder"
    return "whisper"


def run_pipeline(
    candidate_video_path: str,
    candidate_audio_path: str,
    interviewer_audio_path: str,
    jd_path: str,
    transcript_path: str = None,
    output_dir: str = None,
):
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

    with timed_stage("STEP 1 - backup previous output"):
        print("\n[STEP 1] Backing up previous output...")
        backup_path = backup_output_dir(output_dir, results_dir)

    with timed_stage("STEP 2 - clean output directory"):
        print("\n[STEP 2] Cleaning output directory...")
        clean_output_dir(output_dir)

    with timed_stage("STAGE 0 - canonical timebase"):
        print("\n[STAGE 0] Extracting canonical timebase...")
        video_name = Path(candidate_video_path).name
        match = re.match(r'^(\d+)_', video_name)
        dataset_id = match.group(1) if match else "unknown"

        temp_dir = project_root / "temp_input"
        temp_dir.mkdir(exist_ok=True)

        temp_video = temp_dir / f"{dataset_id}_candidate_video.mp4"
        temp_cand_audio = temp_dir / f"{dataset_id}_candidate_audio.wav"
        temp_int_audio = temp_dir / f"{dataset_id}_interviewer_audio.wav"

        for f in [temp_video, temp_cand_audio, temp_int_audio]:
            if f.exists() or f.is_symlink():
                f.unlink()

        shutil.copy2(Path(candidate_video_path).resolve(), temp_video)
        shutil.copy2(Path(candidate_audio_path).resolve(), temp_cand_audio)
        shutil.copy2(Path(interviewer_audio_path).resolve(), temp_int_audio)

        from stage0_timebase import timebase
        timeline = timebase.run(str(temp_dir), str(output_dir), dataset_id)
        print(f"  Duration: {timeline['video']['duration_sec']:.2f}s")
        print(f"  FPS: {timeline['video']['fps']:.2f}")

    with timed_stage("STAGE 1A - candidate audio"):
        print("\n[STAGE 1A] Processing candidate audio...")
        live_transcript = load_live_transcript(transcript_path) if transcript_path else None
        live_candidate_segments = live_transcript["candidate"] if live_transcript else None

        audio_features = candidate_audio.extract_features_and_vad(
            candidate_audio_path,
            str(output_dir),
            timeline,
            live_segments=live_candidate_segments,
        )

    with timed_stage("STAGE 1B - interviewer audio"):
        print("\n[STAGE 1B] Processing interviewer audio...")
        interviewer_source = choose_interviewer_source(
            live_transcript, interviewer_audio_path
        )
        if interviewer_source == "whisper":
            interviewer_audio.run(
                interviewer_audio_path,
                str(output_dir),
                language=ASR_LANGUAGE,
                device=_TIPS_DEVICE,
                compute_type=_TIPS_COMPUTE_TYPE,
            )
        else:
            print(f"Interviewer transcript source: {interviewer_source}; skipping interviewer Whisper")
            if interviewer_source == "live_transcript":
                write_live_interviewer_transcript(
                    output_dir, live_transcript, transcript_path or ""
                )

    with timed_stage("STAGE 1C - candidate video and ASR"):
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
                    candidate_audio.transcribe,
                    str(audio_features["source_file"]),
                    ASR_LANGUAGE,
                    _TIPS_DEVICE,
                    _TIPS_COMPUTE_TYPE,
                )
                candidate_transcription = asr_future.result()
                video_future.result()

        audio_features["transcription"] = candidate_transcription
        output_file = Path(output_dir) / "candidate_audio_raw.json"
        with open(output_file, 'w') as f:
            json.dump(audio_features, f, indent=2)
        if interviewer_source == "silent_placeholder":
            write_detected_questions_transcript(
                output_dir,
                candidate_transcription,
                str(audio_features["source_file"]),
                language=ASR_LANGUAGE,
                device=_TIPS_DEVICE,
                compute_type=_TIPS_COMPUTE_TYPE,
            )

    with timed_stage("STAGE 2 - temporal segments and Q&A pairs"):
        print("\n[STAGE 2] Building temporal segments and Q&A pairs...")
        segmentation.run(str(output_dir))

    with timed_stage("STAGE 3 - behavioral metrics"):
        print("\n[STAGE 3] Computing behavioral metrics...")
        metrics.run(str(output_dir))

    # Facial analysis (gaze, blendshapes, expressions) on the recorded interview
    try:
        print("\n[FACIAL-ANALYSIS] Starting on candidate video...")
        fa_dir = project_root.parent / "facial_analysis"
        video = Path(candidate_video_path)
        env = os.environ.copy()
        env["COMMIO_VIDEO_PATH"] = str(video)
        out_blend = video.with_suffix(".blendshapes.csv")
        env["COMMIO_OUTPUT_CSV"] = str(out_blend)
        import subprocess as _sp
        _sp.run([sys.executable, str(fa_dir / "extract_blendshapes.py")], check=True, timeout=600, env=env, cwd=str(fa_dir))
        # expressions
        env2 = os.environ.copy()
        env2["COMMIO_INPUT_CSV"] = str(out_blend)
        out_expr = video.with_suffix(".facial_activity.csv")
        env2["COMMIO_EXPRESSION_OUTPUT_CSV"] = str(out_expr)
        _sp.run([sys.executable, str(fa_dir / "facial_expression_analysis.py")], check=True, timeout=600, env=env2, cwd=str(fa_dir))
        # gaze
        env3 = os.environ.copy()
        env3["COMMIO_INPUT_CSV"] = str(out_blend)
        out_gaze = video.with_suffix(".gaze.csv")
        env3["COMMIO_OUTPUT_CSV"] = str(out_gaze)
        _sp.run([sys.executable, str(fa_dir / "gaze_analysis_yaw_compensation_experiment.py")], check=True, timeout=600, env=env3, cwd=str(fa_dir))
        print(f"[FACIAL-ANALYSIS] done: blendshapes={out_blend.name}, activity={out_expr.name}, gaze={out_gaze.name}")
    except Exception as exc:
        print(f"[FACIAL-ANALYSIS] failed: {exc}")

    with timed_stage("STAGE 4+5 - LLM scoring and verdict"):
        print("\n[STAGE 4+5] Running LLM-driven scoring and verdict...")
        combined_scoring_path = project_root / "src" / "stage4+5" / "4+5.py"
        spec = __import__('importlib.util').util.spec_from_file_location("combined_scoring", combined_scoring_path)
        combined_scoring = __import__('importlib.util').util.module_from_spec(spec)
        spec.loader.exec_module(combined_scoring)
        combined_scoring.run(str(output_dir), jd_path)

    with timed_stage("cleanup - temporary input"):
        shutil.rmtree(temp_dir)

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


@app.get("/health")
def health():
    return {
        "status": "ok",
        "model": TIPS_MODEL_NAME,
        "device": globals().get("_TIPS_DEVICE", "unknown"),
        "compute_type": globals().get("_TIPS_COMPUTE_TYPE", "unknown"),
        "ready": True,
    }


@app.post("/run-pipeline")
def run_pipeline_endpoint(req: PipelineRequest):
    for path_val in [
        req.candidate_video_path,
        req.candidate_audio_path,
        req.interviewer_audio_path,
        req.jd_path,
    ]:
        if not Path(path_val).exists():
            raise HTTPException(status_code=400, detail=f"File not found: {path_val}")
    if req.transcript_path and not Path(req.transcript_path).exists():
        raise HTTPException(status_code=400, detail=f"Transcript not found: {req.transcript_path}")

    output_dir = Path(req.output_dir) if req.output_dir else Path(__file__).parent / "output"
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        future = _executor.submit(
            run_pipeline,
            req.candidate_video_path,
            req.candidate_audio_path,
            req.interviewer_audio_path,
            req.jd_path,
            req.transcript_path,
            str(output_dir),
        )
        future.result()
    except Exception as e:
        logger.exception(
            "TIPS pipeline failed for candidate video %s",
            req.candidate_video_path,
        )
        raise HTTPException(status_code=500, detail=str(e))

    files = sorted(str(p.name) for p in output_dir.glob("*.json"))
    return {
        "output_dir": str(output_dir),
        "files": files,
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=TIPS_PORT)
