from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import config
from .utils import apply_curve, load_npz_meta


@dataclass
class RenderPayload:
    frame: int
    home: np.ndarray
    home_bright: np.ndarray
    pos_a: np.ndarray
    bright_a: np.ndarray
    pos_b: np.ndarray
    bright_b: np.ndarray
    ghost_pos: np.ndarray
    ghost_bright: np.ndarray
    scalars: dict[str, float]


class VisualizerAnimator:
    def __init__(self, cloud_path=config.CLOUD_PATH, signals_path=config.SIGNALS_PATH, seed=config.RANDOM_SEED):
        self.cloud_npz = np.load(cloud_path, allow_pickle=True)
        self.signals_npz = np.load(signals_path, allow_pickle=True)
        self.cloud_meta = load_npz_meta(self.cloud_npz)
        self.signals_meta = load_npz_meta(self.signals_npz)
        self.home = self.cloud_npz["home"].astype(np.float32)
        self.brightness = self.cloud_npz["brightness"].astype(np.float32)
        self.region = self.cloud_npz["region"].astype(np.uint8)
        self.n = len(self.home)
        self.rng = np.random.default_rng(seed)
        self.seed = seed

        self.region_weights = np.ones(self.n, dtype=np.float32)
        for label, weight in config.REGION_SCATTER_WEIGHTS.items():
            self.region_weights[self.region == label] = float(weight)
        self.region_drift_weights = np.ones(self.n, dtype=np.float32)
        for label, weight in config.REGION_DRIFT_WEIGHTS.items():
            self.region_drift_weights[self.region == label] = float(weight)
        self.region_curve_weights = np.ones(self.n, dtype=np.float32)
        for label, weight in config.REGION_CURVE_WEIGHTS.items():
            self.region_curve_weights[self.region == label] = float(weight)
        self.region_swim_weights = np.ones(self.n, dtype=np.float32)
        for label, weight in config.REGION_SWIM_WEIGHTS.items():
            self.region_swim_weights[self.region == label] = float(weight)
        center = self.home.mean(axis=0, keepdims=True)
        span = np.percentile(np.abs(self.home - center), 95, axis=0, keepdims=True)
        self.home_norm = ((self.home - center) / np.maximum(span, 1.0)).astype(np.float32)
        grid_w, grid_h = config.HOME_SWIM_GRID
        self.swim_grid_w = int(grid_w)
        self.swim_grid_h = int(grid_h)
        uv = np.clip((self.home_norm + 1.0) * 0.5, 0.0, 1.0)
        gx = uv[:, 0] * max(1, self.swim_grid_w - 1)
        gy = uv[:, 1] * max(1, self.swim_grid_h - 1)
        self.swim_x0 = np.floor(gx).astype(np.int32)
        self.swim_y0 = np.floor(gy).astype(np.int32)
        self.swim_x1 = np.clip(self.swim_x0 + 1, 0, self.swim_grid_w - 1)
        self.swim_y1 = np.clip(self.swim_y0 + 1, 0, self.swim_grid_h - 1)
        self.swim_fx = (gx - self.swim_x0).astype(np.float32)
        self.swim_fy = (gy - self.swim_y0).astype(np.float32)
        self.swim_field = np.zeros((self.swim_grid_h, self.swim_grid_w, 2), dtype=np.float32)
        self.swim_field_vel = np.zeros_like(self.swim_field)
        self.current_swim = np.zeros_like(self.home, dtype=np.float32)
        self.swim_field_frame = -1
        edge_score = np.linalg.norm(self.home_norm, axis=1)
        edge_cut = np.percentile(edge_score, config.GHOST_EDGE_PERCENTILE)
        edge_mask = (edge_score >= edge_cut) & (self.region != config.GLASSES)
        if not edge_mask.any():
            edge_mask = edge_score >= edge_cut
        self.ghost_edge_indices = np.where(edge_mask)[0]
        edge_weights = np.clip(edge_score[self.ghost_edge_indices] - edge_cut, 0.0, None) + 0.02
        edge_weights *= self.brightness[self.ghost_edge_indices] + 0.05
        edge_weights = edge_weights.astype(np.float64)
        edge_weights /= edge_weights.sum()
        self.ghost_edge_weights = edge_weights
        self.face_center = center.astype(np.float32)

        drift = self.rng.normal(0.0, 1.0, size=(self.n, 2)).astype(np.float32)
        drift[:, 0] -= config.DRIFT_LEFT_BIAS
        drift -= drift.mean(axis=0, keepdims=True)
        drift_norm = np.linalg.norm(drift, axis=1, keepdims=True)
        self.drift = drift / np.maximum(1e-6, drift_norm)
        self.drift_perp = np.column_stack((-self.drift[:, 1], self.drift[:, 0])).astype(np.float32)
        self.phase = self.rng.uniform(0.0, np.pi * 2.0, size=self.n).astype(np.float32)
        self.speed = self.rng.uniform(0.35, 1.15, size=self.n).astype(np.float32)
        self.curve_phase = self.rng.uniform(0.0, np.pi * 2.0, size=self.n).astype(np.float32)
        self.curve_speed = self.rng.uniform(0.55, 1.45, size=self.n).astype(np.float32)

        self.pos_a = self.home.copy()
        self.vel_a = np.zeros_like(self.home, dtype=np.float32)
        self.scatter_a = np.full(self.n, config.SCATTER_FLOOR, dtype=np.float32)

        self.home_b = self._transform_home_b()
        self.pos_b = self.home_b.copy()
        self.vel_b = np.zeros_like(self.home_b, dtype=np.float32)
        self.scatter_b = np.full(self.n, config.SCATTER_FLOOR_B, dtype=np.float32)

        self.glint = np.zeros(self.n, dtype=np.float32)
        max_ghosts = int(config.GHOST_MAX_PARTICLES)
        self.ghost_pos = np.zeros((max_ghosts, 2), dtype=np.float32)
        self.ghost_vel = np.zeros((max_ghosts, 2), dtype=np.float32)
        self.ghost_age = np.full(max_ghosts, np.inf, dtype=np.float32)
        self.ghost_life = np.ones(max_ghosts, dtype=np.float32)
        self.ghost_base_bright = np.zeros(max_ghosts, dtype=np.float32)
        self.ghost_phase = np.zeros(max_ghosts, dtype=np.float32)
        self.ghost_spawn_residual = 0.0

        self._settle_startup()

    def _settle_startup(self) -> None:
        """Relax the moving particle layers into the intro's scatter state.

        Without this, both faces start sitting exactly on `home` (scatter =
        floor, fully coherent). During the silent intro the scatter target is
        near MAX_SCATTER, so the particles would visibly spawn on the face and
        disperse outward on screen, then snap back when vocals enter. We instead
        pin scatter to the frame-0 target and let positions ooze out to that
        dispersed equilibrium before frame 0, so the only face presence at the
        very start is the faint persistent home-ghost layer.
        """
        frames = int(getattr(config, "STARTUP_SETTLE_FRAMES", 0))
        if frames <= 0:
            return
        vocal0 = self._sig("vocals_rms", 0)
        vocal_b0 = self._sig("vocals_delayed_rms", 0, vocal0)
        bass0 = float(apply_curve(self._sig("bass_lowband", 0), **config.MAP["bass_gravity"]))
        target_a0 = self._target_scatter(vocal0, config.SCATTER_FLOOR)
        target_b0 = self._target_scatter(vocal_b0, config.SCATTER_FLOOR_B)
        # Pin scatter to the intro target so positions settle against a fixed
        # dispersion rather than chasing a still-rising scatter value.
        self.scatter_a[:] = target_a0
        self.scatter_b[:] = target_b0
        for _ in range(frames):
            self._advance_face(0, self.pos_a, self.vel_a, self.scatter_a, self.home, target_a0, bass0)
            self._advance_face(0, self.pos_b, self.vel_b, self.scatter_b, self.home_b, target_b0, bass0)
        # Start calm: drop residual settling velocity so frame 0 is not mid-swing.
        self.vel_a[:] = 0.0
        self.vel_b[:] = 0.0

    @property
    def n_frames(self) -> int:
        return int(self.signals_meta.get("n_frames", len(self.signals_npz["vocals_rms"])))

    @property
    def fps(self) -> int:
        return int(self.signals_meta.get("fps", config.FPS))

    def _transform_home_b(self) -> np.ndarray:
        dx, dy, deg = config.FACE_B_OFFSET
        rad = np.deg2rad(deg)
        c = float(np.cos(rad))
        s = float(np.sin(rad))
        center = self.home.mean(axis=0, keepdims=True)
        p = self.home - center
        rot = np.empty_like(p)
        rot[:, 0] = p[:, 0] * c - p[:, 1] * s
        rot[:, 1] = p[:, 0] * s + p[:, 1] * c
        return rot + center + np.array([dx, dy], dtype=np.float32)

    def _sig(self, name: str, frame: int, default: float = 0.0) -> float:
        if name not in self.signals_npz:
            return default
        arr = self.signals_npz[name]
        if len(arr) == 0:
            return default
        idx = min(max(frame, 0), len(arr) - 1)
        return float(arr[idx])

    def _target_scatter(self, vocal_value: float, floor: float) -> np.ndarray:
        curve = config.MAP["vocals_scatter"]
        cohesion = float(apply_curve(vocal_value, **curve))
        global_scatter = floor + (1.0 - cohesion) * (config.MAX_SCATTER - floor)
        weighted = floor + (global_scatter - floor) * self.region_weights
        return np.clip(weighted, floor, config.MAX_SCATTER).astype(np.float32)

    def _update_swim_field(self, frame: int) -> None:
        if frame == self.swim_field_frame:
            return
        local_rng = np.random.default_rng(self.seed + frame * 1009 + 83)
        noise = local_rng.normal(0.0, config.HOME_SWIM_SPEED, size=self.swim_field.shape).astype(np.float32)
        self.swim_field_vel *= config.HOME_SWIM_DAMPING
        self.swim_field_vel += noise
        self.swim_field_vel -= self.swim_field * config.HOME_SWIM_RETURN
        self.swim_field += self.swim_field_vel
        mag = np.linalg.norm(self.swim_field, axis=2, keepdims=True)
        self.swim_field *= np.minimum(1.0, 1.15 / np.maximum(1e-6, mag))

        f00 = self.swim_field[self.swim_y0, self.swim_x0]
        f10 = self.swim_field[self.swim_y0, self.swim_x1]
        f01 = self.swim_field[self.swim_y1, self.swim_x0]
        f11 = self.swim_field[self.swim_y1, self.swim_x1]
        fx = self.swim_fx[:, None]
        fy = self.swim_fy[:, None]
        top = f00 * (1.0 - fx) + f10 * fx
        bottom = f01 * (1.0 - fx) + f11 * fx
        self.current_swim = (top * (1.0 - fy) + bottom * fy).astype(np.float32)
        self.swim_field_frame = frame

    def _advance_face(self, frame: int, pos: np.ndarray, vel: np.ndarray, scatter: np.ndarray, home: np.ndarray, target: np.ndarray, bass: float):
        scatter += (target - scatter) * config.SCATTER_RESPONSE
        wobble = np.sin(self.phase + frame * self.speed * 0.08).astype(np.float32)
        scatter_norm = np.clip((scatter - config.SCATTER_FLOOR) / max(1e-6, config.MAX_SCATTER - config.SCATTER_FLOOR), 0.0, 1.0)
        stable = 1.0 - scatter_norm
        drift_amount = (scatter ** 1.35) * self.region_drift_weights * config.DRIFT_SCALE
        drift = self.drift * drift_amount[:, None]
        curve_wave = (
            np.sin(self.curve_phase + frame * self.curve_speed * config.CURVE_SPEED)
            + 0.55 * np.sin(self.curve_phase * 1.73 + frame * self.curve_speed * config.CURVE_SPEED * 0.43)
        ).astype(np.float32)
        curve_amount = (scatter ** 1.15) * self.region_curve_weights * config.CURVE_STRENGTH * curve_wave
        drift += self.drift_perp * curve_amount[:, None]
        swim_amount = (0.25 + 0.75 * stable) * self.region_swim_weights * config.HOME_SWIM_PX
        drift += self.current_swim * swim_amount[:, None]
        drift[:, 1] += wobble * scatter * 3.0
        drift[:, 1] += bass * config.BASS_GRAVITY_PX
        if stable.sum() > 1e-6:
            drift -= ((drift * stable[:, None]).sum(axis=0, keepdims=True) / stable.sum()) * 0.95
        desired = home + drift
        force = (desired - pos) * config.SPRING_K
        vel *= config.DAMPING
        vel += force
        pos += vel

    def _update_glints(self, frame: int, onset: float) -> None:
        self.glint *= float(config.MAP["keys_glints"].get("decay", 0.78))
        strength = float(apply_curve(onset, gain=config.MAP["keys_glints"]["gain"], gamma=config.MAP["keys_glints"]["gamma"]))
        if strength <= 0.08:
            return
        n_points = int(config.MAP["keys_glints"].get("n_points", 80) * strength)
        if n_points <= 0:
            return
        local_rng = np.random.default_rng(self.seed + frame * 7919)
        weights = self.brightness + 0.02
        weights = weights / weights.sum()
        idx = local_rng.choice(self.n, size=min(n_points, self.n), replace=False, p=weights)
        self.glint[idx] = np.maximum(self.glint[idx], strength)

    def _update_ghosts(self, frame: int, spawn_drive: float, source_pos: np.ndarray) -> None:
        active = self.ghost_age < self.ghost_life
        if active.any():
            self.ghost_age[active] += 1.0
            alive = self.ghost_age < self.ghost_life
            if alive.any():
                t = frame * 0.071 + self.ghost_phase[alive]
                perp = np.column_stack((-self.ghost_vel[alive, 1], self.ghost_vel[alive, 0])).astype(np.float32)
                perp_norm = np.linalg.norm(perp, axis=1, keepdims=True)
                perp = perp / np.maximum(1e-6, perp_norm)
                self.ghost_vel[alive] += perp * (np.sin(t)[:, None].astype(np.float32) * 0.045)
                self.ghost_vel[alive] *= 0.992
                self.ghost_pos[alive] += self.ghost_vel[alive]

        drive = float(np.clip(spawn_drive, 0.0, 1.0))
        if drive <= 0.0 or len(self.ghost_edge_indices) == 0:
            return
        self.ghost_spawn_residual += config.GHOST_SPAWN_RATE * drive
        n_spawn = int(self.ghost_spawn_residual)
        if n_spawn <= 0:
            return
        self.ghost_spawn_residual -= n_spawn
        dead = np.where(self.ghost_age >= self.ghost_life)[0]
        if len(dead) == 0:
            return
        n_spawn = min(n_spawn, len(dead))
        slots = dead[:n_spawn]
        local_rng = np.random.default_rng(self.seed + frame * 3571 + 17)
        source_idx = local_rng.choice(self.ghost_edge_indices, size=n_spawn, replace=True, p=self.ghost_edge_weights)
        origin = source_pos[source_idx]
        outward = self.home[source_idx] - self.face_center
        outward_norm = np.linalg.norm(outward, axis=1, keepdims=True)
        outward = outward / np.maximum(1e-6, outward_norm)
        tangent = np.column_stack((-outward[:, 1], outward[:, 0])).astype(np.float32)
        speed = config.GHOST_SPEED_PX * local_rng.uniform(0.65, 1.35, size=n_spawn).astype(np.float32)
        tangent_speed = local_rng.normal(0.0, config.GHOST_TANGENT_SPEED_PX, size=n_spawn).astype(np.float32)
        jitter = local_rng.normal(0.0, config.GHOST_EDGE_JITTER_PX, size=(n_spawn, 2)).astype(np.float32)
        self.ghost_pos[slots] = origin + jitter
        self.ghost_vel[slots] = outward * speed[:, None] + tangent * tangent_speed[:, None]
        self.ghost_age[slots] = 0.0
        self.ghost_life[slots] = config.GHOST_LIFETIME_FRAMES * local_rng.uniform(0.75, 1.25, size=n_spawn).astype(np.float32)
        self.ghost_base_bright[slots] = (
            self.brightness[source_idx]
            * config.GHOST_BRIGHTNESS
            * local_rng.uniform(0.65, 1.25, size=n_spawn).astype(np.float32)
        )
        self.ghost_phase[slots] = local_rng.uniform(0.0, np.pi * 2.0, size=n_spawn).astype(np.float32)

    def _ghost_payload(self) -> tuple[np.ndarray, np.ndarray]:
        active = self.ghost_age < self.ghost_life
        if not active.any():
            return (
                np.zeros((0, 2), dtype=np.float32),
                np.zeros(0, dtype=np.float32),
            )
        age = np.clip(self.ghost_age[active] / np.maximum(1.0, self.ghost_life[active]), 0.0, 1.0)
        fade = np.power(1.0 - age, config.GHOST_FADE_GAMMA).astype(np.float32)
        return self.ghost_pos[active].copy(), (self.ghost_base_bright[active] * fade).astype(np.float32, copy=True)

    def step(self, frame: int) -> RenderPayload:
        vocal = self._sig("vocals_rms", frame)
        vocal_b = self._sig("vocals_delayed_rms", frame, vocal)
        bass = float(apply_curve(self._sig("bass_lowband", frame), **config.MAP["bass_gravity"]))
        keys = self._sig("keys_onset", frame)
        self._update_glints(frame, keys)
        self._update_swim_field(frame)

        target_a = self._target_scatter(vocal, config.SCATTER_FLOOR)
        target_b = self._target_scatter(vocal_b, config.SCATTER_FLOOR_B)
        self._advance_face(frame, self.pos_a, self.vel_a, self.scatter_a, self.home, target_a, bass)
        self._advance_face(frame, self.pos_b, self.vel_b, self.scatter_b, self.home_b, target_b, bass)
        total_scatter = float(np.mean(self.scatter_a))
        scatter_norm = np.clip(
            (total_scatter - config.SCATTER_FLOOR) / max(1e-6, config.MAX_SCATTER - config.SCATTER_FLOOR),
            0.0,
            1.0,
        )
        cohesion = 1.0 - float(scatter_norm)
        vocal_presence = float(apply_curve(vocal, gain=1.0, gamma=0.65))
        self._update_ghosts(frame, cohesion * vocal_presence, self.pos_a)
        ghost_pos, ghost_bright = self._ghost_payload()

        guitar = float(apply_curve(self._sig("guitar_rms", frame), **config.MAP["guitar_bloom"]))
        guitar_centroid = self._sig("guitar_centroid", frame)
        strings = float(apply_curve(self._sig("strings_rms_lp", frame), **config.MAP["strings_glow"]))
        strings_width = float(apply_curve(self._sig("strings_rms", frame), **config.MAP["strings_width"]))
        drums = float(apply_curve(self._sig("drums_onset", frame), **config.MAP["drums_grain"]))
        mix = float(config.DRUMS_PLATE_PULSE_MIX)
        drums_plate_drive = mix * self._sig("drums_pulse", frame) + (1.0 - mix) * self._sig("drums_rms", frame)
        drums_plate = float(apply_curve(drums_plate_drive, **config.MAP["drums_plate"]))
        synth = float(apply_curve(self._sig("synth_rms_lp", frame), **config.MAP["synth_haze"]))

        bright_a = self.brightness * config.FACE_A_BRIGHTNESS * (1.0 + self.glint * 1.8)
        bright_b = self.brightness * config.FACE_B_BRIGHTNESS
        scalars = {
            "guitar_bloom": guitar,
            "guitar_trail": float(apply_curve(guitar_centroid, **config.MAP["guitar_trail"])),
            "strings_glow": strings,
            "strings_width": strings_width,
            "drums_grain": drums,
            "drums_plate": drums_plate,
            "synth_haze": synth,
            "bass_water": bass,
            "total_scatter": total_scatter,
        }
        return RenderPayload(
            frame=frame,
            home=self.home.copy(),
            home_bright=(self.brightness * config.HOME_GHOST_BRIGHTNESS).astype(np.float32, copy=True),
            pos_a=self.pos_a.copy(),
            bright_a=bright_a.astype(np.float32, copy=True),
            pos_b=self.pos_b.copy(),
            bright_b=bright_b.astype(np.float32, copy=True),
            ghost_pos=ghost_pos,
            ghost_bright=ghost_bright,
            scalars=scalars,
        )
