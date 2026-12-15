"""Convert one Isaac Lab TensorBoard run to JSONL for the ROS bag writer."""
import argparse
import json
import math
from pathlib import Path
from tensorboard.backend.event_processing.event_accumulator import EventAccumulator


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    if not args.run.is_dir():
        parser.error(f"Missing run directory: {args.run}")
    accumulator = EventAccumulator(str(args.run), size_guidance={"scalars": 0}).Reload()
    events = sorted(
        (event.wall_time, tag, event.step, event.value)
        for tag in accumulator.Tags()["scalars"]
        for event in accumulator.Scalars(tag)
        if math.isfinite(event.value)
    )
    if not events:
        parser.error("No finite scalar events found")
    output = args.run / "metrics.jsonl"
    with output.open("x") as stream:
        for wall_time, tag, step, value in events:
            event = {"wall_time_ns": round(wall_time * 1e9), "tag": tag, "step": step, "value": value}
            stream.write(json.dumps(event, allow_nan=False) + "\n")
    print(output)


if __name__ == "__main__":
    main()
