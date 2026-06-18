from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf
from scipy import signal


def load_mono(path: Path, target_sr: int | None = None) -> tuple[np.ndarray, int]:
    y, sr = sf.read(path, always_2d=True)
    y = y.astype(np.float32)
    mono = y.mean(axis=1)
    if target_sr and sr != target_sr:
        gcd = np.gcd(sr, target_sr)
        mono = signal.resample_poly(mono, target_sr // gcd, sr // gcd).astype(np.float32)
        sr = target_sr
    return mono, sr


def duration(path: Path) -> float:
    info = sf.info(path)
    return float(info.frames) / float(info.samplerate)


def frame_rms(y: np.ndarray, sr: int, times: np.ndarray, win_seconds: float) -> np.ndarray:
    half = max(1, int(round(win_seconds * sr / 2.0)))
    padded = np.pad(y.astype(np.float32), (half, half), mode="constant")
    cumsum = np.concatenate([[0.0], np.cumsum(padded * padded, dtype=np.float64)])
    centers = np.clip((times * sr).astype(np.int64) + half, half, len(y) + half - 1)
    starts = centers - half
    stops = centers + half
    power = (cumsum[stops] - cumsum[starts]) / np.maximum(1, stops - starts)
    return np.sqrt(power).astype(np.float32)


def frame_lowband(y: np.ndarray, sr: int, times: np.ndarray, win_seconds: float, cutoff_hz: float) -> np.ndarray:
    win = max(256, int(round(win_seconds * sr)))
    if win % 2:
        win += 1
    half = win // 2
    window = np.hanning(win).astype(np.float32)
    out = np.zeros(len(times), dtype=np.float32)
    freqs = np.fft.rfftfreq(win, d=1.0 / sr)
    mask = freqs <= cutoff_hz
    padded = np.pad(y.astype(np.float32), (half, half), mode="constant")
    for i, t in enumerate(times):
        center = int(round(t * sr)) + half
        seg = padded[center - half:center + half]
        if len(seg) != win:
            continue
        spec = np.abs(np.fft.rfft(seg * window))
        out[i] = float(np.sqrt(np.mean(spec[mask] ** 2))) if mask.any() else 0.0
    return out


def frame_centroid(y: np.ndarray, sr: int, times: np.ndarray, win_seconds: float) -> np.ndarray:
    win = max(512, int(round(win_seconds * sr)))
    if win % 2:
        win += 1
    half = win // 2
    window = np.hanning(win).astype(np.float32)
    freqs = np.fft.rfftfreq(win, d=1.0 / sr).astype(np.float32)
    padded = np.pad(y.astype(np.float32), (half, half), mode="constant")
    out = np.zeros(len(times), dtype=np.float32)
    for i, t in enumerate(times):
        center = int(round(t * sr)) + half
        seg = padded[center - half:center + half]
        if len(seg) != win:
            continue
        mag = np.abs(np.fft.rfft(seg * window)).astype(np.float32)
        denom = float(mag.sum())
        out[i] = float((freqs * mag).sum() / denom) if denom > 1e-9 else 0.0
    return out


def onset_from_envelope(rms: np.ndarray) -> np.ndarray:
    x = np.log1p(np.asarray(rms, dtype=np.float32) * 100.0)
    d = np.diff(x, prepend=x[:1])
    d[d < 0] = 0
    return d.astype(np.float32)


def exp_lowpass(x: np.ndarray, fps: int, seconds: float) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    if x.size == 0:
        return x
    alpha = 1.0 - np.exp(-1.0 / max(1e-6, seconds * fps))
    out = np.empty_like(x, dtype=np.float32)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = out[i - 1] + alpha * (x[i] - out[i - 1])
    return out

