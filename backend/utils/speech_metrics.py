"""Measurable speech metrics derived from a real transcript and real audio.

Nothing in this module asks an LLM to guess. Every number is either:

* measured from the candidate audio (energy-based speech/silence detection), or
* counted from the ASR transcript produced by the configured Whisper model.

Language attribution is explicitly reported as ``estimated`` because it is a
script-based heuristic, not a language ID model.
"""

from __future__ import annotations

import json
import logging
import os
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

__all__ = [
    "FillerDictionary",
    "detect_speech_regions",
    "build_speech_metrics",
    "build_speech_timeline",
    "estimate_language_usage",
]

# ─── Filler dictionary ─────────────────────────────────────────────────────

#: English hesitation markers that are unambiguous once word-bounded.
DEFAULT_ENGLISH_HIGH_CONFIDENCE_FILLERS: Tuple[str, ...] = (
    "um",
    "uh",
    "uhm",
    "uhh",
    "erm",
    "hmm",
    "mm",
    "mhm",
    "mean",
)

#: Egyptian-Arabic hesitation markers that are unambiguous once word-bounded.
DEFAULT_ARABIC_HIGH_CONFIDENCE_FILLERS: Tuple[str, ...] = (
    "يعني",
    "اممم",
    "امم",
    "ممم",
    "مم",
    "آه",
)

DEFAULT_HIGH_CONFIDENCE_FILLERS: Tuple[str, ...] = (
    DEFAULT_ENGLISH_HIGH_CONFIDENCE_FILLERS + DEFAULT_ARABIC_HIGH_CONFIDENCE_FILLERS
)

#: Fillers that are also ordinary words. Counted only in a hesitation position
#: (delimited by a clause break, or trailing before a comma/end of utterance).
DEFAULT_AMBIGUOUS_FILLERS: Tuple[str, ...] = (
    "so",
    "like",
    "actually",
    "basically",
    "literally",
    "right",
    "you know",
    "i mean",
    "اه",
    "طيب",
    "يعني",
)

#: Never treated as fillers — they carry meaning and would inflate the count.
FILLER_STOPLIST: Tuple[str, ...] = (
    "a",
    "an",
    "the",
    "i",
    "we",
    "you",
    "he",
    "she",
    "it",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "to",
    "of",
    "in",
    "on",
    "at",
    "for",
    "and",
    "or",
    "but",
    "that",
    "this",
    "these",
    "those",
    "as",
    "if",
    "then",
    "than",
    "my",
    "our",
    "your",
    "their",
    "can",
    "could",
    "would",
    "should",
    "will",
    "do",
    "did",
    "have",
    "has",
    "had",
    "not",
    "no",
    "yes",
)

# Arabic diacritics, tatweel, and zero-width joiners. Written with explicit code
# points so no literal glyph in this file can silently widen the range.
_ARABIC_TASHKEEL = re.compile("[\\u0610-\\u061a\\u064b-\\u065f\\u0670\\u06d6-\\u06ed\\u0640\\u200c\\u200d]")
_ARABIC_RANGE = re.compile("[\\u0600-\\u06ff\\u0750-\\u077f\\u08a0-\\u08ff\\ufb50-\\ufdff\\ufe70-\\ufeff]")
_LATIN_RANGE = re.compile(r"[A-Za-z]")
_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


