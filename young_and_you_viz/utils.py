from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path
from typing import Iterable

import numpy as np
from PIL import Image

from . import config


def ensure_dirs() -> None:
    for path in (config.CACHE_DIR, config.FRAMES_DIR, config.OUT_DIR, config.PREVIEW_DIR):
        path.mkdir(parents=True, exist_ok=True)


def parse_time(value: str | float | int | None) -> float | None:
    if value is None:
        return None
    if isinstance(value, (float, int)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    parts = text.split(":")
    if len(parts) == 1:
        return float(parts[0])
    if len(parts) == 2:
        minutes, seconds = parts
        return float(minutes) * 60.0 + float(seconds)
    if len(parts) == 3:
        hours, minutes, seconds = parts
        return float(hours) * 3600.0 + float(minutes) * 60.0 + float(seconds)
    raise ValueError(f"Unsupported time value: {value!r}")


def time_to_frame(seconds: float | None, fps: int) -> int | None:
    if seconds is None:
        return None
    return max(0, int(math.floor(seconds * fps)))


def save_meta_npz(path: Path, **arrays: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, **arrays)


def load_npz_meta(npz: np.lib.npyio.NpzFile) -> dict:
    if "meta_json" not in npz:
        return {}
    raw = npz["meta_json"]
    text = str(raw.item() if raw.shape == () else raw)
    return json.loads(text)


def json_array(value: object) -> np.ndarray:
    return np.array(json.dumps(value), dtype=object)


def normalize01(x: np.ndarray, percentile: float = 98.0) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    if x.size == 0:
        return x
    finite = x[np.isfinite(x)]
    if finite.size == 0:
        return np.zeros_like(x, dtype=np.float32)
    floor = float(np.percentile(finite, 5))
    high = float(np.percentile(finite, percentile))
    if high <= floor + 1e-12:
        high = float(finite.max())
    if high <= floor + 1e-12:
        return np.zeros_like(x, dtype=np.float32)
    y = (x - floor) / (high - floor)
    return np.clip(y, 0.0, 1.0).astype(np.float32)


def apply_curve(x: np.ndarray | float, gain: float = 1.0, gamma: float = 1.0, floor: float = 0.0, ceil: float = 1.0):
    y = np.clip(np.asarray(x, dtype=np.float32), 0.0, 1.0)
    y = np.power(y, gamma) * gain
    return np.clip(y, floor, ceil)


def delay_signal(x: np.ndarray, frames: int) -> np.ndarray:
    if frames <= 0:
        return x.astype(np.float32, copy=True)
    out = np.zeros_like(x, dtype=np.float32)
    out[frames:] = x[:-frames]
    return out


def asymmetric_follow(x: np.ndarray, attack_frames: int, release_frames: int) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    if x.size == 0:
        return x
    attack = 1.0 / max(1, attack_frames)
    release = 1.0 / max(1, release_frames)
    y = np.empty_like(x, dtype=np.float32)
    y[0] = x[0]
    for i in range(1, len(x)):
        a = attack if x[i] >= y[i - 1] else release
        y[i] = y[i - 1] + (x[i] - y[i - 1]) * a
    return np.clip(y, 0.0, 1.0)


def cover_resize_image(path: Path, size: tuple[int, int]) -> np.ndarray:
    img = Image.open(path).convert("RGB")
    target_w, target_h = size
    src_w, src_h = img.size
    scale = max(target_w / src_w, target_h / src_h)
    resized = img.resize((int(round(src_w * scale)), int(round(src_h * scale))), Image.Resampling.LANCZOS)
    left = (resized.width - target_w) // 2
    top = (resized.height - target_h) // 2
    cropped = resized.crop((left, top, left + target_w, top + target_h))
    arr = np.asarray(cropped, dtype=np.float32) / 255.0
    return arr


def area_downsample_2x(img: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    h2 = h - (h % 2)
    w2 = w - (w % 2)
    cropped = img[:h2, :w2]
    if img.ndim == 2:
        return cropped.reshape(h2 // 2, 2, w2 // 2, 2).mean(axis=(1, 3))
    return cropped.reshape(h2 // 2, 2, w2 // 2, 2, img.shape[2]).mean(axis=(1, 3))


def write_png(path: Path, img: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    arr = np.clip(img * 255.0 + 0.5, 0, 255).astype(np.uint8)
    Image.fromarray(arr, mode="RGB").save(path, optimize=False)


def run_ffmpeg(args: Iterable[str]) -> None:
    subprocess.run(list(args), check=True)

