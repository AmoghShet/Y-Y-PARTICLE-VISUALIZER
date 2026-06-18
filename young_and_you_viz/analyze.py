from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from . import config
from .audio import (
    duration,
    exp_lowpass,
    frame_centroid,
    frame_lowband,
    frame_rms,
    load_mono,
    onset_from_envelope,
)
from .utils import asymmetric_follow, delay_signal, ensure_dirs, json_array, normalize01


def _process_signal(x: np.ndarray, fps: int, latency_frames: int, percentile: float = 98.0) -> np.ndarray:
    y = normalize01(x, percentile=percentile)
    y = asymmetric_follow(y, config.ATTACK_FRAMES, config.RELEASE_FRAMES)
    return delay_signal(y, latency_frames).astype(np.float32)


def _process_pulse(x: np.ndarray, fps: int, latency_frames: int, attack: int, release: int, percentile: float = 99.5) -> np.ndarray:
    y = normalize01(x, percentile=percentile)
    y = asymmetric_follow(y, attack, release)
    return delay_signal(y, latency_frames).astype(np.float32)


def _draw_signal_plot(path: Path, signals: dict[str, np.ndarray], n_frames: int) -> None:
    width, height = 1600, 900
    margin_l, margin_r, margin_t, margin_b = 110, 40, 40, 60
    plot_w = width - margin_l - margin_r
    row_h = (height - margin_t - margin_b) / max(1, len(signals))
    img = Image.new("RGB", (width, height), (12, 15, 15))
    draw = ImageDraw.Draw(img)
    colors = {
        "vocals_rms": (180, 230, 255),
        "guitar_rms": (150, 210, 230),
        "strings_rms": (220, 240, 210),
        "bass_lowband": (120, 180, 180),
        "drums_onset": (210, 210, 210),
        "keys_onset": (230, 230, 170),
        "synth_rms_lp": (120, 190, 160),
    }
    for idx, (name, sig) in enumerate(signals.items()):
        y0 = margin_t + idx * row_h
        y_mid = y0 + row_h * 0.55
        draw.text((16, int(y_mid - 8)), name, fill=(170, 180, 180))
        draw.line((margin_l, int(y_mid), width - margin_r, int(y_mid)), fill=(35, 42, 42))
        if len(sig) == 0:
            continue
        step = max(1, int(math.ceil(len(sig) / plot_w)))
        xs = np.arange(0, len(sig), step)
        ys = sig[xs]
        pts = []
        for x, y in zip(xs, ys):
            px = margin_l + int((x / max(1, n_frames - 1)) * plot_w)
            py = int(y_mid - float(y) * row_h * 0.45)
            pts.append((px, py))
        if len(pts) >= 2:
            draw.line(pts, fill=colors.get(name, (200, 220, 220)), width=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)


def analyze(fps: int = config.FPS, output: Path = config.SIGNALS_PATH, plot_path: Path | None = config.SIGNALS_PLOT_PATH) -> Path:
    ensure_dirs()
    missing = [str(path) for path in config.STEMS.values() if not path.exists()]
    if missing:
        raise FileNotFoundError("Missing stem files:\n" + "\n".join(missing))

    durations = {name: duration(path) for name, path in config.STEMS.items()}
    total_duration = max(durations.values())
    n_frames = int(math.ceil(total_duration * fps))
    times = np.arange(n_frames, dtype=np.float32) / float(fps)
    latency_frames = int(round(config.LATENCY_MS / 1000.0 * fps))
    face_b_delay_frames = int(round(config.FACE_B_DELAY_MS / 1000.0 * fps))

    arrays: dict[str, np.ndarray] = {}
    for stem_name, path in config.STEMS.items():
        y, sr = load_mono(path, target_sr=config.ANALYSIS_SR)
        rms_raw = frame_rms(y, sr, times, config.RMS_WINDOW_SECONDS)
        rms = _process_signal(rms_raw, fps, latency_frames)
        onset = _process_signal(onset_from_envelope(rms_raw), fps, latency_frames, percentile=99.0)
        centroid = frame_centroid(y, sr, times, config.RMS_WINDOW_SECONDS)
        centroid = _process_signal(centroid, fps, latency_frames, percentile=95.0)
        slow = exp_lowpass(rms, fps, config.SLOW_LP_SECONDS)

        if stem_name == "vocals":
            arrays["vocals_rms"] = rms
            arrays["vocals_onset"] = onset
            arrays["vocals_centroid"] = centroid
            arrays["vocals_rms_lp"] = slow
            arrays["vocals_delayed_rms"] = delay_signal(rms, face_b_delay_frames)
        elif stem_name == "drums":
            arrays["drums_onset"] = onset
            arrays["drums_rms"] = rms
            fast_env = frame_rms(y, sr, times, config.DRUMS_RMS_WINDOW_SECONDS)
            pulse_raw = onset_from_envelope(fast_env)
            arrays["drums_pulse"] = _process_pulse(
                pulse_raw,
                fps,
                latency_frames,
                config.DRUMS_ATTACK_FRAMES,
                config.DRUMS_RELEASE_FRAMES,
            )
        elif stem_name == "bass":
            lowband = frame_lowband(y, sr, times, config.RMS_WINDOW_SECONDS * 1.6, config.BASS_CUTOFF_HZ)
            arrays["bass_rms"] = rms
            arrays["bass_lowband"] = _process_signal(lowband, fps, latency_frames, percentile=98.0)
        elif stem_name == "guitar":
            arrays["guitar_rms"] = rms
            arrays["guitar_centroid"] = centroid
        elif stem_name == "keyboard":
            arrays["keys_onset"] = onset
            arrays["keys_rms"] = rms
        elif stem_name == "strings":
            arrays["strings_rms"] = rms
            arrays["strings_rms_lp"] = slow
        elif stem_name == "synth":
            arrays["synth_rms"] = rms
            arrays["synth_rms_lp"] = slow

    meta = {
        "fps": fps,
        "n_frames": n_frames,
        "duration": total_duration,
        "analysis_sr": config.ANALYSIS_SR,
        "latency_ms": config.LATENCY_MS,
        "face_b_delay_ms": config.FACE_B_DELAY_MS,
        "stem_durations": {name: round(value, 6) for name, value in durations.items()},
    }
    arrays["meta_json"] = json_array(meta)
    output.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(output, **arrays)

    if plot_path:
        plot_keys = [
            "vocals_rms",
            "guitar_rms",
            "strings_rms",
            "bass_lowband",
            "drums_onset",
            "keys_onset",
            "synth_rms_lp",
        ]
        _draw_signal_plot(plot_path, {key: arrays[key] for key in plot_keys if key in arrays}, n_frames)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze stems into frame-rate visual control signals.")
    parser.add_argument("--fps", type=int, default=config.FPS, help="Analysis/render frame rate.")
    parser.add_argument("--output", type=Path, default=config.SIGNALS_PATH, help="Output .npz path.")
    parser.add_argument("--no-plot", action="store_true", help="Skip writing a debug signal plot.")
    args = parser.parse_args()
    output = analyze(fps=args.fps, output=args.output, plot_path=None if args.no_plot else config.SIGNALS_PLOT_PATH)
    print(f"Wrote {output}")


if __name__ == "__main__":
    main()