@dataclass
class FillerDictionary:
    """Configurable filler lexicon.

    ``high_confidence`` items are always counted. ``ambiguous`` items are only
    counted when they sit in a hesitation position, which keeps ordinary words
    such as "so" or "like" from being counted blindly.
    """

    high_confidence: Tuple[str, ...]
    ambiguous: Tuple[str, ...]
    stoplist: Tuple[str, ...] = FILLER_STOPLIST
    source: str = "builtin"

    @classmethod
    def load(cls) -> "FillerDictionary":
        """Build the dictionary from ``COMMIO_FILLER_WORDS`` (JSON) or defaults."""
        raw = os.getenv("COMMIO_FILLER_WORDS", "").strip()
        if not raw:
            return cls(
                high_confidence=DEFAULT_HIGH_CONFIDENCE_FILLERS,
                ambiguous=DEFAULT_AMBIGUOUS_FILLERS,
                source="builtin",
            )

        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            logger.warning(
                "[Commio ASR] COMMIO_FILLER_WORDS is not valid JSON (%s); using defaults", exc
            )
            return cls(
                high_confidence=DEFAULT_HIGH_CONFIDENCE_FILLERS,
                ambiguous=DEFAULT_AMBIGUOUS_FILLERS,
                source="builtin",
            )

        if not isinstance(payload, dict):
            logger.warning("[Commio ASR] COMMIO_FILLER_WORDS must be a JSON object; using defaults")
            payload = {}

        high = payload.get("high_confidence")
        ambiguous = payload.get("ambiguous")
        stoplist = payload.get("stoplist")

        def as_tuple(value, fallback):
            if isinstance(value, list) and all(isinstance(v, str) for v in value):
                return tuple(v.strip().lower() for v in value if v.strip())
            return fallback

        return cls(
            high_confidence=as_tuple(
                high, DEFAULT_HIGH_CONFIDENCE_FILLERS
            ),
            ambiguous=as_tuple(ambiguous, DEFAULT_AMBIGUOUS_FILLERS),
            stoplist=as_tuple(stoplist, FILLER_STOPLIST),
            source="environment",
        )

    def describe(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "high_confidence": list(self.high_confidence),
            "ambiguous": list(self.ambiguous),
            "stoplist_size": len(self.stoplist),
            "ambiguous_policy": "counted only in a hesitation position",
        }


# ─── Text normalization ────────────────────────────────────────────────────


def normalize_token(token: str) -> str:
    """Casefold, strip Arabic diacritics/tatweel, and fold alef/ya variants."""
    token = token.casefold().strip()
    token = _ARABIC_TASHKEEL.sub("", token)
    replacements = {"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"}
    for source, target in replacements.items():
        token = token.replace(source, target)
    return token


def _is_arabic(token: str) -> bool:
    return bool(_ARABIC_RANGE.search(token))


def _is_latin(token: str) -> bool:
    return bool(_LATIN_RANGE.search(token))


def _contains_digit(token: str) -> bool:
    return any(ch.isdigit() for ch in token)


# ─── Voice activity detection ──────────────────────────────────────────────


