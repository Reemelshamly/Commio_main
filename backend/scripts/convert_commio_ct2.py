#!/usr/bin/env python3
"""Convert the Commio Arabic-English Whisper fine-tune to CTranslate2."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def _project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--model",
        default="Seif-Eldeen-Sameh/whisper-medium-arabic-codeswitched",
    )
    parser.add_argument(
        "--output-dir",
        default="models/commio-whisper-medium-ct2",
    )
    parser.add_argument(
        "--quantization",
        choices=["float16", "int8_float16", "int8", "float32"],
        default="float16",
    )
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    sys.path.insert(0, str(_project_root()))

    # Keep one converted directory per quantization (for example
    # commio-whisper-medium-ct2-fp16 and commio-whisper-medium-ct2-int8fp16)
    # because a CTranslate2 directory cannot safely serve multiple quantizations.
    try:
        import ctranslate2
    except ImportError as exc:
        raise SystemExit("ctranslate2 is required; install the faster-whisper dependency.") from exc

    from ctranslate2.converters import TransformersConverter
    from transformers import PreTrainedTokenizerBase

    # Reuse SpeechProcessor's compatibility approach for legacy tokenizer
    # metadata instead of changing SpeechProcessor itself.
    try:
        from agents.speech_processor import SpeechConfig, SpeechProcessor

        processor = SpeechProcessor(SpeechConfig(model_id=args.model, preload=False))
        processor._load_processor(args.model)
    except AttributeError as error:
        if "'list' object has no attribute 'keys'" not in str(error):
            raise

        original = PreTrainedTokenizerBase._set_model_specific_special_tokens

        def normalize_special_tokens(tokenizer, special_tokens):
            if isinstance(special_tokens, list):
                special_tokens = {
                    f"extra_special_token_{index}": token
                    for index, token in enumerate(special_tokens)
                }
            original(tokenizer, special_tokens)

        PreTrainedTokenizerBase._set_model_specific_special_tokens = (
            normalize_special_tokens
        )
        try:
            from agents.speech_processor import SpeechConfig, SpeechProcessor

            processor = SpeechProcessor(SpeechConfig(model_id=args.model, preload=False))
            processor._load_processor(args.model)
        finally:
            PreTrainedTokenizerBase._set_model_specific_special_tokens = original

    output = Path(args.output_dir)
    if not output.is_absolute():
        output = _project_root() / output

    converter = TransformersConverter(
        args.model,
        copy_files=["tokenizer.json", "preprocessor_config.json"],
    )
    converter.convert(
        str(output),
        quantization=args.quantization,
        force=args.force,
    )

    size_bytes = sum(
        path.stat().st_size for path in output.rglob("*") if path.is_file()
    )
    print(f"Converted CTranslate2 model: {output}")
    print(f"Size on disk: {size_bytes / (1024 * 1024):.1f} MiB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
