#!/usr/bin/env python3
"""Benchmark Commio's three ASR engines."""

from __future__ import annotations

import argparse
import gc
import json
import subprocess
import sys
import time
import unicodedata
from pathlib import Path
from statistics import mean
from typing import Dict, Iterable, List

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from agents.speech_processor import (  # noqa: E402
    analyze_candidate_audio,
    reset_commio_ct2_engine,
    reset_speech_processor,
)
from utils.audio_utils import cleanup_prepared_audio, load_audio_array, prepare_audio  # noqa: E402


AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".webm"}


def normalize_text(text: str) -> str:
    text = text.casefold()
    text = "".join(
        char for char in unicodedata.normalize("NFD", text)
        if unicodedata.category(char) != "Mn"
    )
    text = text.replace("\u0640", "")
    text = text.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه"}))
    return "".join(char for char in text if char.isalnum() or char.isspace()).strip()


def levenshtein(reference: List[str], hypothesis: List[str]) -> int:
    previous = list(range(len(hypothesis) + 1))
    for i, ref_word in enumerate(reference, 1):
        current = [i]
        for j, hyp_word in enumerate(hypothesis, 1):
            current.append(
                min(
                    current[-1] + 1,
                    previous[j] + 1,
                    previous[j - 1] + (ref_word != hyp_word),
                )
            )
        previous = current
    return previous[-1]


def wer_cer(reference: str, hypothesis: str) -> tuple[float, float]:
    reference = normalize_text(reference)
    hypothesis = normalize_text(hypothesis)
    try:
        import jiwer

        return float(jiwer.wer(reference, hypothesis)), float(
            jiwer.cer(reference, hypothesis)
        )
    except ImportError:
        ref_words = reference.split()
        hyp_words = hypothesis.split()
        word_distance = levenshtein(ref_words, hyp_words)
        wer = word_distance / len(ref_words) if ref_words else (0.0 if not hyp_words else 1.0)

        ref_chars = list(reference.replace(" ", ""))
        hyp_chars = list(hypothesis.replace(" ", ""))
        cer_distance = levenshtein(ref_chars, hyp_chars)
        cer = cer_distance / len(ref_chars) if ref_chars else (0.0 if not hyp_chars else 1.0)
        return wer, cer


def audio_duration(source: Path) -> float:
    prepared = None
    try:
        prepared = prepare_audio(source)
        samples = load_audio_array(prepared)
        return float(len(samples) / 16000)
    finally:
        if prepared is not None:
            cleanup_prepared_audio(prepared)


def nvidia_smi_memory() -> float:
    try:
        output = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=memory.used",
                "--format=csv,noheader,nounits",
            ],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
        values = [float(line.strip()) for line in output.splitlines() if line.strip()]
        return max(values) if values else 0.0
    except Exception:
        return 0.0