def detect_speech_regions(
    samples,
    sample_rate: int,
    *,
    frame_ms: int = 20,
    min_silence_ms: int = 320,
    padding_ms: int = 60,
    aggressiveness: int = 2,
) -> List[Tuple[float, float]]:
    """Segment mono float audio into speech regions using WebRTC VAD.

    Detection uses 20 ms PCM frames. Short gaps are kept inside a speech turn,
    while longer gaps split turns and provide the pause boundaries used by the
    metrics. The padding protects quiet consonants at each detected edge.
    """
    import numpy as np
    import webrtcvad

    if sample_rate not in {8000, 16000, 32000, 48000}:
        raise ValueError("WebRTC VAD requires an 8, 16, 32, or 48 kHz sample rate.")
    if frame_ms not in {10, 20, 30}:
        raise ValueError("WebRTC VAD frame_ms must be 10, 20, or 30.")
    if not 0 <= aggressiveness <= 3:
        raise ValueError("WebRTC VAD aggressiveness must be between 0 and 3.")
    if min_silence_ms < 0 or padding_ms < 0:
        raise ValueError("VAD silence and padding durations cannot be negative.")

    signal = np.asarray(samples, dtype=np.float32)
    if signal.ndim != 1:
        raise ValueError("WebRTC VAD requires mono audio samples.")
    if not np.isfinite(signal).all():
        raise ValueError("WebRTC VAD audio samples must be finite.")

    total_samples = int(signal.shape[0])
    if total_samples == 0:
        return []

    frame_size = max(1, int(sample_rate * frame_ms / 1000))
    frame_count = total_samples // frame_size
    if frame_count == 0:
        return []

    frame_seconds = frame_size / float(sample_rate)
    duration_seconds = total_samples / float(sample_rate)
    usable_samples = frame_count * frame_size
    pcm = np.rint(np.clip(signal[:usable_samples], -1.0, 1.0) * 32767.0).astype("<i2")
    vad = webrtcvad.Vad(aggressiveness)
    voiced = [
        vad.is_speech(pcm[index * frame_size : (index + 1) * frame_size].tobytes(), sample_rate)
        for index in range(frame_count)
    ]

    min_silence_frames = max(1, int(np.ceil(min_silence_ms / frame_ms)))
    padding_seconds = padding_ms / 1000.0

    regions: List[Tuple[float, float]] = []
    start_frame: Optional[int] = None
    silence_start_frame: Optional[int] = None
    silence_run = 0

    for index, is_voiced in enumerate(voiced):
        if is_voiced:
            if start_frame is None:
                start_frame = index
            silence_start_frame = None
            silence_run = 0
            continue

        if start_frame is None:
            continue

        if silence_start_frame is None:
            silence_start_frame = index
        silence_run += 1
        if silence_run >= min_silence_frames:
            raw_start = start_frame * frame_seconds
            raw_end = silence_start_frame * frame_seconds
            regions.append(
                (
                    max(0.0, raw_start - padding_seconds),
                    min(duration_seconds, raw_end + padding_seconds),
                )
            )
            start_frame = None
            silence_start_frame = None
            silence_run = 0

    if start_frame is not None:
        raw_start = start_frame * frame_seconds
        raw_end = min(duration_seconds, frame_count * frame_seconds)
        regions.append(
            (
                max(0.0, raw_start - padding_seconds),
                min(duration_seconds, raw_end + padding_seconds),
            )
        )

    return [(start, end) for start, end in regions if end > start]


def _merge_regions(
    regions: Sequence[Tuple[float, float]], gap: float = 0.12
) -> List[Tuple[float, float]]:
    merged: List[Tuple[float, float]] = []
    for start, end in regions:
        if merged and start - merged[-1][1] <= gap:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


# ─── Timeline-aware tokens ─────────────────────────────────────────────────


@dataclass
class TimedToken:
    text: str
    normalized: str
    start: float
    end: float
    is_arabic: bool
    is_latin: bool
    prev_char: Optional[str] = None
    next_char: Optional[str] = None


def _segments_to_tokens(segments: Sequence[Dict[str, Any]]) -> List[TimedToken]:
    """Distribute each segment's words across the segment span by character weight.

    Whisper gives segment-level boundaries, so intra-segment token times are
    interpolated. The caller reports this as ``segment-interpolated``.
    """
    tokens: List[TimedToken] = []

    for segment in segments:
        text = str(segment.get("text") or "").strip()
        if not text:
            continue

        start = float(segment.get("start") or 0.0)
        end = float(segment.get("end") or start)
        if end <= start:
            end = start

        matches = list(_TOKEN_RE.finditer(text))
        if not matches:
            continue

        lengths = [max(1, match.end() - match.start()) for match in matches]
        total = float(sum(lengths))
        cursor = start
        span = end - start

        for match, length in zip(matches, lengths):
            duration = span * (length / total)
            token_end = min(end, cursor + duration)
            word = match.group(0)
            tokens.append(
                TimedToken(
                    text=word,
                    normalized=normalize_token(word),
                    start=cursor,
                    end=token_end,
                    is_arabic=_is_arabic(word),
                    is_latin=_is_latin(word),
                    prev_char=text[match.start() - 1] if match.start() > 0 else None,
                    next_char=text[match.end()] if match.end() < len(text) else None,
                )
            )
            cursor = token_end

    tokens.sort(key=lambda t: t.start)
    return tokens


