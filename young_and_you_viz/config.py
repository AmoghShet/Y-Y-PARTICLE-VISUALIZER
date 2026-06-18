from __future__ import annotations

from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_ROOT.parent

CACHE_DIR = PROJECT_ROOT / "cache"
FRAMES_DIR = PROJECT_ROOT / "frames"
OUT_DIR = PROJECT_ROOT / "out"
PREVIEW_DIR = PROJECT_ROOT / "preview_frames"

FACE_PATH = PROJECT_ROOT / "YY Base Trans.png"
PLATE_PATH = PROJECT_ROOT / "Background Plate.png"
PLATE_SEQUENCE = (
    PROJECT_ROOT / "Background Plate.png",
)
PLATE_TRANSITIONS = (
)
MIXDOWN_PATH = PROJECT_ROOT / "mixdown.wav"

STEMS = {
    "vocals": PROJECT_ROOT / "YY Vocals.wav",
    "drums": PROJECT_ROOT / "YYDrums.wav",
    "bass": PROJECT_ROOT / "YYBass.wav",
    "guitar": PROJECT_ROOT / "YYGuitar.wav",
    "keyboard": PROJECT_ROOT / "YYKeyboard.wav",
    "strings": PROJECT_ROOT / "YYStrings.wav",
    "synth": PROJECT_ROOT / "YY Synth.wav",
}

CLOUD_PATH = CACHE_DIR / "cloud.npz"
SIGNALS_PATH = CACHE_DIR / "signals.npz"
CLOUD_DEBUG_PATH = CACHE_DIR / "cloud_regions_debug.png"
SIGNALS_PLOT_PATH = CACHE_DIR / "signals_preview.png"


# Format. Resolution and FPS are intentionally top-level knobs.
RESOLUTION = (2560, 1440)
REFERENCE_RESOLUTION = (960, 540)
FPS = 12
SUPERSAMPLE = 2
ANALYSIS_SR = 22050


# Timing / feel.
LATENCY_MS = 60
FACE_B_DELAY_MS = 180
ATTACK_FRAMES = 1
RELEASE_FRAMES = 8
RMS_WINDOW_SECONDS = 0.12
SLOW_LP_SECONDS = 2.0
BASS_CUTOFF_HZ = 180.0

# Drum transient path. The drums are metronomic discrete hits; these keep them
# punchy instead of smeared. Short detection window + short decay = each kick is
# a distinct spike-and-fall rather than a sustained level.
DRUMS_RMS_WINDOW_SECONDS = 0.03
DRUMS_ATTACK_FRAMES = 1
DRUMS_RELEASE_FRAMES = 2


# Cloud extraction.
TARGET_POINTS = 56000
MIN_POINTS = 12000
ALPHA_THRESHOLD = 8
LOCAL_MAX_SIZE = 5
LOCAL_MAX_THRESHOLD = 0.08
BRIGHTNESS_GAMMA = 0.85
FACE_HEIGHT_FRACTION = 0.56
FACE_CENTER = (0.5, 0.51)


# Region labels.
LEFT_WISP = 0
CHEEK = 1
GLASSES = 2
REGION_NAMES = {
    LEFT_WISP: "left_wisp",
    CHEEK: "cheek",
    GLASSES: "glasses",
}


# Animation / physics.
SCATTER_FLOOR = 0.08
SCATTER_FLOOR_B = 0.18
MAX_SCATTER = 0.98
SPRING_K = 0.035
DAMPING = 0.965
SCATTER_RESPONSE = 0.025
STARTUP_SETTLE_FRAMES = 72
DRIFT_SCALE = 225.0
DRIFT_LEFT_BIAS = 0.12
CURVE_STRENGTH = 72.0
CURVE_SPEED = 0.045
HOME_SWIM_PX = 4.0
HOME_SWIM_SPEED = 0.035
HOME_SWIM_DAMPING = 0.88
HOME_SWIM_RETURN = 0.028
HOME_SWIM_GRID = (7, 5)
GHOST_MAX_PARTICLES = 9000
GHOST_SPAWN_RATE = 95.0
GHOST_LIFETIME_FRAMES = 34
GHOST_SPEED_PX = 3.1
GHOST_TANGENT_SPEED_PX = 1.4
GHOST_BRIGHTNESS = 0.34
GHOST_FADE_GAMMA = 1.6
GHOST_EDGE_PERCENTILE = 74.0
GHOST_EDGE_JITTER_PX = 4.0
GHOST_NOISE = 0.95
GHOST_DROPOUT = 0.12
BASS_GRAVITY_PX = 4.0
FACE_A_BRIGHTNESS = 0.72
FACE_B_BRIGHTNESS = 0.24
HOME_GHOST_BRIGHTNESS = 0.065
HOME_GHOST_NOISE = 0.8
HOME_GHOST_DROPOUT = 0.25
FACE_B_OFFSET = (10.0, -5.0, 1.8)  # dx px, dy px, rotation degrees.
REGION_SCATTER_WEIGHTS = {
    LEFT_WISP: 1.15,
    CHEEK: 1.15,
    GLASSES: 0.38,
}
REGION_DRIFT_WEIGHTS = {
    LEFT_WISP: 1.55,
    CHEEK: 1.55,
    GLASSES: 0.34,
}
REGION_CURVE_WEIGHTS = {
    LEFT_WISP: 1.0,
    CHEEK: 1.0,
    GLASSES: 0.24,
}
REGION_SWIM_WEIGHTS = {
    LEFT_WISP: 1.0,
    CHEEK: 1.0,
    GLASSES: 0.34,
}


