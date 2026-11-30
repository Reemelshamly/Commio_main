import os
import json

from BodyLanguage.posture_analyzer import PostureAnalyzer


BASE_DIR = os.path.dirname(
    os.path.abspath(__file__)
)

landmarks_file = os.path.join(
    BASE_DIR,
    "Vids",
    "landmarks.json"
)

output_file = os.path.join(
    BASE_DIR,
    "Vids",
    "posture_analysis.json"
)

print("Loading posture analyzer...")

analyzer = PostureAnalyzer(
    landmarks_file=landmarks_file
)

print("Analyzing posture...")

results = analyzer.analyze()

summary = analyzer.generate_summary(
    results
)

output = {
    "summary": summary,
    "frames": results
}

with open(
    output_file,
    "w",
    encoding="utf-8"
) as file:

    json.dump(
        output,
        file,
        indent=4
    )

print()
print("======================================")
print("          POSTURE ANALYSIS")
print("======================================")

print(
    f"Frames analyzed: "
    f"{summary['frames_analyzed']}"
)

print(
    f"Upright: "
    f"{summary['upright_percentage']:.2f}%"
)

print(
    f"Leaning left: "
    f"{summary['leaning_left_percentage']:.2f}%"
)

print(
    f"Leaning right: "
    f"{summary['leaning_right_percentage']:.2f}%"
)

print(
    f"Shoulders level: "
    f"{summary['shoulders_level_percentage']:.2f}%"
)

print("--------------------------------------")

print("Output file:")
print(output_file)

print("======================================")