# ─── Fillers ───────────────────────────────────────────────────────────────


_CLAUSE_BREAKS = {",", ".", "!", "?", ";", ":", "،", ".", "؟", "!", "،", "؛", "…"}


def _is_hesitation_position(tokens: Sequence[TimedToken], index: int) -> bool:
    """True when the token sits on its own clause-wise.

    Uses the punctuation captured during tokenization plus the utterance
    boundaries, so "so, like, we ..." counts while "so we shipped" does not.
    """
    token = tokens[index]

    if index == 0 or index == len(tokens) - 1:
        return True
    if token.prev_char is None or token.next_char is None:
        return True

    return token.prev_char in _CLAUSE_BREAKS or token.next_char in _CLAUSE_BREAKS


def find_fillers(
    tokens: Sequence[TimedToken], dictionary: FillerDictionary
) -> List[Dict[str, Any]]:
    """Locate filler occurrences, honouring the configured confidence tiers."""
    if not tokens:
        return []

    single_high = {f for f in dictionary.high_confidence if " " not in f}
    phrase_high = sorted(
        (f for f in dictionary.high_confidence if " " in f), key=len, reverse=True
    )
    single_ambiguous = {f for f in dictionary.ambiguous if " " not in f}
    phrase_ambiguous = sorted(
        (f for f in dictionary.ambiguous if " " in f), key=len, reverse=True
    )
    stoplist = set(dictionary.stoplist)

    events: List[Dict[str, Any]] = []

    for index, token in enumerate(tokens):
        if token.normalized in stoplist:
            continue

        matched_phrase: Optional[str] = None
        tier: Optional[str] = None
        width = 0

        for phrases, candidate_tier in (
            (phrase_high, "high"),
            (phrase_ambiguous, "ambiguous"),
        ):
            for phrase in phrases:
                words = phrase.split()
                if len(words) > len(tokens) - index:
                    continue
                window = [tokens[index + offset].normalized for offset in range(len(words))]
                if all(
                    normalize_token(raw) == expected
                    for raw, expected in zip(window, words)
                ):
                    matched_phrase = " ".join(
                        tokens[index + offset].text for offset in range(len(words))
                    )
                    tier = candidate_tier
                    width = len(words) - 1
                    break
            if matched_phrase:
                break

        if matched_phrase is None and token.normalized in single_high:
            matched_phrase = token.text
            tier = "high"
            width = 0
        elif matched_phrase is None and token.normalized in single_ambiguous:
            if _is_hesitation_position(tokens, index):
                matched_phrase = token.text
                tier = "ambiguous"
                width = 0

        if matched_phrase is None or tier is None:
            continue

        end_index = min(len(tokens) - 1, index + width)
        events.append(
            {
                "text": matched_phrase,
                "timestamp": round(token.start, 3),
                "end": round(tokens[end_index].end, 3),
                "confidence": tier,
                "language": "ar" if token.is_arabic else "en",
            }
        )

    return events


# ─── Repetitions ───────────────────────────────────────────────────────────

REPETITION_MAX_NGRAM = 4
REPETITION_WINDOW_TOKENS = 14
REPETITION_MAX_GAP_SECONDS = 6.0