# Stem mapping curves. The renderer reads these through the scalar payload.
MAP = {
    "vocals_scatter": {"gain": 1.45, "gamma": 0.80},
    "guitar_bloom": {"gain": 0.75, "gamma": 1.15},
    "guitar_trail": {"gain": 0.45, "gamma": 1.0},
    "strings_glow": {"gain": 1.1, "gamma": 1.2},
    "strings_width": {"gain": 0.9, "gamma": 1.0},
    "bass_gravity": {"gain": 0.45, "gamma": 1.0},
    "drums_grain": {"gain": 0.55, "gamma": 1.0},
    "drums_plate": {"gain": 0.9, "gamma": 1.0},
    "keys_glints": {"gain": 1.0, "gamma": 1.0, "n_points": 90, "decay": 0.78},
    "synth_haze": {"gain": 0.55, "gamma": 1.0},
}


# Render / post.
POINT_COLOR = (0.42, 0.66, 0.78)
FACE_EXPOSURE = 0.99
POINT_SIGMA_PX = 0.62
AMBIENT_PARTICLES = 1800
AMBIENT_BRIGHTNESS = 0.018
AMBIENT_SPEED_PX = 0.42
AMBIENT_NOISE = 0.65
AMBIENT_DROPOUT = 0.42
BLOOM_SIGMA_PX = 9.0
BLOOM_GAIN = 0.30
TRAIL_DECAY = 0.58
PLATE_DARKEN = 0.78
SINK_STRENGTH = 0.55
SINK_RADIUS_X = 0.22
SINK_RADIUS_Y = 0.33
PLATE_WARP_PX = 5.5
WATER_START_FRACTION = 0.62
WATER_DRIFT_PX = 11.0
# Drum-driven highlight glow: keyed to luminance so the dark swamp is untouched.
# Two components, both pulsed per kick:
#   PLATE_DRUM_LIFT  - multiplicative core pop on the bright pixels themselves.
#   PLATE_DRUM_GLOW  - additive soft bloom: the light bits blurred into halos and
#                      added back, so the mist actually *glows* outward, not just
#                      brightens. This is the visible term; raise it for more glow.
# DRUMS_PLATE_PULSE_MIX: 1.0 = pure per-kick pulse, 0.0 = smooth RMS breathe.
PLATE_DRUM_LIFT = 0.12
PLATE_DRUM_GLOW = 1.0
PLATE_DRUM_GLOW_RADIUS_FRAC = 0.013
PLATE_DRUM_HILIGHT_THRESHOLD = 0.22
PLATE_DRUM_HILIGHT_KNEE = 0.35
DRUMS_PLATE_PULSE_MIX = 0.5
ABERRATION_MAX_PX = 2.4
POINT_NOISE = 0.34
GRAIN_BASE = 0.024
GRAIN_GAIN = 0.052
VIGNETTE_STRENGTH = 0.26
LETTERBOX_FRACTION = 0.055
BLACK_POINT = 0.008
EXPOSURE = 1.34
GAMMA = 1.02
DITHER_STRENGTH = 0.012


POST = {
    "plate_warp": True,
    "plate_drum_lift": True,
    "bloom": True,
    "aberration": True,
    "dither": True,
    "grain": True,
    "vignette": True,
    "letterbox": True,
}


RANDOM_SEED = 4047
