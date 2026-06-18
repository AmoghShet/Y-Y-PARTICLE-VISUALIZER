from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage as ndi

from . import config
from .utils import ensure_dirs, json_array


def _weighted_sample_points(mask: np.ndarray, brightness: np.ndarray, target_points: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    ys, xs = np.where(mask)
    if len(xs) < config.MIN_POINTS:
        raise ValueError(f"Only found {len(xs)} source pixels; check alpha threshold or face asset.")
    weights = np.clip(brightness[ys, xs], 0.02, 1.0).astype(np.float64)
    weights = np.power(weights, 1.25)
    weights = weights / weights.sum()
    count = min(target_points, len(xs))
    rng = np.random.default_rng(seed)
    chosen = rng.choice(len(xs), size=count, replace=False, p=weights)
    src_xy = np.column_stack([xs[chosen], ys[chosen]]).astype(np.float32)
    point_brightness = brightness[ys[chosen], xs[chosen]].astype(np.float32)
    return src_xy, point_brightness


def _label_regions(src_xy: np.ndarray, brightness: np.ndarray, mask: np.ndarray, bbox: tuple[int, int, int, int]) -> np.ndarray:
    x0, y0, x1, y1 = bbox
    w = max(1, x1 - x0)
    h = max(1, y1 - y0)
    nx = (src_xy[:, 0] - x0) / w
    ny = (src_xy[:, 1] - y0) / h
    local_density = ndi.uniform_filter(mask.astype(np.float32), size=17)
    density = local_density[src_xy[:, 1].astype(int), src_xy[:, 0].astype(int)]

    region = np.full(len(src_xy), config.CHEEK, dtype=np.uint8)
    left_wisp = (nx < 0.30) | ((nx < 0.46) & (density < 0.22))
    glasses = (
        (ny > 0.35)
        & (ny < 0.65)
        & (nx > 0.34)
        & (nx < 0.94)
        & (brightness > np.percentile(brightness, 58))
    )
    region[left_wisp] = config.LEFT_WISP
    region[glasses] = config.GLASSES
    return region


def _map_to_render_space(src_xy: np.ndarray, bbox: tuple[int, int, int, int], resolution: tuple[int, int]) -> tuple[np.ndarray, dict]:
    out_w, out_h = resolution
    x0, y0, x1, y1 = bbox
    bbox_w = max(1, x1 - x0)
    bbox_h = max(1, y1 - y0)
    source_center = np.array([(x0 + x1) * 0.5, (y0 + y1) * 0.5], dtype=np.float32)
    target_center = np.array([out_w * config.FACE_CENTER[0], out_h * config.FACE_CENTER[1]], dtype=np.float32)
    scale = (out_h * config.FACE_HEIGHT_FRACTION) / float(bbox_h)
    home = (src_xy - source_center) * scale + target_center
    meta = {
        "source_bbox": [int(x0), int(y0), int(x1), int(y1)],
        "source_center": [float(source_center[0]), float(source_center[1])],
        "face_scale": float(scale),
        "output_resolution": [int(out_w), int(out_h)],
        "face_height_fraction": config.FACE_HEIGHT_FRACTION,
        "face_bbox_render": [
            float((x0 - source_center[0]) * scale + target_center[0]),
            float((y0 - source_center[1]) * scale + target_center[1]),
            float((x1 - source_center[0]) * scale + target_center[0]),
            float((y1 - source_center[1]) * scale + target_center[1]),
        ],
    }
    return home.astype(np.float32), meta


def _write_debug(path: Path, home: np.ndarray, region: np.ndarray, resolution: tuple[int, int]) -> None:
    debug_w = 1280
    debug_h = int(round(debug_w * resolution[1] / resolution[0]))
    sx = debug_w / resolution[0]
    sy = debug_h / resolution[1]
    img = Image.new("RGB", (debug_w, debug_h), (5, 7, 7))
    draw = ImageDraw.Draw(img)
    colors = {
        config.LEFT_WISP: (100, 210, 230),
        config.CHEEK: (185, 225, 240),
        config.GLASSES: (245, 245, 230),
    }
    for label, color in colors.items():
        pts = home[region == label]
        xy = np.column_stack([pts[:, 0] * sx, pts[:, 1] * sy]).astype(int)
        for x, y in xy:
            if 0 <= x < debug_w and 0 <= y < debug_h:
                img.putpixel((int(x), int(y)), color)
    legend_y = 18
    for label, name in config.REGION_NAMES.items():
        color = colors[label]
        draw.rectangle((18, legend_y, 34, legend_y + 16), fill=color)
        draw.text((42, legend_y), name, fill=(210, 220, 220))
        legend_y += 24
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)