def find_repetitions(
    tokens: Sequence[TimedToken], dictionary: FillerDictionary
) -> List[Dict[str, Any]]:
    """Detect immediately repeated words and short phrases."""
    if len(tokens) < 2:
        return []

    stoplist = set(dictionary.stoplist)
    events: List[Dict[str, Any]] = []
    seen: set = set()

    for size in range(1, REPETITION_MAX_NGRAM + 1):
        for index in range(len(tokens) - 2 * size + 1):
            first = [tokens[index + offset].normalized for offset in range(size)]
            second = [tokens[index + size + offset].normalized for offset in range(size)]

            if first != second:
                continue
            if any(not word for word in first):
                continue
            # A single stopword repeated ("the ... the") is not a stutter, but a
            # multi-word phrase is: "I think I think" must be reported.
            if size == 1 and first[0] in stoplist:
                continue

            gap = tokens[index + size].start - tokens[index].end
            if gap < 0 or gap > REPETITION_MAX_GAP_SECONDS:
                continue

            key = (size, first[0], round(tokens[index].start, 2))
            if key in seen:
                continue
            seen.add(key)

            phrase = " ".join(tokens[index + offset].text for offset in range(size))
            events.append(
                {
                    "value": phrase,
                    "phrase_length": size,
                    "timestamp": round(tokens[index].start, 3),
                    "end": round(tokens[index + 2 * size - 1].end, 3),
                    "repeat_count": 2,
                }
            )

    events.sort(key=lambda e: (e["timestamp"], -e["phrase_length"]))

    # Keep the longest phrase when several overlap the same instant.
    collapsed: List[Dict[str, Any]] = []
    for event in events:
        if collapsed and abs(event["timestamp"] - collapsed[-1]["timestamp"]) < 0.35:
            continue
        collapsed.append(event)

    return collapsed


# ─── Language usage / code switching ───────────────────────────────────────


def estimate_language_usage(tokens: Sequence[TimedToken]) -> Dict[str, Any]:
    """Approximate Arabic/English balance from script, explicitly marked estimated."""
    arabic = english = neutral = 0
    for token in tokens:
        if _contains_digit(token.text):
            neutral += 1
        elif token.is_arabic:
            arabic += 1
        elif token.is_latin:
            english += 1
        else:
            neutral += 1

    classified = arabic + english
    arabic_ratio = (arabic / classified) if classified else 0.0
    english_ratio = (english / classified) if classified else 0.0

    return {
        "estimated": True,
        "method": "unicode_script_heuristic",
        "arabic_tokens": arabic,
        "english_tokens": english,
        "neutral_tokens": neutral,
        "arabic_ratio": round(arabic_ratio, 4),
        "english_ratio": round(english_ratio, 4),
    }


def detect_code_switch_events(
    tokens: Sequence[TimedToken], min_run_tokens: int = 2
) -> List[Dict[str, Any]]:
    """Flag Arabic<->English transitions that are surrounded by a real run."""
    if not tokens:
        return []

    scripted = [
        t for t in tokens if (t.is_arabic != t.is_latin) and not _contains_digit(t.text)
    ]
    if len(scripted) < 2:
        return []

    runs: List[List[TimedToken]] = [[scripted[0]]]
    for token in scripted[1:]:
        previous = runs[-1][-1]
        if (token.is_arabic == previous.is_arabic) and (token.is_latin == previous.is_latin):
            runs[-1].append(token)
        else:
            runs.append([token])

    events: List[Dict[str, Any]] = []
    for index in range(1, len(runs)):
        previous_run = runs[index - 1]
        current_run = runs[index]
        if len(previous_run) < min_run_tokens or len(current_run) < min_run_tokens:
            continue

        pivot = current_run[0]
        context_start = max(0, len(previous_run) - 3)
        context = " ".join(t.text for t in previous_run[context_start:] + [pivot])

        events.append(
            {
                "timestamp": round(pivot.start, 3),
                "from": "ar" if previous_run[0].is_arabic else "en",
                "to": "ar" if pivot.is_arabic else "en",
                "text": context,
            }
        )

    return events


# ─── Pacing windows ────────────────────────────────────────────────────────


