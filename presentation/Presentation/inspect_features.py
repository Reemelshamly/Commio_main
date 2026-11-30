
import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
VIDS_DIR = BASE_DIR / "Vids"

FILES = [
    "posture_analysis.json",
    "gesture_analysis.json",
    "body_movement_analysis.json",
    "head_movement_analysis.json",
    "body_language_feedback.json",
]


def inspect_structure(data, indent=0, depth=0):
    """Show JSON keys and data types without printing the full data."""
    prefix = " " * indent

    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(value, dict):
                print(f"{prefix}{key}: dict ({len(value)} keys)")
                if depth < 2:
                    inspect_structure(value, indent + 2, depth + 1)

            elif isinstance(value, list):
                print(f"{prefix}{key}: list ({len(value)} items)")
                if value and depth < 2:
                    print(f"{prefix}  First item:")
                    inspect_structure(value[0], indent + 4, depth + 1)

            elif isinstance(value, (int, float, bool)) or value is None:
                print(f"{prefix}{key}: {value!r}")

            else:
                print(f"{prefix}{key}: {type(value).__name__}")

    elif isinstance(data, list) and data:
        inspect_structure(data[0], indent, depth)


for filename in FILES:
    path = VIDS_DIR / filename

    print("\n" + "=" * 70)
    print(filename)
    print("=" * 70)

    if not path.exists():
        print("FILE NOT FOUND")
        continue

    try:
        with path.open("r", encoding="utf-8") as file:
            data = json.load(file)

        inspect_structure(data)

    except (json.JSONDecodeError, OSError) as error:
        print(f"Could not read file: {error}")
