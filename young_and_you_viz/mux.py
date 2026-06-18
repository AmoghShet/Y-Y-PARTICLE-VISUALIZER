from __future__ import annotations

import argparse
import shutil
import subprocess
from pathlib import Path

from . import config
from .utils import ensure_dirs, parse_time


def mux(
    frames_dir: Path = config.FRAMES_DIR,
    audio_path: Path = config.MIXDOWN_PATH,
    output_path: Path = config.OUT_DIR / "young_and_you.mp4",
    fps: int = config.FPS,
    crf: int = 16,
    audio_start: float | None = None,
) -> Path:
    ensure_dirs()
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg was not found. Install it with: brew install ffmpeg")
    if not audio_path.exists():
        raise FileNotFoundError(f"Missing mixdown audio: {audio_path}")
    first_frame = frames_dir / "frame_000000.png"
    if not first_frame.exists():
        raise FileNotFoundError(f"No frame_000000.png in {frames_dir}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-framerate",
        str(fps),
        "-i",
        str(frames_dir / "frame_%06d.png"),
    ]
    if audio_start is not None and audio_start > 0:
        cmd += ["-ss", f"{audio_start:.3f}"]
    cmd += [
        "-i",
        str(audio_path),
        "-c:v",
        "libx264",
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "320k",
        "-shortest",
        str(output_path),
    ]
    subprocess.run(cmd, check=True)
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Mux rendered frames with a stereo mixdown.")
    parser.add_argument("--frames-dir", type=Path, default=config.FRAMES_DIR, help="Directory containing frame_%06d.png.")
    parser.add_argument("--audio", type=Path, default=config.MIXDOWN_PATH, help="Stereo mixdown WAV/AIFF/MP3.")
    parser.add_argument("--output", type=Path, default=config.OUT_DIR / "young_and_you.mp4", help="Output MP4.")
    parser.add_argument("--fps", type=int, default=config.FPS, help="Frame rate.")
    parser.add_argument("--crf", type=int, default=16, help="H.264 quality. Lower is bigger/better.")
    parser.add_argument("--audio-start", default=None, help="Offset into audio for preview muxing, e.g. 1:25.")
    args = parser.parse_args()
    output = mux(args.frames_dir, args.audio, args.output, args.fps, args.crf, parse_time(args.audio_start))
    print(f"Wrote {output}")


if __name__ == "__main__":
    main()