def find_pacing_events(
    tokens: Sequence[TimedToken],
    duration_seconds: float,
    *,
    speech_regions: Optional[Sequence[Tuple[float, float]]] = None,
    window_seconds: float = 30.0,
    slow_threshold: float = 90.0,
    fast_threshold: float = 170.0,
) -> List[Dict[str, Any]]:
    """Flag slow or fast windows using speech time when VAD regions are given."""
    if not tokens or duration_seconds <= 0:
        return []

    windows: List[Dict[str, Any]] = []
    cursor = 0.0

    while cursor < duration_seconds:
        window_end = min(cursor + window_seconds, duration_seconds)
        in_window = [t for t in tokens if t.start >= cursor and t.start < window_end]
        if len(in_window) < 5:
            cursor += window_seconds
            continue

        if speech_regions is None:
            speaking_seconds = window_end - cursor
        else:
            speaking_seconds = sum(
                max(0.0, min(end, window_end) - max(start, cursor))
                for start, end in speech_regions
            )
        if speaking_seconds <= 0:
            cursor += window_seconds
            continue

        wpm = len(in_window) * 60.0 / speaking_seconds
        if wpm < slow_threshold or wpm > fast_threshold:
            windows.append(
                {
                    "start": round(cursor, 2),
                    "end": round(window_end, 2),
                    "words_per_minute": round(wpm, 1),
                    "speech_duration_seconds": round(speaking_seconds, 2),
                    "direction": "slow" if wpm < slow_threshold else "fast",
                }
            )
        cursor += window_seconds

    return windows


# ─── Assembly ──────────────────────────────────────────────────────────────


def _measure_pauses(
    speech_regions: Sequence[Tuple[float, float]], duration_seconds: float
) -> List[Dict[str, float]]:
    pauses: List[Dict[str, float]] = []
    cursor = 0.0

    for start, end in speech_regions:
        if start - cursor >= 0.2:
            pauses.append(
                {
                    "start": round(cursor, 2),
                    "end": round(start, 2),
                    "duration": round(start - cursor, 2),
                }
            )
        cursor = max(cursor, end)

    if duration_seconds - cursor >= 0.2:
        pauses.append(
            {
                "start": round(cursor, 2),
                "end": round(duration_seconds, 2),
                "duration": round(duration_seconds - cursor, 2),
            }
        )

    return pauses


def _fallback_spoken_duration(tokens: Sequence[TimedToken], duration_seconds: float) -> float:
    if not tokens:
        return 0.0
    spans = [(t.start, t.end) for t in tokens if t.end > t.start]
    return sum(end - start for start, end in _merge_regions(spans, gap=0.3))


def build_speech_metrics(
    *,
    text: str,
    segments: Sequence[Dict[str, Any]],
    duration_seconds: float,
    samples=None,
    sample_rate: int = 16_000,
    dictionary: Optional[FillerDictionary] = None,
) -> Dict[str, Any]:
    """Compute the Commio speech metrics block from real transcript + real audio."""
    dictionary = dictionary or FillerDictionary.load()
    tokens = _segments_to_tokens(segments)

    words = [t for t in tokens if any(ch.isalnum() for ch in t.text)]
    word_count = len(words)
    speech_words = [t for t in words if t.normalized not in dictionary.stoplist]

    detection_method = "transcript_span_fallback"
    speech_regions: List[Tuple[float, float]] = []
    if samples is not None and getattr(samples, "size", 0) > 0:
        detection_method = "webrtc_vad"
        speech_regions = _merge_regions(
            detect_speech_regions(samples, sample_rate), gap=0.12
        )
        if not speech_regions:
            detection_method = "webrtc_vad_no_speech_found"

    if speech_regions:
        spoken_duration = round(sum(end - start for start, end in speech_regions), 2)
        pauses = _measure_pauses(speech_regions, duration_seconds)
    else:
        spoken_duration = round(_fallback_spoken_duration(tokens, duration_seconds), 2)
        pauses = []

    pause_durations = [p["duration"] for p in pauses]
    filler_events = find_fillers(tokens, dictionary)
    repetition_events = find_repetitions(tokens, dictionary)
    language_usage = estimate_language_usage(tokens)
    code_switch_events = detect_code_switch_events(tokens)
    pacing_events = find_pacing_events(
        tokens,
        duration_seconds,
        speech_regions=speech_regions if speech_regions else None,
    )

    denominator_minutes = spoken_duration / 60.0 if spoken_duration > 0 else 0.0
    wpm = round(word_count / denominator_minutes, 1) if denominator_minutes > 0 else 0.0
    overall_wpm = (
        round(word_count / (duration_seconds / 60.0), 1) if duration_seconds > 0 else 0.0
    )

    filler_by_text: Dict[str, int] = {}
    for event in filler_events:
        key = event["text"].casefold()
        filler_by_text[key] = filler_by_text.get(key, 0) + 1

    return {
        "generated_by": "commio.speech_processor",
        "estimated": False,
        "timestamp_precision": "segment-interpolated",
        "basic": {
            "duration_seconds": round(duration_seconds, 2),
            "spoken_duration_seconds": spoken_duration,
            "word_count": word_count,
            "content_word_count": len(speech_words),
            "words_per_minute": wpm,
            "words_per_minute_overall": overall_wpm,
            "speech_detection_method": detection_method,
        },
        "pauses": {
            "pause_count": len(pauses),
            "average_pause_seconds": (
                round(sum(pause_durations) / len(pause_durations), 2) if pause_durations else 0.0
            ),
            "longest_pause_seconds": round(max(pause_durations), 2) if pause_durations else 0.0,
            "pauses_over_one_second": sum(1 for d in pause_durations if d >= 1.0),
            "events": pauses,
        },
        "fillers": {
            "filler_count": len(filler_events),
            "filler_rate_per_minute": (
                round(len(filler_events) / denominator_minutes, 1)
                if denominator_minutes > 0
                else 0.0
            ),
            "breakdown": filler_by_text,
            "dictionary": dictionary.describe(),
            "events": filler_events,
        },
        "repetitions": {
            "repetition_count": len(repetition_events),
            "events": repetition_events,
        },
        "language_usage": language_usage,
        "code_switch_events": code_switch_events,
        "pacing_windows": pacing_events,
    }


