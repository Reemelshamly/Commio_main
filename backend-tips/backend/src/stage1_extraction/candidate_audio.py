"""
Stage 1A: Candidate Audio Feature Extraction (DIRECT PATH VERSION)
"""
import json
import threading
from pathlib import Path
import librosa
import numpy as np
from faster_whisper import WhisperModel

try:
    import webrtcvad
except ImportError:
    webrtcvad = None

# ─── Cached Whisper model ───────────────────────────────────────────────────
#
# WhisperModel construction reads the CTranslate2 weights from disk and warms
# up the decoder graph — ~10-30s on CPU. Constructing it inside ``transcribe``
# meant every interview paid that cost twice (candidate + interviewer tracks)
# even for a 30-second recording. A module-level singleton loads the model
# once per process and reuses it for every subsequent call.
#
# The process must be long-lived for this to help across interviews, which is
# why the TIPS pipeline is now served by ``server.py`` rather than spawned per
# run. Within a single run the singleton still collapses the duplicate load.
#
# The model is not safe for concurrent ``transcribe()`` calls; the server
# serializes requests in a worker thread, so no lock is needed at the call
# site. The double-checked lock below guards first-load only.
_WHISPER_MODEL: WhisperModel | None = None
_WHISPER_LOCK = threading.Lock()


def get_whisper_model(
    model_name: str = "small",
    device: str = "cpu",
    compute_type: str = "int8",
    cpu_threads: int = 0,
) -> WhisperModel:
    """Return a process-wide WhisperModel, loading it on first use."""
    global _WHISPER_MODEL
    if _WHISPER_MODEL is None:
        with _WHISPER_LOCK:
            if _WHISPER_MODEL is None:
                print(f"Loading Whisper model '{model_name}' on {device} ({compute_type})...")
                if device == "cpu" and cpu_threads:
                    _WHISPER_MODEL = WhisperModel(
                        model_name,
                        device=device,
                        compute_type=compute_type,
                        cpu_threads=cpu_threads,
                    )
                else:
                    _WHISPER_MODEL = WhisperModel(
                        model_name,
                        device=device,
                        compute_type=compute_type,
                    )
                print("Whisper model loaded.")
    return _WHISPER_MODEL

def extract_features(audio_path: str, sample_rate: int = 16000) -> dict:
    """Extract low-level audio features."""
    y, sr = librosa.load(audio_path, sr=sample_rate)
    
    features = []
    frame_length = int(0.025 * sample_rate)
    hop_length = int(0.010 * sample_rate)
    
    rms = librosa.feature.rms(y=y, frame_length=frame_length, hop_length=hop_length)[0]
    pitches, magnitudes = librosa.piptrack(y=y, sr=sr, hop_length=hop_length)
    
    for i in range(0, len(rms), 10):
        if i >= len(rms):
            break
        timestamp = i * hop_length / sample_rate
        
        pitch_values = pitches[:, i]
        pitch = pitch_values[pitch_values > 0].mean() if np.any(pitch_values > 0) else 0
        
        features.append({
            "frame_idx": i,
            "timestamp_sec": round(timestamp, 3),
            "rms_energy": round(float(rms[i]), 4),
            "pitch_hz": round(float(pitch), 2) if pitch > 0 else 0
        })
    
    return features

def voice_activity_detection(audio_path: str, sample_rate: int = 16000) -> list:
    """Detect voice activity using webrtcvad."""
    if webrtcvad is None:
        print("  webrtcvad not installed, skipping VAD segmentation")
        return []

    vad = webrtcvad.Vad(2)
    
    y, sr = librosa.load(audio_path, sr=sample_rate)
    y_int16 = (y * 32767).astype(np.int16)
    
    frame_duration_ms = 30
    frame_samples = int(sample_rate * frame_duration_ms / 1000)
    
    segments = []
    is_speaking = False
    segment_start = 0
    
    for i in range(0, len(y_int16), frame_samples):
        frame = y_int16[i:i + frame_samples]
        if len(frame) < frame_samples:
            break
        
        try:
            is_speech = vad.is_speech(frame.tobytes(), sample_rate)
        except:
            is_speech = False
        
        timestamp = i / sample_rate
        
        if is_speech and not is_speaking:
            segment_start = timestamp
            is_speaking = True
        elif not is_speech and is_speaking:
            segments.append({
                "start_sec": round(segment_start, 3),
                "end_sec": round(timestamp, 3),
                "type": "speaking"
            })
            is_speaking = False
    
    if is_speaking:
        segments.append({
            "start_sec": round(segment_start, 3),
            "end_sec": round(len(y_int16) / sample_rate, 3),
            "type": "speaking"
        })
    
    return segments