def reset_memory() -> None:
    reset_speech_processor()
    reset_commio_ct2_engine()
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.reset_peak_memory_stats()
            torch.cuda.empty_cache()
    except Exception:
        pass


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audio-dir", required=True)
    parser.add_argument("--references-dir")
    parser.add_argument(
        "--engines",
        default="whisper,faster-whisper,faster-whisper-commio",
    )
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--output", default="benchmark_results.json")
    args = parser.parse_args()

    audio_dir = Path(args.audio_dir)
    references_dir = Path(args.references_dir) if args.references_dir else None
    engines = [item.strip() for item in args.engines.split(",") if item.strip()]
    audio_files = sorted(
        path for path in audio_dir.iterdir()
        if path.is_file() and path.suffix.lower() in AUDIO_EXTENSIONS
    )

    results: Dict[str, List[Dict[str, object]]] = {engine: [] for engine in engines}
    try:
        import torch
    except Exception:
        torch = None

    for engine in engines:
        reset_memory()
        for source in audio_files:
            duration = audio_duration(source)
            reference = None
            if references_dir:
                candidate = references_dir / f"{source.stem}.txt"
                if candidate.exists():
                    reference = candidate.read_text(encoding="utf-8")

            for repeat_index in range(max(1, args.repeat)):
                reset_memory()
                if torch is not None and torch.cuda.is_available():
                    torch.cuda.reset_peak_memory_stats()

                started = time.perf_counter()
                try:
                    result = analyze_candidate_audio(
                        f"benchmark-{source.stem}",
                        audio_path=str(source),
                        write_outputs=False,
                        asr_engine=engine,
                    )
                    elapsed = time.perf_counter() - started
                    peak_torch = 0.0
                    if torch is not None and torch.cuda.is_available():
                        peak_torch = float(torch.cuda.max_memory_allocated()) / (1024 ** 2)
                    peak_smi = nvidia_smi_memory()
                    metrics = result["speech_metrics"]
                    wer = cer = None
                    if reference is not None:
                        wer, cer = wer_cer(reference, result["transcription"]["text"])
                    results[engine].append(
                        {
                            "file": source.name,
                            "repeat": repeat_index + 1,
                            "cold": repeat_index == 0,
                            "seconds": round(elapsed, 3),
                            "rtf": round(elapsed / duration, 4) if duration else None,
                            "audio_seconds": round(duration, 3),
                            "peak_torch_vram_mib": round(peak_torch, 1),
                            "peak_nvidia_smi_mib": round(peak_smi, 1),
                            "word_count": result["transcription"]["word_count"],
                            "segment_count": result["transcription"]["segment_count"],
                            "words_per_minute": metrics["words_per_minute"],
                            "pause_count": metrics["pause_count"],
                            "filler_count": metrics["filler_count"],
                            "repetition_count": metrics["repetition_count"],
                            "code_switch_events": len(metrics["code_switch_events"]),
                            "wer": wer,
                            "cer": cer,
                            "error_code": None,
                        }
                    )
                except Exception as exc:
                    elapsed = time.perf_counter() - started
                    code = getattr(exc, "code", exc.__class__.__name__)
                    results[engine].append(
                        {
                            "file": source.name,
                            "repeat": repeat_index + 1,
                            "cold": repeat_index == 0,
                            "seconds": round(elapsed, 3),
                            "rtf": round(elapsed / duration, 4) if duration else None,
                            "audio_seconds": round(duration, 3),
                            "error_code": code,
                        }
                    )
        reset_memory()

    payload = {
        "note": (
            "The legacy faster-whisper engine reloads its model on every call; "
            "warm times are not pure inference numbers."
        ),
        "engines": engines,
        "results": results,
    }
    output = Path(args.output)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(payload["note"])
    print("\nEngine aggregate")
    print(
        f"{'engine':24} {'mean RTF':>10} {'mean WER':>10} {'mean CER':>10} "
        f"{'peak VRAM':>12} {'failures':>8} {'MAD WPM':>10} {'MAD pauses':>12} {'MAD fillers':>12}"
    )
    baseline = results.get("whisper", [])
    baseline_success = [row for row in baseline if row.get("error_code") is None]

    for engine in engines:
        rows = results[engine]
        success = [row for row in rows if row.get("error_code") is None]
        mean_rtf = mean(row["rtf"] for row in success if row.get("rtf") is not None) if success else None
        wers = [row["wer"] for row in success if row.get("wer") is not None]
        cers = [row["cer"] for row in success if row.get("cer") is not None]
        peak_vram = max(
            max(row.get("peak_torch_vram_mib", 0), row.get("peak_nvidia_smi_mib", 0))
            for row in success
        ) if success else 0.0

        def mad(metric: str) -> float:
            current = {
                row["file"]: row[metric]
                for row in success
                if metric in row
            }
            base = {
                row["file"]: row[metric]
                for row in baseline_success
                if metric in row
            }
            differences = [
                abs(current[name] - base[name])
                for name in current.keys() & base.keys()
            ]
            return mean(differences) if differences else 0.0

        print(
            f"{engine:24} "
            f"{(mean_rtf if mean_rtf is not None else 0.0):10.3f} "
            f"{(mean(wers) if wers else 0.0):10.3f} "
            f"{(mean(cers) if cers else 0.0):10.3f} "
            f"{peak_vram:12.1f} "
            f"{sum(row.get('error_code') is not None for row in rows):8d} "
            f"{mad('words_per_minute'):10.2f} "
            f"{mad('pause_count'):12.2f} "
            f"{mad('filler_count'):12.2f}"
        )

    print(f"\nResults written to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