def build_speech_timeline(
    metrics: Dict[str, Any],
    *,
    max_events: int = 400,
) -> Dict[str, Any]:
    """Flatten measured speech observations into seekable timeline events."""
    events: List[Dict[str, Any]] = []

    for pause in metrics.get("pauses", {}).get("events", []):
        if pause["duration"] < 1.0:
            continue
        events.append(
            {
                "timestamp": pause["start"],
                "type": "pause",
                "label": "Long pause",
                "duration": pause["duration"],
                "detail": f"Pause of {pause['duration']:.1f}s before the next answer segment.",
            }
        )

    for filler in metrics.get("fillers", {}).get("events", []):
        events.append(
            {
                "timestamp": filler["timestamp"],
                "type": "filler",
                "label": "Filler word",
                "value": filler["text"],
                "detail": f"{filler['confidence'].title()} confidence filler ({filler['language']}).",
            }
        )

    for repetition in metrics.get("repetitions", {}).get("events", []):
        events.append(
            {
                "timestamp": repetition["timestamp"],
                "type": "repetition",
                "label": "Repeated phrase",
                "value": repetition["value"],
                "detail": f"Phrase of {repetition['phrase_length']} word(s) repeated back to back.",
            }
        )

    for switch in metrics.get("code_switch_events", []):
        events.append(
            {
                "timestamp": switch["timestamp"],
                "type": "code_switch",
                "label": "Code switch",
                "value": f"{switch['from']} → {switch['to']}",
                "detail": switch["text"],
            }
        )

    for window in metrics.get("pacing_windows", []):
        events.append(
            {
                "timestamp": window["start"],
                "type": "pacing",
                "label": (
                    "High speaking rate" if window["direction"] == "fast" else "Low speaking rate"
                ),
                "value": f"{window['words_per_minute']:.0f} WPM",
                "duration": round(window["end"] - window["start"], 2),
                "detail": f"Estimated {window['words_per_minute']:.0f} WPM over "
                f"{window.get('speech_duration_seconds', window['end'] - window['start']):.1f}s "
                "of detected speech.",
            }
        )

    events.sort(key=lambda e: (e["timestamp"], e["type"]))
    events = events[:max_events]

    counts: Dict[str, int] = {}
    for event in events:
        counts[event["type"]] = counts.get(event["type"], 0) + 1

    return {
        "source": "commio.speech_processor",
        "event_count": len(events),
        "counts": counts,
        "events": events,
    }


