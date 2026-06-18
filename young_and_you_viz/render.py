from __future__ import annotations

import argparse
import math
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

from . import config
from .animate import RenderPayload, VisualizerAnimator
from .utils import area_downsample_2x, cover_resize_image, ensure_dirs, parse_time, write_png


def _parse_resolution(text: str) -> tuple[int, int]:
    if "x" not in text.lower():
        raise argparse.ArgumentTypeError("Resolution must look like 2560x1440")
    w, h = text.lower().split("x", 1)
    return int(w), int(h)


def _shift_zero(img: np.ndarray, dx: int, dy: int) -> np.ndarray:
    if dx == 0 and dy == 0:
        return img
    out = np.zeros_like(img)
    h, w = img.shape[:2]
    src_x0 = max(0, -dx)
    src_x1 = min(w, w - dx)
    dst_x0 = max(0, dx)
    dst_x1 = min(w, w + dx)
    src_y0 = max(0, -dy)
    src_y1 = min(h, h - dy)
    dst_y0 = max(0, dy)
    dst_y1 = min(h, h + dy)
    if src_x1 > src_x0 and src_y1 > src_y0:
        out[dst_y0:dst_y1, dst_x0:dst_x1] = img[src_y0:src_y1, src_x0:src_x1]
    return out


class NumpyRenderer:
    def __init__(
        self,
        resolution: tuple[int, int],
        source_resolution: tuple[int, int],
        supersample: int = config.SUPERSAMPLE,
        plate_path: Path = config.PLATE_PATH,
        seed: int = config.RANDOM_SEED,
    ) -> None:
        self.resolution = resolution
        self.source_resolution = source_resolution
        self.supersample = supersample
        self.width, self.height = resolution
        self.ss_width = self.width * supersample
        self.ss_height = self.height * supersample
        self.rng = np.random.default_rng(seed)
        plate_paths = tuple(getattr(config, "PLATE_SEQUENCE", (plate_path,))) or (plate_path,)
        self.plate_sequence = [
            cover_resize_image(path, (self.ss_width, self.ss_height)).astype(np.float32) * config.PLATE_DARKEN
            for path in plate_paths
        ]
        self.base_plate = self.plate_sequence[0]
        self.hilite_masks = [self._make_hilite_mask(plate) for plate in self.plate_sequence]
        self.glow_srcs = [self._make_glow_src(plate, mask) for plate, mask in zip(self.plate_sequence, self.hilite_masks)]
        self.hilite_mask = self.hilite_masks[0]
        self.glow_src = self.glow_srcs[0]
        self.sink = self._make_sink()
        self.vignette = self._make_vignette()
        self.trail = np.zeros((self.ss_height, self.ss_width), dtype=np.float32)
        self.scale = np.array(
            [
                self.width / max(1, source_resolution[0]) * supersample,
                self.height / max(1, source_resolution[1]) * supersample,
            ],
            dtype=np.float32,
        )
        # Point cloud is resolution-invariant relative to a reference resolution:
        # res_scale grows the point/bloom blur so coverage holds, density_comp
        # (= area ratio) restores brightness lost to spreading the fixed point
        # count over more pixels. Both are 1.0 when rendering at the reference.
        ref_ss_w = max(1, config.REFERENCE_RESOLUTION[0] * supersample)
        ref_ss_h = max(1, config.REFERENCE_RESOLUTION[1] * supersample)
        self.density_comp = float((self.ss_width * self.ss_height) / (ref_ss_w * ref_ss_h))
        self.res_scale = float(math.sqrt(self.density_comp))
        self._init_ambient_particles()

    def _plate_mix_weight(self, frame: int, transition: tuple[float, float]) -> float:
        start_s, end_s = transition
        t = (frame / max(1, config.FPS) - start_s) / max(1e-6, end_s - start_s)
        t = float(np.clip(t, 0.0, 1.0))
        return t * t * (3.0 - 2.0 * t)

    def _plate_for_frame(self, frame: int) -> np.ndarray:
        plate = self.plate_sequence[0]
        transitions = tuple(getattr(config, "PLATE_TRANSITIONS", ()))
        for idx, transition in enumerate(transitions, start=1):
            if idx >= len(self.plate_sequence):
                break
            w = self._plate_mix_weight(frame, transition)
            if w <= 0.0:
                break
            plate = plate * (1.0 - w) + self.plate_sequence[idx] * w
        return plate

    def _blend_sequence_for_frame(self, frame: int, sequence: list[np.ndarray]) -> np.ndarray:
        value = sequence[0]
        transitions = tuple(getattr(config, "PLATE_TRANSITIONS", ()))
        for idx, transition in enumerate(transitions, start=1):
            if idx >= len(sequence):
                break
            w = self._plate_mix_weight(frame, transition)
            if w <= 0.0:
                break
            value = value * (1.0 - w) + sequence[idx] * w
        return value

    def _make_hilite_mask(self, plate: np.ndarray) -> np.ndarray:
        # Luminance key over the (already-darkened) plate: 0 in the dark swamp,
        # ramping to 1 across the misty/filigree highlights.
        lum = plate @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
        t0 = config.PLATE_DRUM_HILIGHT_THRESHOLD
        t1 = t0 + max(1e-4, config.PLATE_DRUM_HILIGHT_KNEE)
        m = np.clip((lum - t0) / (t1 - t0), 0.0, 1.0)
        m = m * m * (3.0 - 2.0 * m)  # smoothstep
        return m.astype(np.float32)

    def _make_glow_src(self, plate: np.ndarray, mask: np.ndarray) -> np.ndarray:
        # The light pixels, blurred into soft halos, in their own (cool) color.
        # Added back per kick this reads as the mist glowing outward. Precomputed
        # once; the per-frame cost is just a scalar multiply + add.
        sigma = max(1.0, config.PLATE_DRUM_GLOW_RADIUS_FRAC * self.ss_height)
        colored = plate * mask[..., None]
        glow = np.empty_like(colored)
        for ch in range(colored.shape[2]):
            glow[..., ch] = ndi.gaussian_filter(colored[..., ch], sigma=sigma, mode="constant")
        return glow.astype(np.float32)

    def _make_sink(self) -> np.ndarray:
        y = np.linspace(0.0, 1.0, self.ss_height, dtype=np.float32)[:, None]
        x = np.linspace(0.0, 1.0, self.ss_width, dtype=np.float32)[None, :]
        cx, cy = config.FACE_CENTER
        rx = config.SINK_RADIUS_X
        ry = config.SINK_RADIUS_Y
        g = np.exp(-(((x - cx) ** 2) / (2.0 * rx * rx) + ((y - cy) ** 2) / (2.0 * ry * ry)))
        return (1.0 - config.SINK_STRENGTH * g).astype(np.float32)

    def _make_vignette(self) -> np.ndarray:
        y = np.linspace(-1.0, 1.0, self.height, dtype=np.float32)[:, None]
        x = np.linspace(-1.0, 1.0, self.width, dtype=np.float32)[None, :]
        r = np.sqrt((x * 0.92) ** 2 + (y * 1.18) ** 2)
        v = 1.0 - config.VIGNETTE_STRENGTH * np.clip((r - 0.18) / 0.95, 0.0, 1.0) ** 1.7
        return v[..., None].astype(np.float32)

    def _init_ambient_particles(self) -> None:
        n = int(config.AMBIENT_PARTICLES)
        self.ambient_pos = np.zeros((n, 2), dtype=np.float32)
        self.ambient_vel = np.zeros((n, 2), dtype=np.float32)
        self.ambient_phase = np.zeros(n, dtype=np.float32)
        self.ambient_bright = np.zeros(n, dtype=np.float32)
        if n <= 0:
            return
        lum = self.base_plate @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
        weights = (0.18 + np.clip(lum, 0.0, 1.0) ** 1.7).reshape(-1).astype(np.float64)
        weights /= weights.sum()
        idx = self.rng.choice(weights.size, size=n, replace=True, p=weights)
        y = idx // self.ss_width
        x = idx % self.ss_width
        self.ambient_pos[:, 0] = x + self.rng.uniform(-0.5, 0.5, size=n)
        self.ambient_pos[:, 1] = y + self.rng.uniform(-0.5, 0.5, size=n)
        angle = self.rng.uniform(0.0, np.pi * 2.0, size=n).astype(np.float32)
        speed = config.AMBIENT_SPEED_PX * self.supersample * self.rng.uniform(0.35, 1.0, size=n).astype(np.float32)
        self.ambient_vel[:, 0] = np.cos(angle) * speed
        self.ambient_vel[:, 1] = np.sin(angle) * speed
        self.ambient_phase = self.rng.uniform(0.0, np.pi * 2.0, size=n).astype(np.float32)
        local_lum = lum[y, x]
        self.ambient_bright = (config.AMBIENT_BRIGHTNESS * (0.35 + local_lum * 1.15)).astype(np.float32)

    def _animated_plate(self, frame: int, scalars: dict[str, float]) -> np.ndarray:
        plate = self._plate_for_frame(frame)
        hilite_mask = self._blend_sequence_for_frame(frame, self.hilite_masks)
        glow_src = self._blend_sequence_for_frame(frame, self.glow_srcs)
        if config.POST.get("plate_warp", True):
            haze = scalars.get("synth_haze", 0.0)
            bass = scalars.get("bass_water", 0.0)
            amount = config.PLATE_WARP_PX * self.supersample * (0.25 + haze)
            phase = frame * 0.053
            dx = int(round(math.cos(phase * 0.73) * amount * 0.22))
            dy = int(round(math.sin(phase * 0.51) * amount * 0.12))
            plate = _shift_zero(plate, dx, dy)
            water_y = int(self.ss_height * config.WATER_START_FRACTION)
            water_shift = int(round(math.sin(phase * 0.9) * config.WATER_DRIFT_PX * self.supersample * (0.25 + bass)))
            if water_shift:
                plate = plate.copy()
                plate[water_y:] = _shift_zero(plate[water_y:], water_shift, 0)
        plate = plate * self.sink[..., None]
        if config.POST.get("plate_drum_lift", True):
            drums_plate = scalars.get("drums_plate", 0.0)
            if drums_plate > 0.0:
                if config.PLATE_DRUM_LIFT > 0.0:
                    plate = plate * (1.0 + hilite_mask[..., None] * (config.PLATE_DRUM_LIFT * drums_plate))
                if config.PLATE_DRUM_GLOW > 0.0:
                    plate = plate + glow_src * (config.PLATE_DRUM_GLOW * drums_plate)
        return plate

    def _point_buffer(self, payload: RenderPayload) -> np.ndarray:
        acc = np.zeros((self.ss_height, self.ss_width), dtype=np.float32)
        rng = np.random.default_rng(config.RANDOM_SEED + payload.frame * 65537)
        layers = (
            (payload.home, payload.home_bright, config.HOME_GHOST_NOISE, config.HOME_GHOST_DROPOUT),
            (payload.ghost_pos, payload.ghost_bright, config.GHOST_NOISE, config.GHOST_DROPOUT),
            (payload.pos_b, payload.bright_b, config.POINT_NOISE, 0.025 + 0.09 * payload.scalars.get("total_scatter", 0.0)),
            (payload.pos_a, payload.bright_a, config.POINT_NOISE, 0.025 + 0.09 * payload.scalars.get("total_scatter", 0.0)),
        )
        for pos, brightness, noise_amount, dropout_amount in layers:
            p = pos * self.scale
            x = np.rint(p[:, 0]).astype(np.int32)
            y = np.rint(p[:, 1]).astype(np.int32)
            valid = (x >= 0) & (x < self.ss_width) & (y >= 0) & (y < self.ss_height)
            if valid.any():
                noise = rng.normal(1.0, noise_amount, size=int(valid.sum())).astype(np.float32)
                noise = np.clip(noise, 0.08, 1.9)
                dropout = rng.random(int(valid.sum())) > dropout_amount
                b = brightness[valid] * noise * dropout.astype(np.float32)
                np.add.at(acc, (y[valid], x[valid]), b)
        sigma = max(0.35, config.POINT_SIGMA_PX * self.supersample * self.res_scale)
        acc = ndi.gaussian_filter(acc, sigma=sigma, mode="constant")
        acc = np.clip(acc * config.FACE_EXPOSURE * self.density_comp, 0.0, 4.0)
        trail_amount = payload.scalars.get("guitar_trail", 0.0)
        self.trail = self.trail * config.TRAIL_DECAY + acc * trail_amount
        return acc + self.trail * 0.12

    def _ambient_buffer(self, frame: int) -> np.ndarray:
        if len(self.ambient_pos) == 0:
            return np.zeros((self.ss_height, self.ss_width), dtype=np.float32)
        t = frame * 0.013
        pos = self.ambient_pos + self.ambient_vel * frame
        pos = pos.copy()
        pos[:, 0] += np.sin(self.ambient_phase + t) * self.supersample * 1.2
        pos[:, 1] += np.cos(self.ambient_phase * 1.37 + t * 0.71) * self.supersample * 0.85
        pos[:, 0] = np.mod(pos[:, 0], self.ss_width)
        pos[:, 1] = np.mod(pos[:, 1], self.ss_height)
        x = np.floor(pos[:, 0]).astype(np.int32)
        y = np.floor(pos[:, 1]).astype(np.int32)
        x = np.clip(x, 0, self.ss_width - 1)
        y = np.clip(y, 0, self.ss_height - 1)
        rng = np.random.default_rng(config.RANDOM_SEED + frame * 45007 + 29)
        keep = rng.random(len(x)) > config.AMBIENT_DROPOUT
        if not keep.any():
            return np.zeros((self.ss_height, self.ss_width), dtype=np.float32)
        noise = rng.normal(1.0, config.AMBIENT_NOISE, size=int(keep.sum())).astype(np.float32)
        noise = np.clip(noise, 0.05, 1.8)
        acc = np.zeros((self.ss_height, self.ss_width), dtype=np.float32)
        np.add.at(acc, (y[keep], x[keep]), self.ambient_bright[keep] * noise)
        sigma = max(0.35, config.POINT_SIGMA_PX * self.supersample * self.res_scale * 0.82)
        return ndi.gaussian_filter(acc, sigma=sigma, mode="constant")

    def _bloom(self, point_rgb: np.ndarray, scalars: dict[str, float]) -> np.ndarray:
        if not config.POST.get("bloom", True):
            return np.zeros_like(point_rgb)
        strength = config.BLOOM_GAIN * (0.2 + scalars.get("guitar_bloom", 0.0) + scalars.get("strings_glow", 0.0))
        width = config.BLOOM_SIGMA_PX * self.supersample * self.res_scale * (1.0 + scalars.get("strings_width", 0.0) * 0.8)
        bloom = np.zeros_like(point_rgb, dtype=np.float32)
        for ch in range(3):
            bloom[..., ch] = ndi.gaussian_filter(point_rgb[..., ch], sigma=width, mode="constant")
        return bloom * strength

    def _apply_aberration(self, img: np.ndarray, scatter: float) -> np.ndarray:
        if not config.POST.get("aberration", True):
            return img
        px = int(round(config.ABERRATION_MAX_PX * self.supersample * scatter))
        if px <= 0:
            return img
        out = img.copy()
        out[..., 0] = _shift_zero(img[..., 0], px, 0)
        out[..., 2] = _shift_zero(img[..., 2], -px, 0)
        return out

    def _apply_dither(self, img: np.ndarray) -> np.ndarray:
        if not config.POST.get("dither", True):
            return img
        bayer = np.array(
            [
                [0, 8, 2, 10],
                [12, 4, 14, 6],
                [3, 11, 1, 9],
                [15, 7, 13, 5],
            ],
            dtype=np.float32,
        )
        bayer = (bayer / 15.0 - 0.5) * config.DITHER_STRENGTH
        reps_y = int(math.ceil(img.shape[0] / 4))
        reps_x = int(math.ceil(img.shape[1] / 4))
        pattern = np.tile(bayer, (reps_y, reps_x))[: img.shape[0], : img.shape[1]]
        return img + pattern[..., None]

    def _tonemap(self, img: np.ndarray) -> np.ndarray:
        img = np.maximum(0.0, img - config.BLACK_POINT)
        img = 1.0 - np.exp(-img * config.EXPOSURE)
        img = np.clip(img, 0.0, 1.0)
        img = np.power(img, 1.0 / config.GAMMA)
        return img.astype(np.float32)

    def _post_output(self, img: np.ndarray, frame: int, scalars: dict[str, float]) -> np.ndarray:
        if config.POST.get("vignette", True):
            img = img * self.vignette
        if config.POST.get("grain", True):
            grain_strength = config.GRAIN_BASE + config.GRAIN_GAIN * scalars.get("drums_grain", 0.0)
            rng = np.random.default_rng(config.RANDOM_SEED + frame * 104729)
            grain = rng.normal(0.0, grain_strength, size=img.shape).astype(np.float32)
            img = img + grain
        if config.POST.get("letterbox", True):
            bar = int(round(self.height * config.LETTERBOX_FRACTION))
            if bar > 0:
                img[:bar] *= 0.02
                img[-bar:] *= 0.02
        return np.clip(img, 0.0, 1.0)

    def render(self, payload: RenderPayload) -> np.ndarray:
        plate = self._animated_plate(payload.frame, payload.scalars)
        points = self._point_buffer(payload)
        ambient = self._ambient_buffer(payload.frame)
        point_rgb = points[..., None] * np.array(config.POINT_COLOR, dtype=np.float32)
        ambient_rgb = ambient[..., None] * np.array(config.POINT_COLOR, dtype=np.float32)
        img = plate + ambient_rgb + point_rgb + self._bloom(point_rgb, payload.scalars)
        img = self._apply_aberration(img, payload.scalars.get("total_scatter", 0.0))
        img = self._apply_dither(img)
        img = area_downsample_2x(img)
        img = self._tonemap(img)
        return self._post_output(img, payload.frame, payload.scalars)


