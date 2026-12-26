"""Collect reproducible compression metadata for the engineering report."""
from dataclasses import asdict
import json
from pathlib import Path
import sys

from PIL import Image

WORK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WORK))
from app.engine import CompressOptions, compress_gif
from create_fixtures import create_fixtures


def main():
    fixtures = create_fixtures(copy_demo=False)
    results = WORK / "tests" / "results"
    results.mkdir(exist_ok=True)
    baseline = compress_gif(fixtures / "many_frames_137.gif", results / "long137_baseline.gif",
                            CompressOptions(colors=32, frame_mode="none"))
    cases = [
        ("fps20_unrestricted", "twenty_fps_one_second.gif", CompressOptions(colors=32, frame_mode="smart", target_kb=300)),
        ("smart300", "noise_large.gif", CompressOptions(colors=256, frame_mode="smart", target_kb=300)),
        ("uneven_smooth", "uneven_frame_costs.gif", CompressOptions(colors=32, frame_mode="smart", target_kb=3)),
        ("long137", "many_frames_137.gif", CompressOptions(colors=32, frame_mode="smart",
                                                          target_kb=baseline.output_bytes * 0.8 / 1024)),
        ("transparent_smooth", "transparent_disposal2.gif", CompressOptions(colors=32, frame_mode="smart", target_kb=0.4)),
        ("zero_duration", "all_zero_delays.gif", CompressOptions(colors=32, frame_mode="smart", target_kb=0.01)),
        ("one_centisecond", "one_centisecond_total.gif", CompressOptions(colors=32, frame_mode="smart", target_kb=0.2)),
        ("long_total", "long_delays.gif", CompressOptions(colors=32, frame_mode="smart", target_kb=0.01)),
    ]
    stats = {"long137_baseline_bytes": baseline.output_bytes}
    for name, filename, options in cases:
        result = compress_gif(fixtures / filename, results / (name + ".gif"), options)
        row = asdict(result)
        with Image.open(result.output) as image:
            delays = []
            for index in range(image.n_frames):
                image.seek(index)
                delays.append(image.info.get("duration", 0))
        row["actual_gif_delays_ms"] = delays
        row["average_frame_delay_ms"] = sum(delays) / len(delays)
        row["effective_fps"] = 1000 * len(delays) / sum(delays) if sum(delays) else None
        stats[name] = row
    report = WORK / "tests" / "meta-stats.json"
    report.write_text(json.dumps(stats, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    for name, row in stats.items():
        if isinstance(row, dict):
            print(name, {key: row[key] for key in ("output_bytes", "retained_frames", "removed_frames",
                                                   "search_attempts", "target_met", "timing_balanced",
                                                   "min_frame_delay_ms", "max_frame_delay_ms")})


if __name__ == "__main__":
    main()
