from __future__ import annotations

import argparse
import math
from pathlib import Path

from . import config
from .render import render_range
from .utils import parse_time


def _parse_resolution(text: str) -> tuple[int, int]:
    if "x" not in text.lower():
        raise argparse.ArgumentTypeError("Resolution must look like 960x540")
    w, h = text.lower().split("x", 1)
    return int(w), int(h)


def main() -> None:
    parser = argparse.ArgumentParser(description="Render a low-resolution preview segment.")
    parser.add_argument("--start", default="0:00", help="Preview start time.")
    parser.add_argument("--end", default="0:20", help="Preview end time.")
    parser.add_argument("--resolution", type=_parse_resolution, default=(960, 540), help="Preview resolution.")
    parser.add_argument("--frames-dir", type=Path, default=config.PREVIEW_DIR, help="Preview frame directory.")
    parser.add_argument("--force", action="store_true", help="Overwrite existing preview frames.")
    args = parser.parse_args()
    start = int(math.floor((parse_time(args.start) or 0.0) * config.FPS))
    end_time = parse_time(args.end)
    end = int(math.ceil(end_time * config.FPS)) if end_time is not None else start + config.FPS * 20
    render_range(
        start_frame=start,
        end_frame=end,
        resolution=args.resolution,
        frames_dir=args.frames_dir,
        force=args.force,
        renumber_from_zero=True,
    )


if __name__ == "__main__":
    main()