def split_long_segments(segments, min_gap=1.5):
    """Split segments at any gap >= min_gap seconds between words."""
    result = []
    
    for seg in segments:
        words = seg.get("words", [])
        
        if len(words) <= 1:
            result.append(seg)
            continue
        
        current_chunk_start = words[0]["start_sec"]
        current_chunk_words = []
        
        for i, word in enumerate(words):
            current_chunk_words.append(word)
            
            if i + 1 < len(words):
                gap = words[i + 1]["start_sec"] - word["end_sec"]
                
                if gap >= min_gap:
                    result.append({
                        "start_sec": round(current_chunk_start, 3),
                        "end_sec": round(word["end_sec"], 3),
                        "text": "".join(w["word"] for w in current_chunk_words).strip(),
                        "words": current_chunk_words
                    })
                    current_chunk_start = words[i + 1]["start_sec"]
                    current_chunk_words = []
        
        if current_chunk_words:
            result.append({
                "start_sec": round(current_chunk_start, 3),
                "end_sec": round(words[-1]["end_sec"], 3),
                "text": "".join(w["word"] for w in current_chunk_words).strip(),
                "words": current_chunk_words
            })
    
    return result

def transcribe(
    audio_path: str,
    language: str | None = None,
    device: str = "cpu",
    compute_type: str = "int8",
) -> dict:
    """Transcribe audio with enhanced sensitivity and better segmentation."""
    model = get_whisper_model(device=device, compute_type=compute_type)
    
    print("Transcribing...")
    transcribe_kwargs = dict(
        word_timestamps=True,
        vad_filter=True,
        vad_parameters=dict(
            min_silence_duration_ms=700,
            speech_pad_ms=200
        ),
        condition_on_previous_text=False,
        compression_ratio_threshold=2.0,
        log_prob_threshold=-0.8,
        no_speech_threshold=0.5,
        initial_prompt="This is an interview response with clear pauses between sentences.",
    )
    if language:
        transcribe_kwargs["language"] = language
    segments, info = model.transcribe(audio_path, **transcribe_kwargs)
    
    raw_segments = []
    for seg in segments:
        raw_segments.append({
            "start_sec": round(seg.start, 3),
            "end_sec": round(seg.end, 3),
            "text": seg.text.strip(),
            "words": [
                {
                    "word": w.word,
                    "start_sec": round(w.start, 3),
                    "end_sec": round(w.end, 3),
                    "probability": w.probability
                }
                for w in (seg.words or [])
            ]
        })
    
    final_segments = split_long_segments(raw_segments, min_gap=1.5)
    
    result = {
        "language": info.language if hasattr(info, 'language') else "unknown",
        "language_probability": info.language_probability if hasattr(info, 'language_probability') else 0,
        "segments": final_segments
    }
    
    return result

def extract_features_and_vad(
    candidate_audio_path: str,
    output_dir: str,
    timeline: dict,
    live_segments: list | None = None,
) -> dict:
    """Run the librosa RMS/pitch features and WebRTC VAD segmentation.

    These are cheap and independent of the transcript, so they run before the
    slow Whisper transcription. The returned dict carries the features, the VAD
    segments, and the transcription placeholder to be filled in by the caller
    (either from a captured live transcript or from a worker that runs
    ``transcribe()`` in parallel with stage 1C).
    """
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    candidate_audio = Path(candidate_audio_path)

    if not candidate_audio.exists():
        raise FileNotFoundError(f"Candidate audio not found: {candidate_audio}")

    print(f"Processing: {candidate_audio}")

    sample_rate = timeline["audio"]["candidate"]["sample_rate"]

    print("Extracting features...")
    features = extract_features(str(candidate_audio), sample_rate)

    print("Running VAD...")
    vad_segments = voice_activity_detection(str(candidate_audio), sample_rate)

    if live_segments:
        print("Using captured live transcript; skipping redundant Whisper transcription...")
        transcription = {
            "language": "unknown",
            "language_probability": 0.0,
            "segments": live_segments,
        }
    else:
        # The caller is responsible for transcribing; see ``run()`` for the
        # synchronous path and the orchestrator for the parallel path.
        transcription = None

    output = {
        "dataset_id": candidate_audio.stem.split('_')[0],
        "source_file": str(candidate_audio),
        "sample_rate": sample_rate,
        "features": features,
        "vad_segments": vad_segments,
        "transcription": transcription,
    }

    output_file = output_path / "candidate_audio_raw.json"
    with open(output_file, 'w') as f:
        json.dump(output, f, indent=2)

    print(f"Stage 1A features+VAD complete: {output_file}")
    return output


def run(
    candidate_audio_path: str,
    output_dir: str,
    timeline: dict,
    live_segments: list | None = None,
    transcription: dict | None = None,
    language: str | None = None,
) -> dict:
    """Execute Stage 1A: Candidate Audio Extraction (DIRECT PATH).

    The librosa RMS/pitch features and the WebRTC VAD segmentation are cheap
    and independent of the transcript, so they run first. The Whisper
    transcription is the slow step: callers that want to overlap it with stage
    1C's face detection can pass a precomputed ``transcription`` (or run
    ``transcribe()`` themselves in a worker) and skip it here.
    """
    output = extract_features_and_vad(
        candidate_audio_path, output_dir, timeline, live_segments
    )
    if output["transcription"] is None:
        if transcription is None:
            print("Transcribing...")
            transcription = transcribe(str(output["source_file"]), language=language)
        output["transcription"] = transcription
        output_file = Path(output_dir) / "candidate_audio_raw.json"
        with open(output_file, 'w') as f:
            json.dump(output, f, indent=2)
    print(f"Stage 1A complete: {output_dir}/candidate_audio_raw.json")
    return output