def render_range(
    start_frame: int = 0,
    end_frame: int | None = None,
    resolution: tuple[int, int] = config.RESOLUTION,
    frames_dir: Path = config.FRAMES_DIR,
    force: bool = False,
    max_frames: int | None = None,
    renumber_from_zero: bool = False,
) -> None:
    ensure_dirs()
    if not config.CLOUD_PATH.exists():
        raise FileNotFoundError(f"Missing {config.CLOUD_PATH}. Run: python -m young_and_you_viz.extract_cloud")
    if not config.SIGNALS_PATH.exists():
        raise FileNotFoundError(f"Missing {config.SIGNALS_PATH}. Run: python -m young_and_you_viz.analyze")
    animator = VisualizerAnimator()
    source_resolution = tuple(animator.cloud_meta.get("output_resolution", list(config.RESOLUTION)))
    renderer = NumpyRenderer(resolution=resolution, source_resolution=source_resolution)
    total = animator.n_frames
    start = max(0, start_frame)
    end = total if end_frame is None else min(total, max(start, end_frame))
    if max_frames is not None:
        end = min(end, start + max_frames)
    frames_dir.mkdir(parents=True, exist_ok=True)
    for frame in range(end):
        payload = animator.step(frame)
        if frame < start:
            continue
        out_index = frame - start if renumber_from_zero else frame
        out_path = frames_dir / f"frame_{out_index:06d}.png"
        if out_path.exists() and not force:
            continue
        img = renderer.render(payload)
        write_png(out_path, img)
        print(f"Wrote {out_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Render visualizer frames.")
    parser.add_argument("--start", default=None, help="Start time, e.g. 0:48 or frame number with --frame-units.")
    parser.add_argument("--end", default=None, help="End time, e.g. 1:08 or frame number with --frame-units.")
    parser.add_argument("--frame-units", action="store_true", help="Treat --start/--end as frame numbers.")
    parser.add_argument("--resolution", type=_parse_resolution, default=config.RESOLUTION, help="Output resolution, e.g. 2560x1440.")
    parser.add_argument("--frames-dir", type=Path, default=config.FRAMES_DIR, help="Directory for PNG frames.")
    parser.add_argument("--force", action="store_true", help="Overwrite existing frames.")
    parser.add_argument("--max-frames", type=int, default=None, help="Render at most this many frames.")
    args = parser.parse_args()

    fps = config.FPS
    if args.frame_units:
        start_frame = int(args.start or 0)
        end_frame = int(args.end) if args.end is not None else None
    else:
        start_frame = int(math.floor((parse_time(args.start) or 0.0) * fps))
        end_seconds = parse_time(args.end)
        end_frame = int(math.ceil(end_seconds * fps)) if end_seconds is not None else None
    render_range(
        start_frame=start_frame,
        end_frame=end_frame,
        resolution=args.resolution,
        frames_dir=args.frames_dir,
        force=args.force,
        max_frames=args.max_frames,
    )


if __name__ == "__main__":
    main()