# ─── Explainable findings ──────────────────────────────────────────────────


def build_speech_findings(metrics: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Observation → Evidence → Impact → Recommendation, without speculation."""
    findings: List[Dict[str, Any]] = []

    basic = metrics.get("basic", {})
    pauses = metrics.get("pauses", {})
    fillers = metrics.get("fillers", {})
    repetitions = metrics.get("repetitions", {})
    language = metrics.get("language_usage", {})
    duration = float(basic.get("duration_seconds") or 0.0)

    filler_count = int(fillers.get("filler_count") or 0)
    if duration > 0 and filler_count / (duration / 60.0) >= 3.0:
        top = sorted(fillers.get("breakdown", {}).items(), key=lambda kv: kv[1], reverse=True)[:3]
        findings.append(
            {
                "observation": "Frequent filler usage",
                "evidence": {
                    "filler_count": filler_count,
                    "fillers_per_minute": fillers.get("filler_rate_per_minute"),
                    "top_fillers": [name for name, _ in top],
                    "duration_seconds": duration,
                },
                "impact": "Filled pauses lengthen answers and make transitions sound unplanned.",
                "recommendation": (
                    "Replace filler phrases with a short silent pause, then continue the sentence."
                ),
            }
        )

    longest_pause = float(pauses.get("longest_pause_seconds") or 0.0)
    if longest_pause >= 2.0:
        findings.append(
            {
                "observation": "Longest silence between speech segments",
                "evidence": {
                    "longest_pause_seconds": longest_pause,
                    "pause_count": pauses.get("pause_count"),
                    "pauses_over_one_second": pauses.get("pauses_over_one_second"),
                },
                "impact": "Extended silence before an answer can read as a stall in the response.",
                "recommendation": (
                    "Use a brief transitional phrase or restate the question to fill the gap "
                    "intentionally."
                ),
            }
        )

    wpm = float(basic.get("words_per_minute") or 0.0)
    if wpm > 0 and (wpm < 90.0 or wpm > 175.0):
        findings.append(
            {
                "observation": "Speaking rate outside the typical interview band",
                "evidence": {
                    "words_per_minute": wpm,
                    "spoken_duration_seconds": basic.get("spoken_duration_seconds"),
                    "reference_band_wpm": "90-175",
                },
                "impact": (
                    "A very low rate slows comprehension; a very high rate reduces clarity of "
                    "technical detail."
                ),
                "recommendation": "Aim for a steady rate and slow down when stating numeric results.",
            }
        )

    repetition_count = int(repetitions.get("repetition_count") or 0)
    if repetition_count >= 2:
        examples = [e["value"] for e in repetitions.get("events", [])[:3]]
        findings.append(
            {
                "observation": "Back-to-back repeated phrases",
                "evidence": {"repetition_count": repetition_count, "examples": examples},
                "impact": "Immediate repetition usually signals an unfinished or restarted thought.",
                "recommendation": "Pause for one beat before restarting a sentence instead of repeating it.",
            }
        )

    switches = metrics.get("code_switch_events", [])
    if switches:
        findings.append(
            {
                "observation": "Frequent Arabic-English code switching (estimated)",
                "evidence": {
                    "code_switch_events": len(switches),
                    "arabic_ratio": language.get("arabic_ratio"),
                    "english_ratio": language.get("english_ratio"),
                },
                "impact": (
                    "Technical terms are expected to stay in English; full-sentence switches "
                    "reduce consistency for an English-language panel."
                ),
                "recommendation": (
                    "Keep established technical nouns in English and finish each sentence in "
                    "a single language."
                ),
            }
        )

    return findings