def extract_cloud(
    face_path: Path = config.FACE_PATH,
    output: Path = config.CLOUD_PATH,
    target_points: int = config.TARGET_POINTS,
    resolution: tuple[int, int] = config.RESOLUTION,
    seed: int = config.RANDOM_SEED,
    debug_path: Path | None = config.CLOUD_DEBUG_PATH,
) -> Path:
    ensure_dirs()
    image = Image.open(face_path).convert("RGBA")
    rgba = np.asarray(image, dtype=np.float32)
    alpha = rgba[..., 3] / 255.0
    rgb = rgba[..., :3] / 255.0
    brightness = np.clip(rgb.max(axis=2), 0.0, 1.0)
    brightness = np.power(brightness, config.BRIGHTNESS_GAMMA)
    mask = alpha > (config.ALPHA_THRESHOLD / 255.0)
    if not mask.any():
        raise ValueError(f"No alpha pixels found in {face_path}")

    ys, xs = np.where(mask)
    bbox = (int(xs.min()), int(ys.min()), int(xs.max() + 1), int(ys.max() + 1))
    src_xy, point_brightness = _weighted_sample_points(mask, brightness, target_points, seed)
    region = _label_regions(src_xy, point_brightness, mask, bbox)
    home, meta = _map_to_render_space(src_xy, bbox, resolution)
    meta.update(
        {
            "source_path": str(face_path),
            "n": int(len(home)),
            "target_points": int(target_points),
            "alpha_pixels": int(mask.sum()),
            "seed": int(seed),
            "region_counts": {
                config.REGION_NAMES[int(label)]: int((region == label).sum())
                for label in np.unique(region)
            },
            "extraction": "weighted_alpha_brightness_sampling",
        }
    )

    output.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        output,
        home=home,
        brightness=point_brightness.astype(np.float32),
        region=region.astype(np.uint8),
        source_xy=src_xy.astype(np.float32),
        meta_json=json_array(meta),
    )
    if debug_path:
        _write_debug(debug_path, home, region, resolution)
    return output


def _parse_resolution(text: str) -> tuple[int, int]:
    if "x" not in text.lower():
        raise argparse.ArgumentTypeError("Resolution must look like 2560x1440")
    w, h = text.lower().split("x", 1)
    return int(w), int(h)


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract the transparent face into a point cloud.")
    parser.add_argument("--face", type=Path, default=config.FACE_PATH, help="Transparent face PNG.")
    parser.add_argument("--output", type=Path, default=config.CLOUD_PATH, help="Output cloud .npz.")
    parser.add_argument("--points", type=int, default=config.TARGET_POINTS, help="Number of sampled points.")
    parser.add_argument("--resolution", type=_parse_resolution, default=config.RESOLUTION, help="Render resolution, e.g. 2560x1440.")
    parser.add_argument("--no-debug", action="store_true", help="Skip debug overlay image.")
    args = parser.parse_args()
    output = extract_cloud(
        face_path=args.face,
        output=args.output,
        target_points=args.points,
        resolution=args.resolution,
        debug_path=None if args.no_debug else config.CLOUD_DEBUG_PATH,
    )
    print(f"Wrote {output}")


if __name__ == "__main__":
    main()

