import argparse
import json
import math
from pathlib import Path


PERCENTILES = (50, 90, 95)


def _percentile(values, percentile):
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile / 100.0
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return (
        ordered[lower] * (1.0 - fraction)
        + ordered[upper] * fraction
    )


def per_second(path, key):
    with Path(path).open("r", encoding="utf-8") as analysis_file:
        analysis = json.load(analysis_file)

    frame_measurements = analysis.get("frame_measurements")
    if not isinstance(frame_measurements, list):
        raise ValueError(
            "Gesture analysis JSON must contain frame_measurements."
        )

    values = []
    previous_time = None
    for frame in frame_measurements:
        if not isinstance(frame, dict):
            continue

        timestamp = frame.get("time_s")
        value = frame.get(key)
        if (
            isinstance(previous_time, (int, float))
            and not isinstance(previous_time, bool)
            and isinstance(timestamp, (int, float))
            and not isinstance(timestamp, bool)
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(previous_time)
            and math.isfinite(timestamp)
            and math.isfinite(value)
            and timestamp > previous_time
        ):
            values.append(value / (timestamp - previous_time))

        previous_time = timestamp

    return values


def print_movement_percentiles(paths):
    print(
        f"{'Video':<36} "
        f"{'Hand':<7} "
        f"{'Samples':>7} "
        f"{'p50':>10} "
        f"{'p90':>10} "
        f"{'p95':>10} "
        "shoulder-widths/s"
    )
    for path in paths:
        for hand in ("left", "right"):
            values = per_second(path, f"{hand}_movement")
            if not values:
                print(f"{Path(path).name:<36} {hand:<7} no movement measurements")
                continue

            results = " ".join(
                f"{_percentile(values, percentile):10.5f}"
                for percentile in PERCENTILES
            )
            print(
                f"{Path(path).name:<36} "
                f"{hand:<7} "
                f"{len(values):7d} "
                f"{results} "
                "shoulder-widths/s"
            )


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Print per-second gesture movement percentiles for reference "
            "videos. Pass 5-8 gesture analysis JSON files for calibration."
        )
    )
    parser.add_argument(
        "input",
        nargs="*",
        help="One or more gesture analysis JSON files",
    )
    args = parser.parse_args()
    paths = args.input or [
        Path(__file__).resolve().parent.parent
        / "Vids"
        / "gesture_analysis.json"
    ]
    print_movement_percentiles(paths)


if __name__ == "__main__":
    main()
